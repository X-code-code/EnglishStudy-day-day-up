from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..study_db import StudyDB


PRESET_DAILY_GOALS = [10, 15, 20, 25, 30, 40, 50, 55, 60, 80, 100, 120, 150, 200]

_BOOK_PALETTES: dict[str, tuple[str, str, str, str]] = {
    "zhuan_sheng_ben": ("#3B479D", "#273073", "专升本", "核心词"),
    "cet4": ("#1D4ED8", "#173CA6", "CET-4", "四级词"),
    "gaokao_3500": ("#115E59", "#0D4642", "高考", "3500词"),
    "cet6": ("#4338CA", "#312899", "CET-6", "六级词"),
    "exam_notes": ("#9A3412", "#78280D", "试卷", "错题词"),
}


def estimate_days_left(remaining_words: int, daily_goal: int) -> int:
    if remaining_words <= 0:
        return 0
    return max(1, math.ceil(remaining_words / max(1, daily_goal)))


def estimate_finish_date_str(days_left: int) -> str:
    target = date.today() + timedelta(days=max(0, days_left))
    return f"{target.year}年{target.month}月{target.day}日"


def estimate_daily_minutes(daily_goal: int) -> int:
    return max(1, round(daily_goal * 25 / 60))


class BookCoverWidget(QWidget):
    """Crafted pocket hardcover book cover with spine groove, warm page edges, and foil rule."""

    def __init__(self, book_id: str = "zhuan_sheng_ben", w: int = 58, h: int = 76, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(w, h)
        self._book_id = book_id
        self._top_text = "词书"
        self._sub_text = "词汇"
        self._bg_color = "#3B479D"
        self._spine_color = "#273073"
        self.set_book(book_id)

    def set_book(self, book_id: str, name: str = "") -> None:
        self._book_id = book_id
        bg, spine, top_txt, sub_txt = _BOOK_PALETTES.get(
            book_id,
            ("#44403C", "#292524", (name[:3] if name else "自建"), "词书"),
        )
        self._bg_color = bg
        self._spine_color = spine
        self._top_text = top_txt
        self._sub_text = sub_txt
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = float(self.width())
        h = float(self.height())

        # Warm paper block peeking at right & bottom edge
        page_rect = QRectF(3, 3, w - 3, h - 3)
        page_path = QPainterPath()
        page_path.addRoundedRect(page_rect, 6, 6)
        p.fillPath(page_path, QColor("#E7E1D3"))
        p.setPen(QPen(QColor("#D5CEBE"), 0.8))
        p.drawPath(page_path)

        # Hardcover front board
        cover_rect = QRectF(0, 0, w - 3, h - 3)
        clip = QPainterPath()
        clip.addRoundedRect(cover_rect, 6, 6)
        p.save()
        p.setClipPath(clip)

        grad = QLinearGradient(0, 0, cover_rect.width(), cover_rect.height())
        grad.setColorAt(0.0, QColor(self._bg_color).lighter(110))
        grad.setColorAt(1.0, QColor(self._bg_color).darker(108))
        p.fillRect(cover_rect, grad)

        # Left book spine + debossed crease line
        spine_w = max(6.0, round(cover_rect.width() * 0.14))
        p.fillRect(QRectF(0, 0, spine_w, cover_rect.height()), QColor(self._spine_color))
        p.setPen(QPen(QColor(0, 0, 0, 65), 1.0))
        p.drawLine(int(spine_w), 0, int(spine_w), int(cover_rect.height()))
        p.setPen(QPen(QColor(255, 255, 255, 55), 0.8))
        p.drawLine(int(spine_w) + 1, 0, int(spine_w) + 1, int(cover_rect.height()))

        # Subtle top/bottom warm gold-ivory foil rules
        p.setPen(QPen(QColor(255, 248, 225, 95), 0.9))
        left_x = int(spine_w + 5)
        right_x = int(cover_rect.width() - 6)
        p.drawLine(left_x, int(cover_rect.height() * 0.14), right_x, int(cover_rect.height() * 0.14))
        p.drawLine(left_x, int(cover_rect.height() * 0.86), right_x, int(cover_rect.height() * 0.86))

        # Crisp two-line title
        p.setPen(QColor("#FFFDF9"))
        font = p.font()
        font.setBold(True)
        font.setPixelSize(max(10, round(cover_rect.height() * 0.17)))
        p.setFont(font)
        text_rect = cover_rect.adjusted(spine_w + 5, cover_rect.height() * 0.22, -5, -cover_rect.height() * 0.46)
        p.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._top_text)

        font.setBold(False)
        font.setPixelSize(max(9, round(cover_rect.height() * 0.135)))
        p.setFont(font)
        p.setPen(QColor(255, 252, 245, 210))
        sub_rect = cover_rect.adjusted(spine_w + 5, cover_rect.height() * 0.49, -5, -cover_rect.height() * 0.20)
        p.drawText(sub_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, self._sub_text)
        p.restore()


