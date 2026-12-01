from __future__ import annotations

import io
from datetime import datetime

import qrcode
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QBoxLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..sync_service import LanSyncServer


class SyncPageWidget(QWidget):
    """Native Qt6 LAN sync page with responsive portrait/landscape card layout."""

    sync_received = Signal(str)

    def __init__(self, sync_server: LanSyncServer, parent=None) -> None:
        super().__init__(parent)
        self.sync_server = sync_server
        self.sync_server.on_sync_event = lambda msg: self.sync_received.emit(msg)
        self.sync_received.connect(self._append_log)
        self._build_ui()

    def _build_ui(self) -> None:
        outer_root = QVBoxLayout(self)
        outer_root.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setObjectName("MainBgScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        wrap = QWidget()
        wrap.setObjectName("MainBg")
        page_lay = QVBoxLayout(wrap)
        page_lay.setContentsMargins(18, 18, 18, 22)
        page_lay.setSpacing(12)

        center_row = QHBoxLayout()
        center_row.addStretch(1)

        inner = QWidget()
        inner.setMaximumWidth(780)
        root = QVBoxLayout(inner)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        title = QLabel("手机局域网双向同步")
        title.setStyleSheet("font-size:18px; font-weight:700; color:#1C1917;")
        root.addWidget(title)

        sub = QLabel(
            "平时电脑和手机各自离线背词；同步时连到同一 Wi-Fi 或手机热点，开启下方服务后用手机扫码即可。"
        )
        sub.setWordWrap(True)
        sub.setStyleSheet("color:#78716C; font-size:12px;")
        root.addWidget(sub)

        card = QFrame()
        card.setObjectName("Card")
        self.card_flow = QBoxLayout(QBoxLayout.Direction.TopToBottom, card)
        self.card_flow.setContentsMargins(20, 20, 20, 20)
        self.card_flow.setSpacing(18)

        qr_wrap = QHBoxLayout()
        qr_wrap.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_lbl = QLabel("点击开启同步\n生成局域网二维码")
        self.qr_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_lbl.setFixedSize(188, 188)
        self.qr_lbl.setStyleSheet(
            "background:#F9F8F4; border:1px solid #E8E4DA; border-radius:12px; color:#78716C; font-size:12px;"
        )
        qr_wrap.addWidget(self.qr_lbl)
        self.card_flow.addLayout(qr_wrap)

        right_col = QVBoxLayout()
        right_col.setSpacing(10)

        self.state_lbl = QLabel("同步服务状态：未开启")
        self.state_lbl.setWordWrap(True)
        self.state_lbl.setStyleSheet("font-size:14px; font-weight:700; color:#44403C; border:none;")
        right_col.addWidget(self.state_lbl)

        self.url_lbl = QLabel("同步地址：-")
        self.url_lbl.setWordWrap(True)
        self.url_lbl.setStyleSheet("font-size:13px; color:#1D4ED8; font-weight:600; border:none;")
        self.url_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        right_col.addWidget(self.url_lbl)

        self.toggle_btn = QPushButton("开启局域网同步服务")
        self.toggle_btn.setObjectName("PrimaryBtn")
        self.toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_btn.clicked.connect(self._toggle_server)
        right_col.addWidget(self.toggle_btn)

        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMinimumHeight(90)
        self.log_box.setMaximumHeight(130)
        self.log_box.setPlaceholderText("同步记录日志...")
        right_col.addWidget(self.log_box)

        self.card_flow.addLayout(right_col, 1)
        root.addWidget(card)

        center_row.addWidget(inner, 99)
        center_row.addStretch(1)
        page_lay.addLayout(center_row)
        page_lay.addStretch(1)

        scroll.setWidget(wrap)
        outer_root.addWidget(scroll)
        self._apply_responsive_direction(self.width())

    def _apply_responsive_direction(self, w: int) -> None:
        if hasattr(self, "card_flow"):
            direction = QBoxLayout.Direction.LeftToRight if w >= 660 else QBoxLayout.Direction.TopToBottom
            if self.card_flow.direction() != direction:
                self.card_flow.setDirection(direction)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._apply_responsive_direction(self.width())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply_responsive_direction(event.size().width())

    def _toggle_server(self) -> None:
        if self.sync_server.is_running:
            self.sync_server.stop()
            self.state_lbl.setText("同步服务状态：已停止")
            self.state_lbl.setStyleSheet("font-size:14px; font-weight:700; color:#44403C; border:none;")
            self.url_lbl.setText("同步地址：-")
            self.toggle_btn.setText("开启局域网同步服务")
            self.qr_lbl.setPixmap(QPixmap())
            self.qr_lbl.setText("同步已关闭")
            self._append_log("已关闭局域网同步服务")
            return

        url = self.sync_server.start()
        self.state_lbl.setText("同步服务状态：等待手机连接中")
        self.state_lbl.setStyleSheet("font-size:14px; font-weight:700; color:#15803D; border:none;")
        self.url_lbl.setText(f"同步地址：{url}")
        self.toggle_btn.setText("停止同步服务")

        qr_img = qrcode.make(url)
        buf = io.BytesIO()
        qr_img.save(buf, format="PNG")
        pix = QPixmap()
        pix.loadFromData(buf.getvalue(), "PNG")
        self.qr_lbl.setPixmap(
            pix.scaled(172, 172, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        )
        self._append_log(f"局域网同步服务已启动: {url}")

    def _append_log(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.log_box.append(f"[{ts}] {msg}")
