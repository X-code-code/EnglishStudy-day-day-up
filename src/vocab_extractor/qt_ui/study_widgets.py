from __future__ import annotations

import random
from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..audio_service import NativeAudioPlayer
from ..study_db import StudyDB
from .word_detail_widget import WordDetailWidget, highlight_target_html


class AutoWrapLabel(QLabel):
    """QLabel with wordWrap + RichText that accurately reserves height for its current width."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self._last_sync_width = -1
        self._syncing = False

    def _sync_min_height(self, force: bool = False) -> None:
        if self._syncing:
            return
        if not self.text():
            if self.minimumHeight() != 0:
                self.setMinimumHeight(0)
            return
        w = self.width() if self.width() >= 200 else 580
        if not force and w == self._last_sync_width:
            return
        self._last_sync_width = w
        target_h = max(24, self.heightForWidth(w) + 6)
        if self.minimumHeight() != target_h:
            self._syncing = True
            try:
                self.setMinimumHeight(target_h)
            finally:
                self._syncing = False

    def setText(self, text: str) -> None:
        super().setText(text)
        self._sync_min_height(force=True)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if event.size().width() != self._last_sync_width:
            self._sync_min_height(force=False)


class OptionButtonCard(QFrame):
    """Clickable 4-choice option card supporting multi-line English reveal + right-side ×/✓."""

    clicked = Signal(int)

    def __init__(self, index: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.index = index
        self._state = "normal"
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(60)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(18, 12, 18, 12)
        lay.setSpacing(12)

        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        self.reveal_lbl = QLabel("")
        self.reveal_lbl.setStyleSheet("font-size: 16px; font-weight: 700; color: #1E293B; border: none; background: transparent;")
        self.reveal_lbl.setVisible(False)
        self.meaning_lbl = QLabel("")
        self.meaning_lbl.setWordWrap(True)
        self.meaning_lbl.setStyleSheet("font-size: 15px; color: #1E293B; border: none; background: transparent;")
        text_col.addWidget(self.reveal_lbl)
        text_col.addWidget(self.meaning_lbl)
        lay.addLayout(text_col, 1)

        self.mark_lbl = QLabel("")
        self.mark_lbl.setStyleSheet("font-size: 20px; font-weight: 700; border: none; background: transparent;")
        self.mark_lbl.setVisible(False)
        lay.addWidget(self.mark_lbl, 0, Qt.AlignmentFlag.AlignCenter)

        self._apply_style("normal")

    def set_option(self, word_str: str, meaning: str, state: str = "normal") -> None:
        self._word_str = word_str
        self._state = state
        self.meaning_lbl.setText(meaning)
        self._apply_style(state)

    def _apply_style(self, state: str) -> None:
        if state == "wrong":
            self.setStyleSheet(
                "OptionButtonCard { background-color: #F5DFDF; border: 1px solid #EECECE; border-radius: 14px; }"
            )
            self.reveal_lbl.setText(getattr(self, "_word_str", ""))
            self.reveal_lbl.setVisible(True)
            self.meaning_lbl.setStyleSheet("font-size: 14px; color: #64748B; border: none; background: transparent;")
            self.mark_lbl.setText("×")
            self.mark_lbl.setStyleSheet("font-size: 22px; font-weight: 700; color: #D94444; border: none; background: transparent;")
            self.mark_lbl.setVisible(True)
        elif state == "correct":
            self.setStyleSheet(
                "OptionButtonCard { background-color: #DCFCE7; border: 1px solid #86EFAC; border-radius: 14px; }"
            )
            self.reveal_lbl.setVisible(False)
            self.meaning_lbl.setStyleSheet("font-size: 15px; font-weight: 600; color: #166534; border: none; background: transparent;")
            self.mark_lbl.setText("✓")
            self.mark_lbl.setStyleSheet("font-size: 20px; font-weight: 700; color: #16A34A; border: none; background: transparent;")
            self.mark_lbl.setVisible(True)
        else:
            self.setStyleSheet(
                "OptionButtonCard { background-color: #FFFFFF; border: 1px solid #E8E4DA; border-radius: 14px; }"
                "OptionButtonCard:hover { border-color: #C7C1B5; background-color: #FCFBF8; }"
            )
            self.reveal_lbl.setVisible(False)
            self.meaning_lbl.setStyleSheet("font-size: 15px; color: #1C1917; border: none; background: transparent;")
            self.mark_lbl.setVisible(False)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._state == "normal":
            self.clicked.emit(self.index)
        super().mousePressEvent(event)


class StudySpellWidget(QWidget):
    """Stage B of Review Mode: clean spelling test with orange-red error display + built-in keyboard."""

    passed = Signal(bool)  # had_error
    chop_requested = Signal()
    back_requested = Signal()

    KB_ROWS = [
        list("qwertyuiop"),
        list("asdfghjkl"),
        list("zxcvbnm"),
    ]

    def __init__(self, audio: NativeAudioPlayer, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.audio = audio
        self._word: dict[str, Any] = {}
        self._accent = "us"
        self._typed = ""
        self._wrong_shown = False
        self._had_error = False
        self._locked_pass = False
        self._show_hint = False
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Top bar
        top_wrap = QWidget()
        top_wrap.setMaximumWidth(700)
        top_lay = QHBoxLayout(top_wrap)
        top_lay.setContentsMargins(16, 12, 16, 6)

        back_btn = QPushButton("‹")
        back_btn.setObjectName("GhostBtn")
        back_btn.setStyleSheet("font-size: 24px; padding: 0 8px;")
        back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        back_btn.clicked.connect(self.back_requested.emit)
        top_lay.addWidget(back_btn)

        self.remain_lbl = QLabel("需拼写 10")
        self.remain_lbl.setStyleSheet("font-size: 14px; color: #64748B;")
        top_lay.addWidget(self.remain_lbl)

        self.last_done_lbl = QLabel("")
        self.last_done_lbl.setStyleSheet("font-size: 13px; color: #94A3B8; padding-left: 10px;")
        top_lay.addWidget(self.last_done_lbl, 1)

        hint_top_btn = QPushButton("提示")
        hint_top_btn.setObjectName("GhostBtn")
        hint_top_btn.setStyleSheet("font-size: 12px; color: #64748B; padding: 4px 10px;")
        hint_top_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        hint_top_btn.clicked.connect(self._toggle_hint)
        top_lay.addWidget(hint_top_btn)

        top_outer = QHBoxLayout()
        top_outer.addStretch()
        top_outer.addWidget(top_wrap, 1)
        top_outer.addStretch()
        root.addLayout(top_outer)

        # Center area
        center = QVBoxLayout()
        center.setAlignment(Qt.AlignmentFlag.AlignCenter)
        center.setSpacing(8)
        center.setContentsMargins(24, 16, 24, 16)

        self.typed_lbl = QLabel("|")
        self.typed_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.typed_lbl.setStyleSheet("font-size: 40px; font-weight: 700; color: #161B26;")
        center.addWidget(self.typed_lbl)

        self.correct_reveal_lbl = QLabel("")
        self.correct_reveal_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.correct_reveal_lbl.setStyleSheet("font-size: 36px; font-weight: 700; color: #161B26;")
        self.correct_reveal_lbl.setVisible(False)
        center.addWidget(self.correct_reveal_lbl)

        self.meaning_lbl = QLabel("")
        self.meaning_lbl.setWordWrap(True)
        self.meaning_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.meaning_lbl.setStyleSheet("font-size: 17px; color: #334155;")
        center.addWidget(self.meaning_lbl)

        self.hint_lbl = QLabel("")
        self.hint_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint_lbl.setStyleSheet("font-size: 13px; color: #64748B;")
        self.hint_lbl.setVisible(False)
        center.addWidget(self.hint_lbl)

        root.addLayout(center, 1)

        # Utility row (斩 / 💡 / 🔊)
        util_wrap = QWidget()
        util_wrap.setMaximumWidth(560)
        util_lay = QHBoxLayout(util_wrap)
        util_lay.setContentsMargins(16, 4, 16, 8)
        for text, slot in [("斩", self.chop_requested.emit), ("提示", self._toggle_hint), ("发音", self._replay_audio)]:
            b = QPushButton(text)
            b.setObjectName("GhostBtn")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(slot)
            util_lay.addWidget(b)
        util_outer = QHBoxLayout()
        util_outer.addStretch()
        util_outer.addWidget(util_wrap, 1)
        util_outer.addStretch()
        root.addLayout(util_outer)

        # Soft QWERTY keyboard + action row
        kb_bg = QFrame()
        kb_bg.setStyleSheet("background-color: #EBEEF3; border-top: 1px solid #DDE2EB;")
        kb_outer = QVBoxLayout(kb_bg)
        kb_outer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        kb_outer.setContentsMargins(12, 10, 12, 14)

        kb_inner = QWidget()
        kb_inner.setMaximumWidth(640)
        kb_inner.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        kb_lay = QVBoxLayout(kb_inner)
        kb_lay.setContentsMargins(0, 0, 0, 0)
        kb_lay.setSpacing(7)

        for r_idx, row_chars in enumerate(self.KB_ROWS):
            row_lay = QHBoxLayout()
            row_lay.setSpacing(6)
            if r_idx == 2:
                row_lay.addStretch(1)
            for ch in row_chars:
                btn = QPushButton(ch)
                btn.setObjectName("KeyBtn")
                btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(lambda checked=False, c=ch: self._append_char(c))
                row_lay.addWidget(btn, 2)
            if r_idx == 2:
                bk = QPushButton("⌫")
                bk.setObjectName("KeyBackBtn")
                bk.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                bk.setCursor(Qt.CursorShape.PointingHandCursor)
                bk.clicked.connect(self._backspace)
                row_lay.addWidget(bk, 3)
            kb_lay.addLayout(row_lay)

        act_row = QHBoxLayout()
        act_row.setSpacing(10)
        self.skip_btn = QPushButton("下一题")
        self.skip_btn.setObjectName("SoftBlueBtn")
        self.skip_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.skip_btn.setMinimumHeight(42)
        self.skip_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.skip_btn.clicked.connect(self._on_skip_or_next)
        act_row.addWidget(self.skip_btn, 1)

        self.submit_btn = QPushButton("提交 (Enter)")
        self.submit_btn.setObjectName("PrimaryBtn")
        self.submit_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.submit_btn.setMinimumHeight(42)
        self.submit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.submit_btn.clicked.connect(self._submit)
        act_row.addWidget(self.submit_btn, 2)
        kb_lay.addLayout(act_row)

        kb_outer.addWidget(kb_inner)
        root.addWidget(kb_bg)

    def start_word(
        self,
        word_data: dict[str, Any],
        remaining: int,
        last_done: tuple[str, str] | None,
        accent: str,
    ) -> None:
        self._word = word_data
        self._accent = accent
        self._typed = ""
        self._wrong_shown = False
        self._had_error = False
        self._locked_pass = False
        self._show_hint = False

        self.remain_lbl.setText(f"需拼写 {remaining}")
        if last_done:
            self.last_done_lbl.setText(f"|  ✓ {last_done[0]}: {last_done[1]}")
        else:
            self.last_done_lbl.setText("")

        self.meaning_lbl.setText(word_data.get("primary_meaning", ""))
        self.correct_reveal_lbl.setVisible(False)
        self.hint_lbl.setVisible(False)
        self._refresh_typing_display()
        self.setFocus()
        self.audio.play(word_data.get("display_word", ""), accent)

    def _refresh_typing_display(self) -> None:
        if self._wrong_shown:
            self.typed_lbl.setText(self._typed or "（未输入）")
            self.typed_lbl.setStyleSheet("font-size: 40px; font-weight: 700; color: #E86A33;")
            self.correct_reveal_lbl.setText(self._word.get("display_word", ""))
            self.correct_reveal_lbl.setVisible(True)
            self.submit_btn.setEnabled(True)
            return

        self.correct_reveal_lbl.setVisible(False)
        if self._locked_pass:
            self.typed_lbl.setText(self._typed)
            self.typed_lbl.setStyleSheet("font-size: 40px; font-weight: 700; color: #16A34A;")
        else:
            self.typed_lbl.setText(f"{self._typed}|")
            self.typed_lbl.setStyleSheet("font-size: 40px; font-weight: 700; color: #161B26;")
        self.submit_btn.setEnabled(bool(self._typed.strip()))

    def _append_char(self, ch: str) -> None:
        if self._locked_pass:
            return
        if self._wrong_shown:
            self._wrong_shown = False
            self._typed = ""
        if len(self._typed) < 36:
            self._typed += ch
        self._refresh_typing_display()

    def _backspace(self) -> None:
        if self._locked_pass:
            return
        if self._wrong_shown:
            self._wrong_shown = False
            self._typed = ""
        else:
            self._typed = self._typed[:-1]
        self._refresh_typing_display()

    def _submit(self) -> None:
        if self._locked_pass:
            return
        candidate = self._typed.strip().lower()
        expected = self._word.get("display_word", "").strip().lower()
        if not candidate:
            return

        if candidate == expected:
            self._wrong_shown = False
            self._locked_pass = True
            self._refresh_typing_display()
            self.audio.play(self._word.get("display_word", ""), self._accent)
            QTimer.singleShot(250, lambda: self.passed.emit(self._had_error))
        else:
            self._had_error = True
            self._wrong_shown = True
            self._refresh_typing_display()
            self.audio.play(self._word.get("display_word", ""), self._accent)

    def _on_skip_or_next(self) -> None:
        if self._locked_pass:
            return
        if not self._wrong_shown:
            self._had_error = True
            self._wrong_shown = True
            self._refresh_typing_display()
            self.audio.play(self._word.get("display_word", ""), self._accent)
            return
        self.passed.emit(True)

    def _toggle_hint(self) -> None:
        self._show_hint = not self._show_hint
        if self._show_hint:
            disp = self._word.get("display_word", "")
            ph = self._word.get("phonetic_us" if self._accent == "us" else "phonetic_uk", "")
            prefix = disp[: min(2, max(1, len(disp) // 3))]
            masked = prefix + " " + "_ " * max(0, len(disp) - len(prefix))
            ph_str = f"/{ph.strip('/')}/  ·  " if ph else ""
            self.hint_lbl.setText(f"{ph_str}{masked}")
        self.hint_lbl.setVisible(self._show_hint)

    def _replay_audio(self) -> None:
        self.audio.play(self._word.get("display_word", ""), self._accent)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        text = event.text()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._submit()
            return
        if key == Qt.Key.Key_Backspace:
            self._backspace()
            return
        if text and len(text) == 1 and (text.isalpha() or text in "-' "):
            self._append_char(text.lower())
            return
        super().keyPressEvent(event)


class StudyArenaWidget(QWidget):
    """
    Full Baicizhan dual-mode study engine (10 words per group):
    - mode='new': sentence 4-choice -> 1st err CN translation -> 2nd err EN def -> 3rd err WordDetail -> retry loop
    - mode='review': Stage A bare-word 4-choice (1st err sentence -> 2nd err root -> 3rd err WordDetail) -> Stage B spelling -> retry loop
    """

    exit_requested = Signal()

    def __init__(
        self,
        study_db: StudyDB,
        audio: NativeAudioPlayer,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.study_db = study_db
        self.audio = audio
        self._book_id = "zhuan_sheng_ben"
        self._book_name = ""
        self._mode = "new"
        self._scope = "normal"
        self._accent = "us"

        self._group_words: list[dict[str, Any]] = []
        self._choice_queue: list[dict[str, Any]] = []
        self._choice_retry: dict[str, dict[str, Any]] = {}
        self._words_had_choice_err: set[str] = set()
        self._chopped_words: set[str] = set()

        self._spell_queue: list[dict[str, Any]] = []
        self._spell_retry: dict[str, dict[str, Any]] = {}

        self._wrong_picks: set[int] = set()
        self._hint_level = 0
        self._locked_choice = False
        self._hide_sentence = False
        self._last_done: tuple[str, str] | None = None

        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        root.addWidget(self.stack)

        # Page 0: 4-Choice Page
        self.choice_page = self._build_choice_page()
        self.stack.addWidget(self.choice_page)

        # Page 1: Full Word Detail (on 3rd error)
        self.detail_page = WordDetailWidget(self.study_db, self.audio)
        self.detail_page.next_clicked.connect(self._on_return_from_detail)
        self.detail_page.chop_clicked.connect(self._on_chop_current)
        self.detail_page.word_updated.connect(self._on_word_updated)
        self.stack.addWidget(self.detail_page)

        # Page 2: Spelling Test Stage
        self.spell_page = StudySpellWidget(self.audio)
        self.spell_page.passed.connect(self._on_spell_pass)
        self.spell_page.chop_requested.connect(self._on_chop_current)
        self.spell_page.back_requested.connect(self.exit_requested.emit)
        self.stack.addWidget(self.spell_page)

        # Page 3: Group Done / Empty Page
        self.done_page = self._build_done_page()
        self.stack.addWidget(self.done_page)

    def _build_choice_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("MainBg")
        outer = QVBoxLayout(page)
        outer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        outer.setContentsMargins(18, 12, 18, 16)

        inner = QWidget()
        inner.setMaximumWidth(660)
        inner.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        # Top Bar
        top_lay = QHBoxLayout()
        back_btn = QPushButton("‹")
        back_btn.setObjectName("GhostBtn")
        back_btn.setStyleSheet("font-size: 24px; padding: 0 8px;")
        back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        back_btn.clicked.connect(self.exit_requested.emit)
        top_lay.addWidget(back_btn)

        self.choice_remain_lbl = QLabel("需学习 10")
        self.choice_remain_lbl.setStyleSheet("font-size: 13px; font-weight: 600; color: #78716C;")
        top_lay.addWidget(self.choice_remain_lbl)

        self.choice_last_lbl = QLabel("")
        self.choice_last_lbl.setStyleSheet("font-size: 12px; color: #A8A29E; padding-left: 10px;")
        top_lay.addWidget(self.choice_last_lbl, 1)

        self.hide_sent_btn = QPushButton("隐藏例句")
        self.hide_sent_btn.setObjectName("GhostBtn")
        self.hide_sent_btn.setStyleSheet("font-size: 12px; color: #78716C; padding: 4px 10px;")
        self.hide_sent_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hide_sent_btn.clicked.connect(self._toggle_hide_sentence)
        top_lay.addWidget(self.hide_sent_btn)
        lay.addLayout(top_lay)

        self.choice_prog = QProgressBar()
        self.choice_prog.setFixedHeight(3)
        self.choice_prog.setTextVisible(False)
        self.choice_prog.setValue(0)
        lay.addWidget(self.choice_prog)

        self.banner_lbl = QLabel("")
        self.banner_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.banner_lbl.setStyleSheet(
            "background: #EAEFF9; color: #1D4ED8; font-size: 13px; font-weight: 600; padding: 7px 14px; border-radius: 8px;"
        )
        self.banner_lbl.setVisible(False)
        lay.addWidget(self.banner_lbl)

        # Hero word + phonetic + context (NO AlignCenter on QVBoxLayout so wrapped labels use full width!)
        hero = QVBoxLayout()
        hero.setSpacing(8)
        lay.addStretch(1)

        self.hero_word_lbl = QLabel("")
        self.hero_word_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hero_word_lbl.setStyleSheet("font-size: 42px; font-weight: 700; color: #1C1917;")
        hero.addWidget(self.hero_word_lbl)

        ph_row = QHBoxLayout()
        ph_row.addStretch()
        self.hero_phonetic_btn = QPushButton("")
        self.hero_phonetic_btn.setObjectName("PhoneticPill")
        self.hero_phonetic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hero_phonetic_btn.clicked.connect(self._replay_choice_audio)
        ph_row.addWidget(self.hero_phonetic_btn)
        ph_row.addStretch()
        hero.addLayout(ph_row)

        badge_row = QHBoxLayout()
        badge_row.addStretch()
        self.exam_badge_lbl = QLabel("试卷原句")
        self.exam_badge_lbl.setStyleSheet(
            "background: #FEF3C7; color: #B45309; font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 5px;"
        )
        self.exam_badge_lbl.setVisible(False)
        badge_row.addWidget(self.exam_badge_lbl)
        badge_row.addStretch()
        hero.addLayout(badge_row)

        self.sent_en_lbl = AutoWrapLabel("")
        self.sent_en_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sent_en_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.sent_en_lbl.setStyleSheet("font-size: 16px; color: #1F2937; padding: 6px 20px;")
        hero.addWidget(self.sent_en_lbl)

        self.hint1_lbl = AutoWrapLabel("")
        self.hint1_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint1_lbl.setStyleSheet("font-size: 14px; color: #64748B; padding: 2px 20px;")
        self.hint1_lbl.setVisible(False)
        hero.addWidget(self.hint1_lbl)

        self.hint2_lbl = AutoWrapLabel("")
        self.hint2_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint2_lbl.setStyleSheet("font-size: 13px; color: #94A3B8; padding: 2px 20px;")
        self.hint2_lbl.setVisible(False)
        hero.addWidget(self.hint2_lbl)

        lay.addLayout(hero)
        lay.addStretch(1)

        # 4 Option Cards
        self.option_cards: list[OptionButtonCard] = []
        opts_lay = QVBoxLayout()
        opts_lay.setSpacing(10)
        for i in range(4):
            card = OptionButtonCard(i)
            card.clicked.connect(self._on_option_clicked)
            opts_lay.addWidget(card)
            self.option_cards.append(card)
        lay.addLayout(opts_lay)

        # Bottom utility bar
        bot_lay = QHBoxLayout()
        bot_lay.setContentsMargins(0, 8, 0, 4)
        for text, slot in [("斩", self._on_chop_current), ("提示", self._manual_hint), ("发音", self._replay_choice_audio)]:
            b = QPushButton(text)
            b.setObjectName("GhostBtn")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(slot)
            bot_lay.addWidget(b)
        lay.addLayout(bot_lay)

        outer.addWidget(inner)
        return page

    def _build_done_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("MainBg")
        lay = QVBoxLayout(page)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.setSpacing(14)

        done_badge = QLabel("✓")
        done_badge.setFixedSize(64, 64)
        done_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        done_badge.setStyleSheet(
            "background-color: #DCFCE7; color: #15803D; border-radius: 32px; font-size: 28px; font-weight: 700;"
        )
        lay.addWidget(done_badge, 0, Qt.AlignmentFlag.AlignCenter)

        self.done_title_lbl = QLabel("本组已完成")
        self.done_title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.done_title_lbl.setStyleSheet("font-size: 22px; font-weight: 700; color: #1C1917;")
        lay.addWidget(self.done_title_lbl)

        self.done_sub_lbl = QLabel("")
        self.done_sub_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.done_sub_lbl.setStyleSheet("font-size: 14px; color: #78716C;")
        lay.addWidget(self.done_sub_lbl)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(12)
        btn_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        back_b = QPushButton("返回")
        back_b.setObjectName("OutlineBtn")
        back_b.setCursor(Qt.CursorShape.PointingHandCursor)
        back_b.clicked.connect(self.exit_requested.emit)
        btn_row.addWidget(back_b)

        self.next_group_btn = QPushButton("继续下一组")
        self.next_group_btn.setObjectName("PrimaryBtn")
        self.next_group_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.next_group_btn.clicked.connect(self._load_next_group)
        btn_row.addWidget(self.next_group_btn)
        lay.addLayout(btn_row)
        return page

    def start_session(
        self,
        book_id: str,
        book_name: str,
        mode: str,
        scope: str,
        accent: str,
        group_size: int = 10,
    ) -> None:
        self._book_id = book_id
        self._book_name = book_name
        self._mode = mode
        self._scope = scope
        self._accent = accent
        self._group_size = max(1, int(group_size))
        self._last_done = None
        self.next_group_btn.setText(f"继续下一组 ({self._group_size}词)")
        self._load_next_group()

    def _load_next_group(self) -> None:
        self._words_had_choice_err.clear()
        self._chopped_words.clear()
        self._choice_retry.clear()
        self._spell_retry.clear()
        self.banner_lbl.setVisible(False)

        group_sz = getattr(self, "_group_size", 10)
        sess = self.study_db.build_study_session(self._book_id, mode=self._mode, group_size=group_sz, scope=self._scope)
        self._group_words = sess["words"]
        self._choice_queue = list(self._group_words)

        if not self._group_words:
            self.done_title_lbl.setText(
                "这本词书的新词已经学完啦" if self._mode == "new" else "当前没有需要复习的单词"
            )
            self.done_sub_lbl.setText(f"{self._book_name} · 可切换其他词书或去「词书与词表」看看")
            self.next_group_btn.setVisible(False)
            self.stack.setCurrentWidget(self.done_page)
            return

        # Warm MP3 cache for all 10 words in background for instant zero-lag sound!
        self.audio.prefetch_words([w.get("display_word", "") for w in self._group_words], self._accent)
        self._show_current_choice_word()

    def _show_banner(self, text: str) -> None:
        self.banner_lbl.setText(text)
        self.banner_lbl.setVisible(True)
        QTimer.singleShot(2600, lambda: self.banner_lbl.setVisible(False) if self.banner_lbl.text() == text else None)

    def _show_current_choice_word(self) -> None:
        if not self._choice_queue:
            return
        w = self._choice_queue[0]
        self._wrong_picks.clear()
        self._hint_level = 0
        self._locked_choice = False

        remain = len(self._choice_queue) + len(self._choice_retry)
        total_grp = max(1, len(self._group_words))
        done_grp = max(0, total_grp - len(self._choice_queue))
        self.choice_prog.setValue(min(100, round(done_grp * 100 / total_grp)))
        prefix = "需学习" if self._mode == "new" else "需复习"
        self.choice_remain_lbl.setText(f"{prefix} {remain}")
        if self._last_done:
            self.choice_last_lbl.setText(f"|  ✓ {self._last_done[0]}: {self._last_done[1]}")
        else:
            self.choice_last_lbl.setText("")

        disp = w.get("display_word", "")
        self.hero_word_lbl.setText(disp)
        ph = str(w.get("phonetic_us" if self._accent == "us" else "phonetic_uk", "") or w.get("phonetic_us", "")).strip("/")
        tag = "英" if self._accent == "uk" else "美"
        self.hero_phonetic_btn.setText(f"[{tag}]  /{ph}/" if ph else f"[{tag}] 点击发音")

        self._refresh_choice_hints()
        opts = w.get("options") or []
        for i, card in enumerate(self.option_cards):
            if i < len(opts):
                card.setVisible(True)
                card.set_option(opts[i]["word"], opts[i]["meaning"], "normal")
            else:
                card.setVisible(False)

        self.stack.setCurrentWidget(self.choice_page)
        self.setFocus()
        self.audio.play(disp, self._accent)

    def _refresh_choice_hints(self) -> None:
        if not self._choice_queue:
            return
        w = self._choice_queue[0]
        sents = w.get("sentences") or []
        s0 = sents[0] if sents else None

        # Sentence display rule:
        # - New mode: always show English sentence (unless hidden); 1st err -> Chinese translation; 2nd err -> EN def
        # - Review mode: initial bare word; 1st err -> English sentence; 2nd err -> root mnemonic
        show_sent = (not self._hide_sentence) and (self._mode == "new" or self._hint_level >= 1)
        if show_sent and s0:
            self.exam_badge_lbl.setVisible(bool(s0.get("from_exam")))
            self.sent_en_lbl.setText(highlight_target_html(s0.get("en", ""), w.get("display_word", "")))
            self.sent_en_lbl.setVisible(True)
        else:
            self.exam_badge_lbl.setVisible(False)
            self.sent_en_lbl.setVisible(False)

        if self._mode == "new":
            if self._hint_level >= 1 and s0 and s0.get("cn") and not self._hide_sentence:
                self.hint1_lbl.setText(s0["cn"])
                self.hint1_lbl.setVisible(True)
            else:
                self.hint1_lbl.setVisible(False)

            if self._hint_level >= 2 and w.get("english_def"):
                self.hint2_lbl.setText(w["english_def"].splitlines()[0])
                self.hint2_lbl.setVisible(True)
            else:
                self.hint2_lbl.setVisible(False)
        else:
            self.hint1_lbl.setVisible(False)
            if self._hint_level >= 2:
                mnem = w.get("root_mnemonic") or (w.get("english_def", "").splitlines()[0] if w.get("english_def") else "")
                self.hint2_lbl.setText(mnem or "再想一想，错第3次将直接展示单词全解")
                self.hint2_lbl.setVisible(True)
            else:
                self.hint2_lbl.setVisible(False)

    def _on_option_clicked(self, idx: int) -> None:
        if self._locked_choice or not self._choice_queue or idx in self._wrong_picks:
            return
        w = self._choice_queue[0]
        opts = w.get("options") or []
        if idx >= len(opts):
            return
        opt = opts[idx]

        if opt.get("is_correct"):
            self._locked_choice = True
            self.option_cards[idx].set_option(opt["word"], opt["meaning"], "correct")

            if self._wrong_picks:
                self._choice_retry[w["word"]] = w
            elif w["word"] not in self._words_had_choice_err:
                self.study_db.record_word_result(w["word"], "pass_clean", mode=self._mode)
            else:
                self.study_db.record_word_result(w["word"], "pass_with_errors", mode=self._mode)

            QTimer.singleShot(200, self._advance_choice_queue)
            return

        # Wrong option
        self._wrong_picks.add(idx)
        self.option_cards[idx].set_option(opt["word"], opt["meaning"], "wrong")
        self._words_had_choice_err.add(w["word"])
        self._choice_retry[w["word"]] = w

        err_cnt = len(self._wrong_picks)
        if err_cnt == 1:
            self._hint_level = 1
            self._refresh_choice_hints()
        elif err_cnt == 2:
            self._hint_level = 2
            self._refresh_choice_hints()
        else:
            # 3rd wrong pick -> jump straight to native WordDetailWidget!
            self.detail_page.set_word(w, self._accent, next_label="继续重选", show_chop=True)
            self.stack.setCurrentWidget(self.detail_page)

    def _on_return_from_detail(self) -> None:
        if not self._choice_queue:
            return
        w = self._choice_queue[0]
        self._wrong_picks.clear()
        self._hint_level = 2
        self._locked_choice = False
        opts = w.get("options") or []
        for i, card in enumerate(self.option_cards):
            if i < len(opts):
                card.set_option(opts[i]["word"], opts[i]["meaning"], "normal")
        self._refresh_choice_hints()
        self.stack.setCurrentWidget(self.choice_page)
        self.setFocus()
        self.audio.play(w.get("display_word", ""), self._accent)

    def _advance_choice_queue(self) -> None:
        if self._choice_queue:
            fin = self._choice_queue.pop(0)
            self._last_done = (fin.get("display_word", ""), fin.get("primary_meaning", ""))

        if self._choice_queue:
            self._show_current_choice_word()
            return

        # End of pass -> repeat error words from this group until 0 mistakes!
        if self._choice_retry:
            retry_list = list(self._choice_retry.values())
            self._choice_retry.clear()
            for item in retry_list:
                if item.get("options"):
                    random.shuffle(item["options"])
            self._choice_queue = retry_list
            self._show_banner(f"本组有 {len(retry_list)} 个词曾选错，继续巩固直到全对")
            self._show_current_choice_word()
            return

        # All 10 passed choice! If review mode -> launch Stage B Spelling!
        if self._mode == "review":
            to_spell = [w for w in self._group_words if w["word"] not in self._chopped_words]
            if to_spell:
                self._spell_queue = list(to_spell)
                self._spell_retry.clear()
                self._show_current_spell_word()
                return

        self._show_group_done()

    def _show_current_spell_word(self) -> None:
        if not self._spell_queue:
            self._show_group_done()
            return
        w = self._spell_queue[0]
        remain = len(self._spell_queue) + len(self._spell_retry)
        self.stack.setCurrentWidget(self.spell_page)
        self.spell_page.start_word(w, remain, self._last_done, self._accent)

    def _on_spell_pass(self, had_error: bool) -> None:
        if not self._spell_queue:
            return
        fin = self._spell_queue.pop(0)
        self._last_done = (fin.get("display_word", ""), fin.get("primary_meaning", ""))

        if had_error:
            self._spell_retry[fin["word"]] = fin
            self.study_db.record_word_result(fin["word"], "spell_fail", mode="review")
        else:
            self.study_db.record_word_result(fin["word"], "spell_pass", mode="review")

        if self._spell_queue:
            self._show_current_spell_word()
            return

        if self._spell_retry:
            retry_list = list(self._spell_retry.values())
            self._spell_retry.clear()
            self._spell_queue = retry_list
            self._show_current_spell_word()
            return

        self._show_group_done()

    def _show_group_done(self) -> None:
        self.done_title_lbl.setText(f"本组 {len(self._group_words)} 词已完成")
        mode_desc = "学习" if self._mode == "new" else "复习"
        self.done_sub_lbl.setText(f"{self._book_name} · {mode_desc}")
        self.next_group_btn.setVisible(True)
        self.stack.setCurrentWidget(self.done_page)

    def _on_chop_current(self) -> None:
        if self.stack.currentWidget() == self.spell_page:
            if not self._spell_queue:
                return
            w = self._spell_queue.pop(0)
            self._chopped_words.add(w["word"])
            self._spell_retry.pop(w["word"], None)
            self.study_db.record_word_result(w["word"], "chop", mode=self._mode)
            self._last_done = (w.get("display_word", ""), "已斩")
            if self._spell_queue or self._spell_retry:
                if not self._spell_queue:
                    self._spell_queue = list(self._spell_retry.values())
                    self._spell_retry.clear()
                self._show_current_spell_word()
            else:
                self._show_group_done()
            return

        if not self._choice_queue:
            return
        w = self._choice_queue[0]
        self._chopped_words.add(w["word"])
        self._choice_retry.pop(w["word"], None)
        self.study_db.record_word_result(w["word"], "chop", mode=self._mode)
        self._advance_choice_queue()

    def _on_word_updated(self, updated: dict[str, Any]) -> None:
        for item in self._group_words:
            if item["word"] == updated.get("word"):
                item.update(updated)

    def _manual_hint(self) -> None:
        if self._hint_level < 2:
            self._hint_level += 1
            self._refresh_choice_hints()
        elif self._choice_queue:
            self.detail_page.set_word(self._choice_queue[0], self._accent, next_label="继续重选", show_chop=True)
            self.stack.setCurrentWidget(self.detail_page)

    def _toggle_hide_sentence(self) -> None:
        self._hide_sentence = not self._hide_sentence
        self.hide_sent_btn.setText("显示例句" if self._hide_sentence else "隐藏例句")
        self._refresh_choice_hints()

    def _replay_choice_audio(self) -> None:
        if self._choice_queue:
            self.audio.play(self._choice_queue[0].get("display_word", ""), self._accent)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        cur = self.stack.currentWidget()
        key = event.key()
        if cur == self.detail_page:
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
                self._on_return_from_detail()
                return
        elif cur == self.choice_page:
            if key in (Qt.Key.Key_1, Qt.Key.Key_2, Qt.Key.Key_3, Qt.Key.Key_4):
                self._on_option_clicked(key - Qt.Key.Key_1)
                return
            if key == Qt.Key.Key_Space:
                self._replay_choice_audio()
                return
            if key == Qt.Key.Key_H:
                self._manual_hint()
                return
            if key == Qt.Key.Key_Delete:
                self._on_chop_current()
                return
        super().keyPressEvent(event)