class _GoalPresetRow(QFrame):
    clicked = Signal(int)

    def __init__(self, goal_val: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.goal_val = goal_val
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(44)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(20, 0, 20, 0)

        self.left_lbl = QLabel(f"{goal_val}个")
        self.left_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.left_lbl, 1)

        right_wrap = QWidget()
        r_lay = QHBoxLayout(right_wrap)
        r_lay.setContentsMargins(0, 0, 0, 0)
        r_lay.setSpacing(10)
        r_lay.addStretch()

        self.days_lbl = QLabel("")
        r_lay.addWidget(self.days_lbl)

        self.check_badge = QLabel("✓")
        self.check_badge.setFixedSize(20, 20)
        self.check_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.check_badge.setStyleSheet(
            "background-color:#1D4ED8; color:#FFFFFF; border-radius:10px; font-size:11px; font-weight:700;"
        )
        r_lay.addWidget(self.check_badge)
        r_lay.addStretch()
        lay.addWidget(right_wrap, 1)

        self.set_state(days=1, selected=False)

    def set_state(self, days: int, selected: bool) -> None:
        self.days_lbl.setText(f"{days}天" if days > 0 else "已完成")
        self.check_badge.setVisible(selected)
        if selected:
            self.setStyleSheet("_GoalPresetRow { background-color: #EAEFF9; border-radius: 8px; }")
            self.left_lbl.setStyleSheet("font-size:15px; font-weight:700; color:#1C1917; background:transparent;")
            self.days_lbl.setStyleSheet("font-size:15px; font-weight:700; color:#1C1917; background:transparent;")
        else:
            self.setStyleSheet(
                "_GoalPresetRow { background-color: transparent; } "
                "_GoalPresetRow:hover { background-color: #FAF8F3; border-radius: 8px; }"
            )
            self.left_lbl.setStyleSheet("font-size:14px; font-weight:500; color:#A8A29E; background:transparent;")
            self.days_lbl.setStyleSheet("font-size:14px; font-weight:500; color:#A8A29E; background:transparent;")

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.goal_val)
        super().mousePressEvent(event)


