from __future__ import annotations

import ctypes
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .audio_service import NativeAudioPlayer
from .book_builder import ensure_builtin_books
from .config import PROJECT_ROOT, load_config
from .ecdict_setup import setup_ecdict
from .qt_ui.books_page import BooksPageWidget
from .qt_ui.extractor_page import ExtractorPageWidget
from .qt_ui.plan_dialog import BookCoverWidget, PlanAndBookDialog, estimate_days_left
from .qt_ui.study_widgets import StudyArenaWidget
from .qt_ui.sync_page import SyncPageWidget
from .qt_ui.theme import APP_QSS
from .study_db import StudyDB
from .sync_service import LanSyncServer


STUDY_DB_PATH = PROJECT_ROOT / "data" / "study.db"
_ASSETS_DIR = Path(__file__).resolve().parent / "assets"


def _load_app_icon() -> QIcon:
    ico = _ASSETS_DIR / "app_icon.ico"
    png = _ASSETS_DIR / "app_icon.png"
    if ico.exists():
        icon = QIcon(str(ico))
        if png.exists():
            icon.addFile(str(png))
        return icon
    if png.exists():
        return QIcon(str(png))
    return QIcon()

_ACTION_BTN_QSS = """
QPushButton {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #2559DE, stop:1 #1A47C2);
    color: #FFFFFF;
    border: 1px solid #173EB0;
    border-radius: 12px;
    font-size: 17px;
    font-weight: 700;
    letter-spacing: 2px;
}
QPushButton:hover {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #1F4FD1, stop:1 #163DB0);
}
QPushButton:pressed {
    background: #14379E;
}
QPushButton:disabled {
    background: #D6D3CB;
    border-color: #CCC8BE;
    color: #FAF9F6;
}
"""


_PILL_ACTIVE_QSS = (
    "QPushButton { background-color:#1C1917; color:#FFFFFF; border:none; border-radius:14px; "
    "padding:6px 12px; font-size:12px; font-weight:700; }"
)
_PILL_IDLE_QSS = (
    "QPushButton { background-color:#ECE9E0; color:#57534E; border:none; border-radius:14px; "
    "padding:6px 12px; font-size:12px; font-weight:600; }"
    "QPushButton:hover { background-color:#E2DEC9; color:#1C1917; }"
)


