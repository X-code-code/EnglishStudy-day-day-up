from __future__ import annotations

import sys
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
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
from .qt_ui.study_widgets import StudyArenaWidget
from .qt_ui.sync_page import SyncPageWidget
from .qt_ui.theme import APP_QSS
from .study_db import StudyDB
from .sync_service import LanSyncServer


STUDY_DB_PATH = PROJECT_ROOT / "data" / "study.db"


class VocabStudyMainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("专升本背词")
        self.resize(1160, 760)
        self.setMinimumSize(920, 620)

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

        # ---- Main Shell (Left Sidebar + Right Pages) ----
        shell = QWidget()
        shell.setObjectName("MainBg")
        shell_lay = QHBoxLayout(shell)
        shell_lay.setContentsMargins(0, 0, 0, 0)
        shell_lay.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(188)
        sb_lay = QVBoxLayout(sidebar)
        sb_lay.setContentsMargins(14, 22, 14, 16)
        sb_lay.setSpacing(6)

        brand_title = QLabel("专升本背词")
        brand_title.setObjectName("BrandTitle")
        sb_lay.addWidget(brand_title)
        sb_lay.addSpacing(18)

        self._nav_btns: dict[str, QPushButton] = {}
        for key, label in [
            ("home", "今日"),
            ("books", "词书"),
            ("extract", "提词"),
            ("sync", "同步"),
            ("settings", "设置"),
        ]:
            b = QPushButton(label)
            b.setObjectName("NavBtn")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda checked=False, k=key: self._switch_nav(k))
            sb_lay.addWidget(b)
            self._nav_btns[key] = b

        sb_lay.addStretch()
        shell_lay.addWidget(sidebar)

        self.page_stack = QStackedWidget()
        shell_lay.addWidget(self.page_stack, 1)

        # Page 0: Home Dashboard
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
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("background: #F5F7FA;")

        wrap = QWidget()
        wrap.setObjectName("MainBg")
        outer = QVBoxLayout(wrap)
        outer.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        outer.setContentsMargins(24, 28, 24, 24)

        inner = QWidget()
        inner.setMaximumWidth(820)
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)

        # Active Book Card
        hero = QFrame()
        hero.setObjectName("Card")
        h_lay = QVBoxLayout(hero)
        h_lay.setContentsMargins(22, 20, 22, 20)
        h_lay.setSpacing(12)

        h_top = QHBoxLayout()
        self.book_title_lbl = QLabel("专升本核心词汇")
        self.book_title_lbl.setStyleSheet("font-size:21px; font-weight:700; color:#0F172A;")
        h_top.addWidget(self.book_title_lbl, 1)

        sw_btn = QPushButton("切换词书")
        sw_btn.setObjectName("OutlineBtn")
        sw_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        sw_btn.clicked.connect(lambda: self._switch_nav("books"))
        h_top.addWidget(sw_btn)
        h_lay.addLayout(h_top)

        self.book_prog_bar = QProgressBar()
        self.book_prog_bar.setValue(0)
        h_lay.addWidget(self.book_prog_bar)

        stat_line = QHBoxLayout()
        self.book_stat_left = QLabel("已学 0 / 0")
        self.book_stat_left.setStyleSheet("font-size:12px; color:#64748B;")
        self.book_stat_right = QLabel("已斩 0 · 错词 0")
        self.book_stat_right.setStyleSheet("font-size:12px; color:#64748B;")
        stat_line.addWidget(self.book_stat_left)
        stat_line.addStretch()
        stat_line.addWidget(self.book_stat_right)
        h_lay.addLayout(stat_line)
        lay.addWidget(hero)

        # Today 3 Stat Cards
        cards_row = QHBoxLayout()
        cards_row.setSpacing(12)

        self.stat_new_num, self.stat_new_sub, c1 = self._make_stat_box("今日待学", "#0F172A")
        self.stat_rev_num, self.stat_rev_sub, c2 = self._make_stat_box("待复习", "#2563EB")
        self.stat_err_num, self.stat_err_sub, c3 = self._make_stat_box("错词", "#E86A33")
        cards_row.addWidget(c1)
        cards_row.addWidget(c2)
        cards_row.addWidget(c3)
        lay.addLayout(cards_row)

        # Flexible Word Count Adjuster (directly on Home!)
        plan_card = QFrame()
        plan_card.setObjectName("Card")
        p_lay = QHBoxLayout(plan_card)
        p_lay.setContentsMargins(20, 12, 20, 12)
        p_lay.setSpacing(16)

        p_lay.addWidget(QLabel("今日计划:"))
        self.home_goal_spin = QSpinBox()
        self.home_goal_spin.setRange(1, 500)
        self.home_goal_spin.setSingleStep(5)
        self.home_goal_spin.setSuffix(" 词")
        self.home_goal_spin.setMinimumWidth(92)
        self.home_goal_spin.valueChanged.connect(self._on_home_goal_changed)
        p_lay.addWidget(self.home_goal_spin)

        p_lay.addSpacing(12)
        p_lay.addWidget(QLabel("每组:"))
        self.home_group_spin = QSpinBox()
        self.home_group_spin.setRange(1, 100)
        self.home_group_spin.setSingleStep(5)
        self.home_group_spin.setSuffix(" 词")
        self.home_group_spin.setMinimumWidth(88)
        self.home_group_spin.valueChanged.connect(self._on_home_group_changed)
        p_lay.addWidget(self.home_group_spin)
        p_lay.addStretch()
        lay.addWidget(plan_card)

        # Two clean buttons: "学习" and "复习"
        launch_row = QHBoxLayout()
        launch_row.setSpacing(14)

        self.btn_start_new = QPushButton("学习")
        self.btn_start_new.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_start_new.setMinimumHeight(76)
        self.btn_start_new.setStyleSheet(
            """
            QPushButton {
                background-color: #2563EB;
                color: #FFFFFF;
                border: none;
                border-radius: 14px;
                font-size: 20px;
                font-weight: 700;
            }
            QPushButton:hover { background-color: #1D4ED8; }
            QPushButton:disabled { background-color: #CBD5E1; }
            """
        )
        self.btn_start_new.clicked.connect(lambda: self._launch_study("new", "normal"))
        launch_row.addWidget(self.btn_start_new, 1)

        self.btn_start_rev = QPushButton("复习")
        self.btn_start_rev.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_start_rev.setMinimumHeight(76)
        self.btn_start_rev.setStyleSheet(
            """
            QPushButton {
                background-color: #FFFFFF;
                color: #0F172A;
                border: 1.5px solid #CBD5E1;
                border-radius: 14px;
                font-size: 20px;
                font-weight: 700;
            }
            QPushButton:hover { border-color: #2563EB; background-color: #F8FAFC; }
            """
        )
        self.btn_start_rev.clicked.connect(self._on_click_review)
        launch_row.addWidget(self.btn_start_rev, 1)
        lay.addLayout(launch_row)

        # Minimal secondary actions
        q_row = QHBoxLayout()
        q_row.setSpacing(10)
        self.btn_wrong_only = QPushButton("错词复习")
        self.btn_wrong_only.setObjectName("OutlineBtn")
        self.btn_wrong_only.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_wrong_only.clicked.connect(lambda: self._launch_study("review", "wrong"))
        q_row.addWidget(self.btn_wrong_only)

        btn_exam = QPushButton("试卷提词")
        btn_exam.setObjectName("OutlineBtn")
        btn_exam.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_exam.clicked.connect(lambda: self._switch_nav("extract"))
        q_row.addWidget(btn_exam)
        q_row.addStretch()
        lay.addLayout(q_row)

        outer.addWidget(inner)
        scroll.setWidget(wrap)
        return scroll

    def _make_stat_box(self, label: str, num_color: str) -> tuple[QLabel, QLabel, QFrame]:
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(2)
        num_lbl = QLabel("0")
        num_lbl.setStyleSheet(f"font-size:28px; font-weight:700; color:{num_color};")
        title_lbl = QLabel(label)
        title_lbl.setStyleSheet("font-size:13px; font-weight:600; color:#334155;")
        sub_lbl = QLabel("")
        sub_lbl.setStyleSheet("font-size:12px; color:#94A3B8;")
        lay.addWidget(num_lbl)
        lay.addWidget(title_lbl)
        lay.addWidget(sub_lbl)
        return num_lbl, sub_lbl, card

    def _build_settings_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("MainBg")
        outer = QVBoxLayout(page)
        outer.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        outer.setContentsMargins(24, 24, 24, 24)

        inner = QWidget()
        inner.setMaximumWidth(680)
        lay = QVBoxLayout(inner)
        lay.setSpacing(14)

        title = QLabel("设置")
        title.setStyleSheet("font-size:18px; font-weight:700;")
        lay.addWidget(title)

        card = QFrame()
        card.setObjectName("Card")
        c_lay = QVBoxLayout(card)
        c_lay.setContentsMargins(20, 18, 20, 18)
        c_lay.setSpacing(16)

        # Accent toggle
        acc_row = QHBoxLayout()
        acc_info = QVBoxLayout()
        t1 = QLabel("发音口音")
        t1.setStyleSheet("font-size:14px; font-weight:700;")
        s1 = QLabel("缓存真人发音 MP3，无网使用系统语音")
        s1.setStyleSheet("font-size:12px; color:#64748B;")
        acc_info.addWidget(t1)
        acc_info.addWidget(s1)
        acc_row.addLayout(acc_info, 1)

        self.btn_us = QPushButton("美音 US")
        self.btn_uk = QPushButton("英音 UK")
        for b, acc in [(self.btn_us, "us"), (self.btn_uk, "uk")]:
            b.setObjectName("TabPill")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda checked=False, a=acc: self._set_accent(a))
            acc_row.addWidget(b)
        c_lay.addLayout(acc_row)

        # Daily new goal (free spinbox)
        goal_row = QHBoxLayout()
        goal_info = QVBoxLayout()
        t2 = QLabel("每日新词目标")
        t2.setStyleSheet("font-size:14px; font-weight:700;")
        s2 = QLabel("可自由设置每天背多少词（1 ~ 500）")
        s2.setStyleSheet("font-size:12px; color:#64748B;")
        goal_info.addWidget(t2)
        goal_info.addWidget(s2)
        goal_row.addLayout(goal_info, 1)

        self.set_goal_spin = QSpinBox()
        self.set_goal_spin.setRange(1, 500)
        self.set_goal_spin.setSuffix(" 词")
        self.set_goal_spin.setMinimumWidth(100)
        self.set_goal_spin.valueChanged.connect(self._on_settings_goal_changed)
        goal_row.addWidget(self.set_goal_spin)
        c_lay.addLayout(goal_row)

        # Group size (free spinbox)
        grp_row = QHBoxLayout()
        grp_info = QVBoxLayout()
        t3 = QLabel("每组单词数")
        t3.setStyleSheet("font-size:14px; font-weight:700;")
        s3 = QLabel("每一轮学习 / 复习的词数（1 ~ 100）")
        s3.setStyleSheet("font-size:12px; color:#64748B;")
        grp_info.addWidget(t3)
        grp_info.addWidget(s3)
        grp_row.addLayout(grp_info, 1)

        self.set_group_spin = QSpinBox()
        self.set_group_spin.setRange(1, 100)
        self.set_group_spin.setSuffix(" 词")
        self.set_group_spin.setMinimumWidth(100)
        self.set_group_spin.valueChanged.connect(self._on_settings_group_changed)
        grp_row.addWidget(self.set_group_spin)
        c_lay.addLayout(grp_row)

        lay.addWidget(card)
        outer.addWidget(inner)
        return page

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

    def refresh_dashboard(self) -> None:
        self._dashboard = self.study_db.get_dashboard()
        s = self._dashboard["settings"]
        book = self._dashboard["active_book"]
        today = self._dashboard["today"]

        self._syncing_controls = True
        try:
            self.home_goal_spin.setValue(int(s.get("daily_new_goal", 20)))
            self.home_group_spin.setValue(int(s.get("group_size", 10)))
            self.set_goal_spin.setValue(int(s.get("daily_new_goal", 20)))
            self.set_group_spin.setValue(int(s.get("group_size", 10)))
        finally:
            self._syncing_controls = False

        if book:
            self.book_title_lbl.setText(book["name"])
            total = max(1, book["total"])
            pct = min(100, round(((book["learned_count"] + book["chopped_count"]) / total) * 100))
            self.book_prog_bar.setValue(pct)
            self.book_stat_left.setText(f"已学 {book['learned_count']} / {book['total']}")
            self.book_stat_right.setText(f"已斩 {book['chopped_count']} · 错词 {book['wrong_count']}")

            self.stat_new_num.setText(str(today["need_new_today"]))
            self.stat_new_sub.setText(f"今日已学 {today['new_done']} / {s['daily_new_goal']}")
            self.stat_rev_num.setText(str(book["due_count"]))
            self.stat_rev_sub.setText(f"已学共 {book['learned_count']} 词")
            self.stat_err_num.setText(str(book["wrong_count"]))
            self.stat_err_sub.setText(f"今日拼写 {today['spell_done']}")

            self.btn_start_new.setEnabled(book["new_count"] > 0)
            self.btn_wrong_only.setVisible(book["wrong_count"] > 0)
            self.btn_wrong_only.setText(f"错词复习 ({book['wrong_count']})")

        acc = s.get("accent", "us")
        for b, val in [(self.btn_us, "us"), (self.btn_uk, "uk")]:
            b.setProperty("active", "true" if acc == val else "false")
            b.style().unpolish(b)
            b.style().polish(b)

    def _on_home_goal_changed(self, val: int) -> None:
        if self._syncing_controls:
            return
        self._set_goal(val)

    def _on_settings_goal_changed(self, val: int) -> None:
        if self._syncing_controls:
            return
        self._set_goal(val)

    def _on_home_group_changed(self, val: int) -> None:
        if self._syncing_controls:
            return
        self._set_group_size(val)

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

    def closeEvent(self, event) -> None:
        self.sync_server.stop()
        self.audio.shutdown()
        self.study_db.close()
        super().closeEvent(event)


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyleSheet(APP_QSS)
    win = VocabStudyMainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