class PlanAndBookDialog(QDialog):
    """Focused Baicizhan-style '修改计划 / 更换词书' modal dialog."""

    plan_updated = Signal()

    def __init__(self, study_db: StudyDB, initial_tab: int = 0, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.study_db = study_db
        self.setWindowTitle("学习计划与词书")
        self.resize(500, 620)
        self.setMinimumSize(400, 480)
        self.setStyleSheet("background-color: #F4F2EC;")

        dash = self.study_db.get_dashboard()
        self._book: dict[str, Any] = dash["active_book"] or {}
        self._books: list[dict[str, Any]] = dash["books"]
        settings = dash["settings"]
        self._orig_goal = int(settings.get("daily_new_goal", 20))
        self._orig_group = int(settings.get("group_size", 10))
        self._selected_goal = self._orig_goal
        self._selected_group = self._orig_group
        self._syncing = False
        self._preset_rows: dict[int, _GoalPresetRow] = {}

        self._build_ui(initial_tab)
        self._refresh_plan_view()
        self._rebuild_books_list()

    def _build_ui(self, initial_tab: int) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- Top Tab Bar ----
        header = QFrame()
        header.setStyleSheet("background-color: #FFFFFF; border-bottom: 1px solid #E8E4DA;")
        h_lay = QHBoxLayout(header)
        h_lay.setContentsMargins(20, 12, 20, 0)
        h_lay.addStretch()

        self._tab_btns: list[tuple[QPushButton, QFrame]] = []
        for idx, title in enumerate(["修改计划", "更换词书"]):
            col = QVBoxLayout()
            col.setSpacing(6)
            col.setAlignment(Qt.AlignmentFlag.AlignCenter)
            btn = QPushButton(title)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet("background:transparent; border:none; font-size:15px; padding:4px 12px;")
            btn.clicked.connect(lambda checked=False, i=idx: self._switch_tab(i))
            bar = QFrame()
            bar.setFixedSize(26, 3)
            bar.setStyleSheet("background-color:#1D4ED8; border-radius:1px;")
            col.addWidget(btn)
            col.addWidget(bar, 0, Qt.AlignmentFlag.AlignHCenter)
            h_lay.addLayout(col)
            if idx == 0:
                h_lay.addSpacing(24)
            self._tab_btns.append((btn, bar))

        h_lay.addStretch()
        root.addWidget(header)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_plan_tab())
        self.stack.addWidget(self._build_books_tab())
        root.addWidget(self.stack, 1)

        self._switch_tab(initial_tab)

    def _build_plan_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(20, 14, 20, 18)
        lay.setSpacing(14)

        # Top book summary card
        top_card = QFrame()
        top_card.setStyleSheet("QFrame { background:#FFFFFF; border:1px solid #E8E4DA; border-radius:14px; }")
        tc_lay = QHBoxLayout(top_card)
        tc_lay.setContentsMargins(16, 14, 16, 14)
        tc_lay.setSpacing(14)

        self.sum_cover = BookCoverWidget(self._book.get("id", "zhuan_sheng_ben"), w=50, h=64)
        tc_lay.addWidget(self.sum_cover)

        info_lay = QVBoxLayout()
        info_lay.setSpacing(5)
        row1 = QHBoxLayout()
        self.sum_title = QLabel(self._book.get("name", ""))
        self.sum_title.setStyleSheet("font-size:16px; font-weight:700; color:#1C1917; border:none;")
        row1.addWidget(self.sum_title, 1)

        reset_btn = QPushButton("重置")
        reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        reset_btn.setStyleSheet(
            "QPushButton { background:transparent; border:none; color:#78716C; font-size:12px; padding:2px 6px; }"
            "QPushButton:hover { color:#DC2626; }"
        )
        reset_btn.clicked.connect(self._on_reset_book)
        row1.addWidget(reset_btn)
        info_lay.addLayout(row1)

        self.sum_sub = QLabel("")
        self.sum_sub.setStyleSheet("font-size:12px; color:#78716C; border:none;")
        info_lay.addWidget(self.sum_sub)

        self.sum_prog = QProgressBar()
        self.sum_prog.setFixedHeight(5)
        self.sum_prog.setTextVisible(False)
        info_lay.addWidget(self.sum_prog)

        row_stat = QHBoxLayout()
        self.sum_learned_lbl = QLabel("")
        self.sum_learned_lbl.setStyleSheet("font-size:11px; color:#A8A29E; border:none;")
        self.sum_total_lbl = QLabel("")
        self.sum_total_lbl.setStyleSheet("font-size:11px; color:#A8A29E; border:none;")
        row_stat.addWidget(self.sum_learned_lbl)
        row_stat.addStretch()
        row_stat.addWidget(self.sum_total_lbl)
        info_lay.addLayout(row_stat)
        tc_lay.addLayout(info_lay, 1)
        lay.addWidget(top_card)

        # Estimate line
        est_row = QHBoxLayout()
        est_row.setContentsMargins(4, 0, 4, 0)
        lbl_done = QLabel("完成日期：")
        lbl_done.setStyleSheet("font-size:13px; color:#57534E;")
        self.est_date_lbl = QLabel("")
        self.est_date_lbl.setStyleSheet("font-size:13px; font-weight:600; color:#1D4ED8;")
        self.est_mins_lbl = QLabel("")
        self.est_mins_lbl.setStyleSheet("font-size:13px; color:#57534E;")
        est_row.addWidget(lbl_done)
        est_row.addWidget(self.est_date_lbl)
        est_row.addStretch()
        est_row.addWidget(self.est_mins_lbl)
        lay.addLayout(est_row)

        # Two-column goal selector card
        sel_card = QFrame()
        sel_card.setStyleSheet("QFrame { background:#FFFFFF; border:1px solid #E8E4DA; border-radius:14px; }")
        sc_lay = QVBoxLayout(sel_card)
        sc_lay.setContentsMargins(12, 14, 12, 12)
        sc_lay.setSpacing(8)

        hdr = QHBoxLayout()
        hdr.setContentsMargins(20, 0, 20, 4)
        h1 = QLabel("每天背单词")
        h1.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h1.setStyleSheet("font-size:13px; font-weight:700; color:#1C1917; border:none;")
        h2 = QLabel("完成天数")
        h2.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h2.setStyleSheet("font-size:13px; font-weight:700; color:#1C1917; border:none;")
        hdr.addWidget(h1, 1)
        hdr.addWidget(h2, 1)
        sc_lay.addLayout(hdr)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("background: transparent; border: none;")

        list_wrap = QWidget()
        list_lay = QVBoxLayout(list_wrap)
        list_lay.setContentsMargins(4, 0, 4, 0)
        list_lay.setSpacing(2)

        for g in PRESET_DAILY_GOALS:
            row = _GoalPresetRow(g)
            row.clicked.connect(self._on_preset_clicked)
            list_lay.addWidget(row)
            self._preset_rows[g] = row
        list_lay.addStretch()

        scroll.setWidget(list_wrap)
        self._preset_scroll = scroll
        sc_lay.addWidget(scroll, 1)

        # Custom exact inputs bar (satisfies arbitrary daily/group count tuning cleanly)
        div = QFrame()
        div.setFixedHeight(1)
        div.setStyleSheet("background:#EFECE6; border:none;")
        sc_lay.addWidget(div)

        custom_row = QHBoxLayout()
        custom_row.setContentsMargins(8, 4, 8, 0)
        custom_row.setSpacing(10)

        lbl_cd = QLabel("自定义每日")
        lbl_cd.setStyleSheet("font-size:12px; color:#78716C; border:none;")
        custom_row.addWidget(lbl_cd)

        self.custom_goal_spin = QSpinBox()
        self.custom_goal_spin.setRange(1, 500)
        self.custom_goal_spin.setSuffix(" 词")
        self.custom_goal_spin.setFixedWidth(114)
        self.custom_goal_spin.valueChanged.connect(self._on_custom_goal_changed)
        custom_row.addWidget(self.custom_goal_spin)

        custom_row.addStretch()

        lbl_grp = QLabel("每组轮数")
        lbl_grp.setStyleSheet("font-size:12px; color:#78716C; border:none;")
        custom_row.addWidget(lbl_grp)

        self.group_spin = QSpinBox()
        self.group_spin.setRange(1, 100)
        self.group_spin.setSuffix(" 词")
        self.group_spin.setFixedWidth(112)
        self.group_spin.valueChanged.connect(self._on_group_changed)
        custom_row.addWidget(self.group_spin)

        sc_lay.addLayout(custom_row)
        lay.addWidget(sel_card, 1)

        # Save button
        self.btn_save = QPushButton("保存计划")
        self.btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save.setFixedHeight(48)
        self.btn_save.setStyleSheet(
            """
            QPushButton {
                background-color: #1D4ED8;
                color: #FFFFFF;
                border: none;
                border-radius: 10px;
                font-size: 16px;
                font-weight: 700;
            }
            QPushButton:hover { background-color: #1E40AF; }
            QPushButton:disabled { background-color: #CBD5F5; color: #FFFFFF; }
            """
        )
        self.btn_save.clicked.connect(self._on_save_plan)
        lay.addWidget(self.btn_save)

        return page

    def _build_books_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(20, 14, 20, 18)
        lay.setSpacing(10)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("background: transparent;")

        self.books_wrap = QWidget()
        self.books_lay = QVBoxLayout(self.books_wrap)
        self.books_lay.setContentsMargins(0, 0, 0, 0)
        self.books_lay.setSpacing(10)

        scroll.setWidget(self.books_wrap)
        lay.addWidget(scroll, 1)
        return page

    def _switch_tab(self, idx: int) -> None:
        self.stack.setCurrentIndex(idx)
        for i, (btn, bar) in enumerate(self._tab_btns):
            active = i == idx
            color = "#1D4ED8" if active else "#78716C"
            weight = "700" if active else "500"
            btn.setStyleSheet(f"background:transparent; border:none; font-size:15px; font-weight:{weight}; color:{color}; padding:4px 12px;")
            bar.setVisible(active)

    def _refresh_plan_view(self) -> None:
        self._syncing = True
        try:
            self.custom_goal_spin.setValue(self._selected_goal)
            self.group_spin.setValue(self._selected_group)
        finally:
            self._syncing = False

        bid = self._book.get("id", "zhuan_sheng_ben")
        name = self._book.get("name", "")
        total = max(1, int(self._book.get("total", 0)))
        learned = int(self._book.get("learned_count", 0)) + int(self._book.get("chopped_count", 0))
        remaining = max(0, int(self._book.get("new_count", total - learned)))

        self.sum_cover.set_book(bid, name)
        self.sum_title.setText(name)
        days = estimate_days_left(remaining, self._selected_goal)
        self.sum_sub.setText(f"每日 {self._selected_goal} 词，剩余 {days} 天 · 每组 {self._selected_group} 词")
        self.sum_prog.setValue(min(100, round(learned * 100 / total)))
        self.sum_learned_lbl.setText(f"已学 {learned}")
        self.sum_total_lbl.setText(f"{total} 词")

        self.est_date_lbl.setText(estimate_finish_date_str(days))
        self.est_mins_lbl.setText(f"预计每天 {estimate_daily_minutes(self._selected_goal)} 分钟")

        for g, row in self._preset_rows.items():
            row.set_state(estimate_days_left(remaining, g), g == self._selected_goal)

        changed = (self._selected_goal != self._orig_goal) or (self._selected_group != self._orig_group)
        self.btn_save.setEnabled(changed)

    def _on_preset_clicked(self, val: int) -> None:
        self._selected_goal = val
        self._refresh_plan_view()

    def _on_custom_goal_changed(self, val: int) -> None:
        if self._syncing:
            return
        self._selected_goal = val
        self._refresh_plan_view()

    def _on_group_changed(self, val: int) -> None:
        if self._syncing:
            return
        self._selected_group = val
        self._refresh_plan_view()

    def _on_save_plan(self) -> None:
        self.study_db.set_setting("daily_new_goal", str(self._selected_goal))
        self.study_db.set_setting("group_size", str(self._selected_group))
        self.plan_updated.emit()
        self.accept()

    def _on_reset_book(self) -> None:
        bid = self._book.get("id", "")
        name = self._book.get("name", "当前词书")
        if not bid:
            return
        ans = QMessageBox.question(
            self,
            "重置词书进度",
            f"确定要重置《{name}》的学习进度吗？\n重置后本书所有单词将恢复为未学习（收藏星标会保留）。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self.study_db.reset_book_progress(bid)
        dash = self.study_db.get_dashboard()
        self._book = dash["active_book"] or self._book
        self._books = dash["books"]
        self._refresh_plan_view()
        self._rebuild_books_list()
        self.plan_updated.emit()

    def _rebuild_books_list(self) -> None:
        while self.books_lay.count():
            item = self.books_lay.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        active_id = self._book.get("id", "")
        for b in self._books:
            card = QFrame()
            is_active = b["id"] == active_id
            border = "#1D4ED8" if is_active else "#E8E4DA"
            card.setStyleSheet(f"QFrame {{ background:#FFFFFF; border:1.5px solid {border}; border-radius:12px; }}")
            row = QHBoxLayout(card)
            row.setContentsMargins(14, 12, 14, 12)
            row.setSpacing(12)

            row.addWidget(BookCoverWidget(b["id"], w=44, h=58))

            info = QVBoxLayout()
            info.setSpacing(4)
            t = QLabel(b["name"])
            t.setStyleSheet("font-size:15px; font-weight:700; color:#1C1917; border:none;")
            info.addWidget(t)

            done = b["learned_count"] + b["chopped_count"]
            total = max(1, b["total"])
            prog = QProgressBar()
            prog.setFixedHeight(4)
            prog.setTextVisible(False)
            prog.setValue(min(100, round(done * 100 / total)))
            info.addWidget(prog)

            sub = QLabel(f"已学 {done} / {b['total']} 词")
            sub.setStyleSheet("font-size:12px; color:#78716C; border:none;")
            info.addWidget(sub)
            row.addLayout(info, 1)

            btn = QPushButton("使用中" if is_active else "选择")
            btn.setEnabled(not is_active)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedWidth(74)
            if is_active:
                btn.setStyleSheet(
                    "QPushButton { background:#EAEFF9; color:#1D4ED8; border:none; border-radius:8px; padding:7px 10px; font-size:13px; font-weight:700; }"
                )
            else:
                btn.setStyleSheet(
                    "QPushButton { background:#1D4ED8; color:#FFFFFF; border:none; border-radius:8px; padding:7px 10px; font-size:13px; font-weight:600; }"
                    "QPushButton:hover { background:#1E40AF; }"
                )
                btn.clicked.connect(lambda checked=False, bid=b["id"]: self._select_book(bid))
            row.addWidget(btn)

            self.books_lay.addWidget(card)

        self.books_lay.addStretch()

    def _select_book(self, book_id: str) -> None:
        self.study_db.set_setting("active_book_id", book_id)
        dash = self.study_db.get_dashboard()
        self._book = dash["active_book"] or {}
        self._books = dash["books"]
        self._refresh_plan_view()
        self._rebuild_books_list()
        self.plan_updated.emit()
        self._switch_tab(0)