class RhythmStripWidget(QWidget):
    """7-day tactile learning rhythm dots driven by real daily_logs rows."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self._cells: list[tuple[QFrame, QLabel]] = []
        for _ in range(7):
            col = QVBoxLayout()
            col.setContentsMargins(0, 0, 0, 0)
            col.setSpacing(3)
            col.setAlignment(Qt.AlignmentFlag.AlignCenter)

            dot = QFrame()
            dot.setFixedSize(12, 12)
            lbl = QLabel("")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setStyleSheet("font-size:10px; color:#A8A29E;")
            col.addWidget(dot, 0, Qt.AlignmentFlag.AlignCenter)
            col.addWidget(lbl, 0, Qt.AlignmentFlag.AlignCenter)
            lay.addLayout(col)
            self._cells.append((dot, lbl))

    def set_days(self, recent_7: list[dict[str, Any]]) -> None:
        for (dot, lbl), item in zip(self._cells, recent_7):
            lbl.setText(item.get("weekday", ""))
            active = bool(item.get("active"))
            is_today = bool(item.get("is_today"))
            n_cnt = int(item.get("new_count", 0))
            r_cnt = int(item.get("review_count", 0))
            s_cnt = int(item.get("spell_count", 0))
            tip = f"{item.get('day', '')}：新学 {n_cnt} · 复习 {r_cnt} · 拼写 {s_cnt}"
            dot.setToolTip(tip)
            lbl.setToolTip(tip)

            if active:
                bg = "#1D4ED8" if not is_today else "#D97706"
                dot.setStyleSheet(f"background-color:{bg}; border:none; border-radius:4px;")
                lbl.setStyleSheet(
                    "font-size:10px; font-weight:700; color:#1C1917;" if is_today else "font-size:10px; color:#78716C;"
                )
            elif is_today:
                dot.setStyleSheet("background-color:#FFFFFF; border:1.8px solid #1D4ED8; border-radius:4px;")
                lbl.setStyleSheet("font-size:10px; font-weight:700; color:#1D4ED8;")
            else:
                dot.setStyleSheet("background-color:#E8E4DA; border:none; border-radius:4px;")
                lbl.setStyleSheet("font-size:10px; color:#A8A29E;")


class VocabStudyMainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("专升本背词")
        icon = _load_app_icon()
        if not icon.isNull():
            self.setWindowIcon(icon)
        self.resize(490, 660)
        # Allow free resizing cleanly across compact desk windows or full-screen monitors
        self.setMinimumSize(430, 560)

        cfg = load_config()
        if not cfg.dict_db_path.exists():
            setup_ecdict(cfg.dict_db_path, full=True)

        self.study_db = StudyDB(STUDY_DB_PATH)
        ensure_builtin_books(self.study_db, cfg.dict_db_path)

        self.audio = NativeAudioPlayer(self)
        self.sync_server = LanSyncServer(STUDY_DB_PATH, port=8765)

        self._dashboard: dict[str, Any] = {}
        self._syncing_controls = False
        self._build_ui()
        self.refresh_dashboard()

    def _build_ui(self) -> None:
        self.root_stack = QStackedWidget()
        self.setCentralWidget(self.root_stack)

        # ---- Main Shell (Minimal Editorial Top Header + Unrestricted Content Canvas) ----
        shell = QWidget()
        shell.setObjectName("MainBg")
        shell_lay = QVBoxLayout(shell)
        shell_lay.setContentsMargins(0, 0, 0, 0)
        shell_lay.setSpacing(0)

        top_nav = QFrame()
        top_nav.setObjectName("TopNav")
        top_nav.setFixedHeight(52)
        tn_lay = QHBoxLayout(top_nav)
        tn_lay.setContentsMargins(20, 0, 20, 0)
        tn_lay.setSpacing(6)

        self.brand_title = QLabel("专升本背词")
        self.brand_title.setObjectName("BrandTitle")
        tn_lay.addWidget(self.brand_title)

        tn_lay.addStretch(1)

        self._nav_btns: dict[str, QPushButton] = {}
        for key, label in [
            ("home", "今日"),
            ("books", "词书"),
            ("extract", "提词"),
            ("sync", "同步"),
            ("settings", "设置"),
        ]:
            b = QPushButton(label)
            b.setObjectName("TopNavBtn")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda checked=False, k=key: self._switch_nav(k))
            tn_lay.addWidget(b)
            self._nav_btns[key] = b

        tn_lay.addStretch(1)

        self.streak_pill = QLabel("待开启")
        self.streak_pill.setFixedHeight(26)
        self.streak_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.streak_pill.setStyleSheet(
            "background:#ECE9E0; color:#78716C; border-radius:13px; padding:0 12px; font-size:11px; font-weight:600;"
        )
        tn_lay.addWidget(self.streak_pill)

        shell_lay.addWidget(top_nav)

        self.page_stack = QStackedWidget()
        shell_lay.addWidget(self.page_stack, 1)

        # Page 0: Home Study Desk
        self.home_page = self._build_home_page()
        self.page_stack.addWidget(self.home_page)

        # Page 1: Books & Virtual Word List
        self.books_page = BooksPageWidget(self.study_db, self.audio)
        self.books_page.book_switched.connect(lambda _: self.refresh_dashboard())
        self.books_page.data_changed.connect(self.refresh_dashboard)
        self.page_stack.addWidget(self.books_page)

        # Page 2: Exam Extractor
        self.extract_page = ExtractorPageWidget(self.study_db)
        self.extract_page.imported_to_study.connect(self.refresh_dashboard)
        self.page_stack.addWidget(self.extract_page)

        # Page 3: LAN Sync
        self.sync_page = SyncPageWidget(self.sync_server)
        self.sync_page.sync_received.connect(lambda _: self.refresh_dashboard())
        self.page_stack.addWidget(self.sync_page)

        # Page 4: Settings
        self.settings_page = self._build_settings_page()
        self.page_stack.addWidget(self.settings_page)

        self.root_stack.addWidget(shell)

        # ---- Fullscreen Study Arena ----
        self.study_arena = StudyArenaWidget(self.study_db, self.audio)
        self.study_arena.exit_requested.connect(self._exit_study)
        self.root_stack.addWidget(self.study_arena)

        self._switch_nav("home")

    def _build_home_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setObjectName("MainBgScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        wrap = QWidget()
        wrap.setObjectName("MainBg")
        outer = QVBoxLayout(wrap)
        outer.setContentsMargins(20, 24, 20, 24)
        outer.setSpacing(14)

        # Optical-center vertical padding
        outer.addStretch(1)

        center_row = QHBoxLayout()
        center_row.addStretch(1)

        col = QWidget()
        col.setMaximumWidth(640)
        col.setMinimumWidth(360)
        col_lay = QVBoxLayout(col)
        # Generous shadow margin prevents QGraphicsDropShadowEffect clipping at card edges
        col_lay.setContentsMargins(20, 12, 20, 26)
        col_lay.setSpacing(14)

        # ---- Single Tactile Stationery Hero Card ----
        hero = QFrame()
        hero.setObjectName("HeroCard")
        shadow = QGraphicsDropShadowEffect(hero)
        shadow.setBlurRadius(28)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(28, 25, 23, 20))
        hero.setGraphicsEffect(shadow)

        h_lay = QVBoxLayout(hero)
        h_lay.setContentsMargins(32, 28, 32, 28)
        h_lay.setSpacing(22)

        # 1. Book Header (Cover + Title + 修改 + Sleek Progress)
        book_row = QHBoxLayout()
        book_row.setSpacing(16)

        self.home_cover = BookCoverWidget("zhuan_sheng_ben", w=58, h=76)
        book_row.addWidget(self.home_cover, 0, Qt.AlignmentFlag.AlignTop)

        book_meta = QVBoxLayout()
        book_meta.setSpacing(8)

        title_line = QHBoxLayout()
        self.book_title_lbl = QLabel("专升本核心词汇")
        self.book_title_lbl.setStyleSheet("font-size:19px; font-weight:700; color:#1C1917; border:none;")
        title_line.addWidget(self.book_title_lbl, 1)

        self.btn_modify = QPushButton("修改 ›")
        self.btn_modify.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_modify.setStyleSheet(
            "QPushButton { background:transparent; border:none; color:#78716C; font-size:13px; font-weight:600; padding:2px 4px; }"
            "QPushButton:hover { color:#1D4ED8; }"
        )
        self.btn_modify.clicked.connect(lambda: self._open_plan_dialog(0))
        title_line.addWidget(self.btn_modify)
        book_meta.addLayout(title_line)

        self.book_prog_bar = QProgressBar()
        self.book_prog_bar.setFixedHeight(6)
        self.book_prog_bar.setTextVisible(False)
        self.book_prog_bar.setValue(0)
        book_meta.addWidget(self.book_prog_bar)

        book_stat_line = QHBoxLayout()
        self.book_stat_left = QLabel("0 / 0")
        self.book_stat_left.setStyleSheet("font-size:12px; color:#8A837A; border:none;")
        self.book_stat_right = QLabel("剩余 0 天")
        self.book_stat_right.setStyleSheet("font-size:12px; color:#8A837A; border:none;")
        book_stat_line.addWidget(self.book_stat_left)
        book_stat_line.addStretch()
        book_stat_line.addWidget(self.book_stat_right)
        book_meta.addLayout(book_stat_line)

        book_row.addLayout(book_meta, 1)
        h_lay.addLayout(book_row)

        # Hairline divider
        divider = QFrame()
        divider.setFixedHeight(1)
        divider.setStyleSheet("background-color:#EFECE5; border:none;")
        h_lay.addWidget(divider)

        # 2. Today Plan + 7-Day Rhythm Dots
        plan_hdr = QHBoxLayout()
        lbl_plan = QLabel("今日计划")
        lbl_plan.setStyleSheet("font-size:15px; font-weight:700; color:#1C1917; border:none;")
        plan_hdr.addWidget(lbl_plan)
        plan_hdr.addStretch()
        self.rhythm_strip = RhythmStripWidget()
        plan_hdr.addWidget(self.rhythm_strip)
        h_lay.addLayout(plan_hdr)

        # 3. Clean Dual Counters (Zero box-in-box clutter, expressive numerals + mini momentum rail)
        metrics_row = QHBoxLayout()
        metrics_row.setSpacing(28)

        self.new_done_lbl, self.new_denom_lbl, self.new_rail, left_m = self._make_metric_col("已新学")
        self.rev_done_lbl, self.rev_denom_lbl, self.rev_rail, right_m = self._make_metric_col("已复习")
        metrics_row.addWidget(left_m, 1)
        metrics_row.addWidget(right_m, 1)
        h_lay.addLayout(metrics_row)

        # 4. Crisp Twin Primary Buttons ("学习" / "复习")
        launch_row = QHBoxLayout()
        launch_row.setSpacing(14)

        self.btn_start_new = QPushButton("学习")
        self.btn_start_new.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_start_new.setFixedHeight(54)
        self.btn_start_new.setStyleSheet(_ACTION_BTN_QSS)
        self.btn_start_new.clicked.connect(lambda: self._launch_study("new", "normal"))
        launch_row.addWidget(self.btn_start_new, 1)

        self.btn_start_rev = QPushButton("复习")
        self.btn_start_rev.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_start_rev.setFixedHeight(54)
        self.btn_start_rev.setStyleSheet(_ACTION_BTN_QSS)
        self.btn_start_rev.clicked.connect(self._on_click_review)
        launch_row.addWidget(self.btn_start_rev, 1)

        h_lay.addLayout(launch_row)
        col_lay.addWidget(hero)

        # Subtle floating footer strip (wrong-book quick drill only when needed)
        footer_row = QHBoxLayout()
        footer_row.addStretch()
        self.btn_wrong_only = QPushButton("")
        self.btn_wrong_only.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_wrong_only.setStyleSheet(
            "QPushButton { background:transparent; border:none; color:#78716C; font-size:12px; font-weight:600; padding:4px 8px; }"
            "QPushButton:hover { color:#B45309; }"
        )
        self.btn_wrong_only.clicked.connect(lambda: self._launch_study("review", "wrong"))
        footer_row.addWidget(self.btn_wrong_only)
        footer_row.addStretch()
        col_lay.addLayout(footer_row)

        center_row.addWidget(col, 1)
        center_row.addStretch(1)
        outer.addLayout(center_row)

        outer.addStretch(2)
        scroll.setWidget(wrap)
        return scroll

    def _make_metric_col(self, label: str) -> tuple[QLabel, QLabel, QProgressBar, QWidget]:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        cap = QLabel(label)
        cap.setStyleSheet("font-size:13px; color:#78716C; border:none;")
        lay.addWidget(cap)

        num_row = QHBoxLayout()
        num_row.setContentsMargins(0, 0, 0, 0)
        num_row.setSpacing(5)
        done_lbl = QLabel("0")
        done_lbl.setStyleSheet(
            "font-family: 'Bahnschrift', 'Segoe UI', sans-serif; "
            "font-size: 40px; font-weight: 700; color: #1C1917; border: none;"
        )
        denom_lbl = QLabel("/ 20")
        denom_lbl.setStyleSheet(
            "font-family: 'Bahnschrift', 'Segoe UI', sans-serif; "
            "font-size: 16px; color: #A8A29E; padding-top: 14px; border: none;"
        )
        num_row.addWidget(done_lbl)
        num_row.addWidget(denom_lbl)
        num_row.addStretch()
        lay.addLayout(num_row)

        rail = QProgressBar()
        rail.setFixedHeight(4)
        rail.setTextVisible(False)
        rail.setValue(0)
        lay.addWidget(rail)

        return done_lbl, denom_lbl, rail, box

    def _build_settings_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setObjectName("MainBgScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        page = QWidget()
        page.setObjectName("MainBg")
        outer = QVBoxLayout(page)
        outer.setContentsMargins(18, 20, 18, 24)
        outer.setSpacing(14)

        row_wrap = QHBoxLayout()
        row_wrap.addStretch(1)

        inner = QWidget()
        inner.setMaximumWidth(580)
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        title = QLabel("设置")
        title.setStyleSheet("font-size:18px; font-weight:700; color:#1C1917;")
        lay.addWidget(title)

        card = QFrame()
        card.setObjectName("Card")
        c_lay = QVBoxLayout(card)
        c_lay.setContentsMargins(18, 18, 18, 18)
        c_lay.setSpacing(18)

        # Accent toggle
        acc_row = QHBoxLayout()
        acc_row.setSpacing(10)
        acc_info = QVBoxLayout()
        acc_info.setSpacing(2)
        t1 = QLabel("发音口音")
        t1.setStyleSheet("font-size:14px; font-weight:700; border:none;")
        s1 = QLabel("优先播真人缓存，无网用系统语音")
        s1.setWordWrap(True)
        s1.setStyleSheet("font-size:12px; color:#78716C; border:none;")
        acc_info.addWidget(t1)
        acc_info.addWidget(s1)
        acc_row.addLayout(acc_info, 1)

        pills = QHBoxLayout()
        pills.setSpacing(6)
        self.btn_us = QPushButton("美音")
        self.btn_uk = QPushButton("英音")
        for b, acc in [(self.btn_us, "us"), (self.btn_uk, "uk")]:
            b.setFixedWidth(64)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda checked=False, a=acc: self._set_accent(a))
            pills.addWidget(b)
        acc_row.addLayout(pills)
        c_lay.addLayout(acc_row)

        # Daily new goal (free spinbox)
        goal_row = QHBoxLayout()
        goal_row.setSpacing(10)
        goal_info = QVBoxLayout()
        goal_info.setSpacing(2)
        t2 = QLabel("每日新词目标")
        t2.setStyleSheet("font-size:14px; font-weight:700; border:none;")
        s2 = QLabel("每日计划词数（1 ~ 500）")
        s2.setWordWrap(True)
        s2.setStyleSheet("font-size:12px; color:#78716C; border:none;")
        goal_info.addWidget(t2)
        goal_info.addWidget(s2)
        goal_row.addLayout(goal_info, 1)

        self.set_goal_spin = QSpinBox()
        self.set_goal_spin.setRange(1, 500)
        self.set_goal_spin.setSuffix(" 词")
        self.set_goal_spin.setFixedWidth(104)
        self.set_goal_spin.valueChanged.connect(self._on_settings_goal_changed)
        goal_row.addWidget(self.set_goal_spin)
        c_lay.addLayout(goal_row)

        # Group size (free spinbox)
        grp_row = QHBoxLayout()
        grp_row.setSpacing(10)
        grp_info = QVBoxLayout()
        grp_info.setSpacing(2)
        t3 = QLabel("每组单词数")
        t3.setStyleSheet("font-size:14px; font-weight:700; border:none;")
        s3 = QLabel("每轮学习 / 复习词数（1 ~ 100）")
        s3.setWordWrap(True)
        s3.setStyleSheet("font-size:12px; color:#78716C; border:none;")
        grp_info.addWidget(t3)
        grp_info.addWidget(s3)
        grp_row.addLayout(grp_info, 1)

        self.set_group_spin = QSpinBox()
        self.set_group_spin.setRange(1, 100)
        self.set_group_spin.setSuffix(" 词")
        self.set_group_spin.setFixedWidth(104)
        self.set_group_spin.valueChanged.connect(self._on_settings_group_changed)
        grp_row.addWidget(self.set_group_spin)
        c_lay.addLayout(grp_row)

        lay.addWidget(card)
        row_wrap.addWidget(inner, 99)
        row_wrap.addStretch(1)
        outer.addLayout(row_wrap)
        outer.addStretch(1)
        scroll.setWidget(page)
        return scroll

    def _switch_nav(self, key: str) -> None:
        idx_map = {"home": 0, "books": 1, "extract": 2, "sync": 3, "settings": 4}
        for k, b in self._nav_btns.items():
            b.setProperty("active", "true" if k == key else "false")
            b.style().unpolish(b)
            b.style().polish(b)
        self.page_stack.setCurrentIndex(idx_map[key])
        if key == "books":
            s = self._dashboard.get("settings", {})
            self.books_page.refresh(s.get("active_book_id", "zhuan_sheng_ben"), s.get("accent", "us"))
        elif key == "extract":
            self.extract_page.refresh_books()

    def _open_plan_dialog(self, initial_tab: int = 0) -> None:
        dlg = PlanAndBookDialog(self.study_db, initial_tab=initial_tab, parent=self)
        dlg.plan_updated.connect(self.refresh_dashboard)
        dlg.exec()

    def refresh_dashboard(self) -> None:
        self._dashboard = self.study_db.get_dashboard()
        s = self._dashboard["settings"]
        book = self._dashboard["active_book"]
        today = self._dashboard["today"]

        self._syncing_controls = True
        try:
            self.set_goal_spin.setValue(int(s.get("daily_new_goal", 20)))
            self.set_group_spin.setValue(int(s.get("group_size", 10)))
        finally:
            self._syncing_controls = False

        # Streak & 7-day rhythm strip from real daily_logs
        streak = int(today.get("streak_days", 0))
        today_done = int(today.get("new_done", 0)) + int(today.get("review_done", 0)) + int(today.get("spell_done", 0))
        if today_done > 0 and streak > 0:
            self.streak_pill.setText(f"连续 {streak} 天")
            self.streak_pill.setToolTip(f"连续打卡 {streak} 天 · 今日已学 {today.get('new_done', 0)} · 复习 {today.get('review_done', 0)}")
            self.streak_pill.setStyleSheet(
                "background:#FEF3C7; color:#92400E; border:1px solid #FDE68A; border-radius:13px; padding:0 12px; font-size:11px; font-weight:700;"
            )
        elif streak > 0:
            self.streak_pill.setText(f"连续 {streak} 天")
            self.streak_pill.setToolTip(f"已连续坚持 {streak} 天，今日尚未开始")
            self.streak_pill.setStyleSheet(
                "background:#EFECE5; color:#44403C; border:1px solid #DFDBD0; border-radius:13px; padding:0 12px; font-size:11px; font-weight:600;"
            )
        else:
            self.streak_pill.setText("待开启")
            self.streak_pill.setToolTip("完成今日第一个单词即可开启连续记录")
            self.streak_pill.setStyleSheet(
                "background:#ECE9E0; color:#78716C; border-radius:13px; padding:0 12px; font-size:11px; font-weight:600;"
            )

        self.rhythm_strip.set_days(today.get("recent_7", []))

        if book:
            goal = max(1, int(s.get("daily_new_goal", 20)))
            learned_total = int(book["learned_count"]) + int(book["chopped_count"])
            total = max(1, int(book["total"]))
            remaining_new = max(0, int(book["new_count"]))
            days_left = estimate_days_left(remaining_new, goal)

            self.home_cover.set_book(book["id"], book["name"])
            self.book_title_lbl.setText(book["name"])
            self.book_prog_bar.setValue(min(100, round(learned_total * 100 / total)))
            self.book_stat_left.setText(f"{learned_total} / {book['total']}")
            self.book_stat_right.setText(f"剩余 {days_left} 天" if days_left > 0 else "已全部学完")

            new_done = int(today["new_done"])
            rev_done = int(today["review_done"])
            rev_denom = max(rev_done, rev_done + int(book["due_count"]))

            self.new_done_lbl.setText(str(new_done))
            self.new_denom_lbl.setText(f"/ {goal}")
            new_pct = min(100, round(new_done * 100 / goal))
            self.new_rail.setValue(new_pct)
            self._set_rail_color(self.new_rail, "#15803D" if new_done >= goal else "#1D4ED8")

            self.rev_done_lbl.setText(str(rev_done))
            self.rev_denom_lbl.setText(f"/ {rev_denom}")
            rev_pct = min(100, round(rev_done * 100 / rev_denom)) if rev_denom > 0 else 0
            self.rev_rail.setValue(rev_pct)
            self._set_rail_color(self.rev_rail, "#15803D" if rev_denom > 0 and rev_done >= rev_denom else "#1D4ED8")

            self.btn_start_new.setEnabled(book["new_count"] > 0)
            self.btn_wrong_only.setVisible(book["wrong_count"] > 0)
            self.btn_wrong_only.setText(f"巩固错词 ({book['wrong_count']}) ›")

        acc = s.get("accent", "us")
        for b, val in [(self.btn_us, "us"), (self.btn_uk, "uk")]:
            b.setStyleSheet(_PILL_ACTIVE_QSS if acc == val else _PILL_IDLE_QSS)

    @staticmethod
    def _set_rail_color(bar: QProgressBar, color: str) -> None:
        bar.setStyleSheet(
            f"QProgressBar {{ background-color:#ECE9E0; border:none; border-radius:2px; height:4px; }}"
            f"QProgressBar::chunk {{ background-color:{color}; border-radius:2px; }}"
        )

    def _on_settings_goal_changed(self, val: int) -> None:
        if self._syncing_controls:
            return
        self._set_goal(val)

    def _on_settings_group_changed(self, val: int) -> None:
        if self._syncing_controls:
            return
        self._set_group_size(val)

    def _set_accent(self, accent: str) -> None:
        self.study_db.set_setting("accent", accent)
        self.refresh_dashboard()

    def _set_goal(self, goal: int) -> None:
        self.study_db.set_setting("daily_new_goal", str(goal))
        self.refresh_dashboard()

    def _set_group_size(self, group_size: int) -> None:
        self.study_db.set_setting("group_size", str(group_size))
        self.refresh_dashboard()

    def _on_click_review(self) -> None:
        book = self._dashboard.get("active_book")
        scope = "normal" if (book and book["due_count"] > 0) else "all_learned"
        self._launch_study("review", scope)

    def _launch_study(self, mode: str, scope: str) -> None:
        book = self._dashboard.get("active_book")
        if not book:
            return
        s = self._dashboard["settings"]
        accent = s.get("accent", "us")
        group_sz = int(s.get("group_size", 10))
        if mode == "new":
            need_today = int(self._dashboard["today"]["need_new_today"])
            if 0 < need_today < group_sz:
                group_sz = need_today
        self.root_stack.setCurrentWidget(self.study_arena)
        self.study_arena.start_session(book["id"], book["name"], mode=mode, scope=scope, accent=accent, group_size=group_sz)

    def _exit_study(self) -> None:
        self.root_stack.setCurrentIndex(0)
        self.refresh_dashboard()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        # Keep top bar breathing cleanly when user resizes into a compact desk pane
        if hasattr(self, "brand_title"):
            self.brand_title.setVisible(self.width() >= 640)

    def closeEvent(self, event) -> None:
        self.extract_page.cleanup()
        self.sync_server.stop()
        self.audio.shutdown()
        self.study_db.close()
        super().closeEvent(event)


def main() -> int:
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("wordbook.study.desktop.1")
        except Exception:
            pass
    app = QApplication.instance() or QApplication(sys.argv)
    icon = _load_app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)
    app.setStyleSheet(APP_QSS)
    win = VocabStudyMainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
