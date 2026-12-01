from __future__ import annotations

import io

import qrcode
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..sync_service import LanSyncServer


class SyncPageWidget(QWidget):
    """Native Qt6 LAN sync page showing pairing QR code for the Android companion app."""

    sync_received = Signal(str)

    def __init__(self, sync_server: LanSyncServer, parent=None) -> None:
        super().__init__(parent)
        self.sync_server = sync_server
        self.sync_server.on_sync_event = lambda msg: self.sync_received.emit(msg)
        self.sync_received.connect(self._append_log)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        title = QLabel("手机局域网双向同步")
        title.setStyleSheet("font-size:18px; font-weight:700;")
        root.addWidget(title)

        sub = QLabel(
            "平时电脑和手机各自完全离线背词；当你想同步时，让电脑和安卓手机连到同一个 Wi-Fi 或手机热点，点击下方开启同步后用手机扫码即可。"
        )
        sub.setWordWrap(True)
        sub.setStyleSheet("color:#64748B; font-size:13px;")
        root.addWidget(sub)

        card = QFrame()
        card.setObjectName("Card")
        c_lay = QHBoxLayout(card)
        c_lay.setContentsMargins(24, 24, 24, 24)
        c_lay.setSpacing(24)

        self.qr_lbl = QLabel("点击右侧按钮开启同步\n生成局域网二维码")
        self.qr_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_lbl.setFixedSize(220, 220)
        self.qr_lbl.setStyleSheet("background:#F8FAFC; border:1px solid #E2E8F0; border-radius:12px; color:#64748B;")
        c_lay.addWidget(self.qr_lbl)

        right_col = QVBoxLayout()
        right_col.setSpacing(10)

        self.state_lbl = QLabel("同步服务状态：未开启")
        self.state_lbl.setStyleSheet("font-size:15px; font-weight:700; color:#475569;")
        right_col.addWidget(self.state_lbl)

        self.url_lbl = QLabel("同步地址：-")
        self.url_lbl.setStyleSheet("font-size:14px; color:#2563EB; font-weight:600;")
        self.url_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        right_col.addWidget(self.url_lbl)

        self.toggle_btn = QPushButton("开启局域网同步服务")
        self.toggle_btn.setObjectName("PrimaryBtn")
        self.toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_btn.clicked.connect(self._toggle_server)
        right_col.addWidget(self.toggle_btn, 0, Qt.AlignmentFlag.AlignLeft)

        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumHeight(120)
        self.log_box.setPlaceholderText("同步记录日志...")
        right_col.addWidget(self.log_box, 1)

        c_lay.addLayout(right_col, 1)
        root.addWidget(card)
        root.addStretch()

    def _toggle_server(self) -> None:
        if self.sync_server.is_running:
            self.sync_server.stop()
            self.state_lbl.setText("同步服务状态：已停止")
            self.state_lbl.setStyleSheet("font-size:15px; font-weight:700; color:#475569;")
            self.url_lbl.setText("同步地址：-")
            self.toggle_btn.setText("开启局域网同步服务")
            self.qr_lbl.setPixmap(QPixmap())
            self.qr_lbl.setText("同步已关闭")
            self._append_log("已关闭局域网同步服务")
            return

        url = self.sync_server.start()
        self.state_lbl.setText("同步服务状态：等待手机连接中")
        self.state_lbl.setStyleSheet("font-size:15px; font-weight:700; color:#047857;")
        self.url_lbl.setText(f"同步地址：{url}")
        self.toggle_btn.setText("停止同步服务")

        # Generate native QPixmap QR code
        qr_img = qrcode.make(url)
        buf = io.BytesIO()
        qr_img.save(buf, format="PNG")
        pix = QPixmap()
        pix.loadFromData(buf.getvalue(), "PNG")
        self.qr_lbl.setPixmap(pix.scaled(204, 204, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        self._append_log(f"局域网同步服务已启动: {url}")

    def _append_log(self, msg: str) -> None:
        from datetime import datetime
        ts = datetime.now().strftime("%H:%M:%S")
        self.log_box.append(f"[{ts}] {msg}")
