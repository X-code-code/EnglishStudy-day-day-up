from __future__ import annotations

import html
import re
from typing import Any

from PySide6.QtCore import QObject, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..audio_service import NativeAudioPlayer
from ..book_builder import enrich_word_profile_with_ai
from ..config import PROJECT_ROOT, load_config
from ..study_db import StudyDB


def highlight_target_html(sentence: str, target_word: str) -> str:
    if not sentence:
        return ""
    safe = html.escape(sentence)
    stem = target_word.strip().lower()
    if len(stem) >= 4:
        stem = stem[: len(stem) - 2]
    escaped = re.escape(stem)
    try:
        pattern = re.compile(rf"({escaped}[a-zA-Z]*)", re.IGNORECASE)
        return pattern.sub(r'<b><span style="color:#2563EB;">\1</span></b>', safe)
    except re.error:
        return safe


class _EnrichWorker(QObject):
    finished = Signal(dict)
    failed = Signal(str)

    def __init__(self, db_path, ecdict_path, word: str) -> None:
        super().__init__()
        self.db_path = db_path
        self.ecdict_path = ecdict_path
        self.word = word

    @Slot()
    def run(self) -> None:
        db = StudyDB(self.db_path)
        try:
            updated = enrich_word_profile_with_ai(db, self.ecdict_path, self.word)
            self.finished.emit(updated)
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            db.close()


class WordDetailWidget(QWidget):
    """Native Qt6 full word detail card matching Baicizhan's pure-text layout."""

    next_clicked = Signal()
    chop_clicked = Signal()
    word_updated = Signal(dict)

    TABS = [
        ("phrases", "词组搭配"),
        ("derivatives", "派生词"),
        ("inflections", "单词变形"),
        ("english", "英文释义"),
        ("synonyms", "近义词"),
        ("confusables", "形近词"),
    ]

    def __init__(
        self,
        study_db: StudyDB,
        audio: NativeAudioPlayer,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.study_db = study_db
        self.audio = audio
        self._word: dict[str, Any] = {}
        self._accent = "us"
        self._active_tab = "phrases"
        self._enrich_thread = None
        self._enrich_worker = None
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("background: #F5F7FA;")

        container = QWidget()
        container.setObjectName("MainBg")
        outer_lay = QVBoxLayout(container)
        outer_lay.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        outer_lay.setContentsMargins(20, 18, 20, 24)

        inner = QWidget()
        inner.setMaximumWidth(700)
        inner.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.body_lay = QVBoxLayout(inner)
        self.body_lay.setContentsMargins(0, 0, 0, 0)
        self.body_lay.setSpacing(12)

        # Header: Word + Star
        hdr = QHBoxLayout()
        hdr_left = QVBoxLayout()
        hdr_left.setSpacing(6)
        self.word_lbl = QLabel("")
        self.word_lbl.setStyleSheet("font-size: 32px; font-weight: 700; color: #161B26;")
        hdr_left.addWidget(self.word_lbl)

        ph_row = QHBoxLayout()
        ph_row.setSpacing(10)
        self.us_btn = QPushButton("")
        self.us_btn.setObjectName("PhoneticPill")
        self.us_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.us_btn.clicked.connect(lambda: self.audio.play(self._word.get("display_word", ""), "us"))
        self.uk_btn = QPushButton("")
        self.uk_btn.setObjectName("PhoneticPill")
        self.uk_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.uk_btn.clicked.connect(lambda: self.audio.play(self._word.get("display_word", ""), "uk"))
        ph_row.addWidget(self.us_btn)
        ph_row.addWidget(self.uk_btn)
        ph_row.addStretch()
        hdr_left.addLayout(ph_row)
        hdr.addLayout(hdr_left, 1)

        self.star_btn = QPushButton("☆")
        self.star_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.star_btn.setStyleSheet("background: transparent; border: none; font-size: 26px; color: #94A3B8;")
        self.star_btn.clicked.connect(self._toggle_star)
        hdr.addWidget(self.star_btn, 0, Qt.AlignmentFlag.AlignTop)
        self.body_lay.addLayout(hdr)

        # Core meanings
        self.trans_lbl = QLabel("")
        self.trans_lbl.setWordWrap(True)
        self.trans_lbl.setStyleSheet("font-size: 15px; color: #1F2937; line-height: 150%;")
        self.body_lay.addWidget(self.trans_lbl)

        # Card 1: 词根助记
        card_root = QFrame()
        card_root.setObjectName("Card")
        cr_lay = QVBoxLayout(card_root)
        cr_lay.setContentsMargins(16, 14, 16, 14)
        cr_lay.setSpacing(8)
        cr_top = QHBoxLayout()
        badge1 = QLabel("词根助记")
        badge1.setStyleSheet(
            "background:#EEF1F6; color:#475569; font-size:12px; font-weight:700; padding:3px 9px; border-radius:6px;"
        )
        cr_top.addWidget(badge1)
        cr_top.addStretch()
        self.enrich_btn = QPushButton("AI 补充解析")
        self.enrich_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.enrich_btn.setStyleSheet(
            "background:#EFF6FF; color:#2563EB; border:1px solid #BFDBFE; border-radius:6px; padding:3px 10px; font-size:12px;"
        )
        self.enrich_btn.clicked.connect(self._on_enrich_clicked)
        cr_top.addWidget(self.enrich_btn)
        cr_lay.addLayout(cr_top)

        self.mnemonic_lbl = QLabel("")
        self.mnemonic_lbl.setWordWrap(True)
        self.mnemonic_lbl.setStyleSheet("font-size: 14px; color: #1E293B;")
        cr_lay.addWidget(self.mnemonic_lbl)
        self.body_lay.addWidget(card_root)

        # Card 2: 例句（纯文字 + 朗读）
        card_sent = QFrame()
        card_sent.setObjectName("Card")
        cs_lay = QVBoxLayout(card_sent)
        cs_lay.setContentsMargins(16, 14, 16, 14)
        cs_lay.setSpacing(8)
        cs_top = QHBoxLayout()
        self.sent_badge = QLabel("例句")
        self.sent_badge.setStyleSheet(
            "background:#EEF1F6; color:#475569; font-size:12px; font-weight:700; padding:3px 9px; border-radius:6px;"
        )
        cs_top.addWidget(self.sent_badge)
        cs_top.addStretch()
        self.sent_audio_btn = QPushButton("🔊 朗读例句")
        self.sent_audio_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sent_audio_btn.setStyleSheet(
            "background:#EFF6FF; color:#2563EB; border:none; border-radius:6px; padding:4px 10px; font-size:12px; font-weight:600;"
        )
        self.sent_audio_btn.clicked.connect(self._play_first_sentence)
        cs_top.addWidget(self.sent_audio_btn)
        cs_lay.addLayout(cs_top)

        self.sent_en_lbl = QLabel("")
        self.sent_en_lbl.setWordWrap(True)
        self.sent_en_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.sent_en_lbl.setStyleSheet("font-size: 16px; color: #161B26;")
        cs_lay.addWidget(self.sent_en_lbl)

        self.sent_cn_lbl = QLabel("")
        self.sent_cn_lbl.setWordWrap(True)
        self.sent_cn_lbl.setStyleSheet("font-size: 14px; color: #64748B;")
        cs_lay.addWidget(self.sent_cn_lbl)
        self.body_lay.addWidget(card_sent)

        # Card 3: 6-Tab Knowledge Panel
        card_tabs = QFrame()
        card_tabs.setObjectName("Card")
        ct_lay = QVBoxLayout(card_tabs)
        ct_lay.setContentsMargins(16, 14, 16, 16)
        ct_lay.setSpacing(12)

        pill_row = QHBoxLayout()
        pill_row.setSpacing(8)
        self._tab_btns: dict[str, QPushButton] = {}
        for tid, tlabel in self.TABS:
            b = QPushButton(tlabel)
            b.setObjectName("TabPill")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda checked=False, key=tid: self._switch_tab(key))
            pill_row.addWidget(b)
            self._tab_btns[tid] = b
        pill_row.addStretch()
        ct_lay.addLayout(pill_row)

        self.tab_content_lbl = QLabel("")
        self.tab_content_lbl.setWordWrap(True)
        self.tab_content_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.tab_content_lbl.setStyleSheet("font-size: 14px; color: #1E293B; line-height: 160%;")
        ct_lay.addWidget(self.tab_content_lbl)
        self.body_lay.addWidget(card_tabs)

        outer_lay.addWidget(inner)
        scroll.setWidget(container)
        root.addWidget(scroll, 1)

        # Sticky bottom footer
        footer_wrap = QFrame()
        footer_wrap.setStyleSheet("background:#FFFFFF; border-top:1px solid #E2E8F0;")
        fw_lay = QHBoxLayout(footer_wrap)
        fw_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        fw_lay.setContentsMargins(20, 10, 20, 12)

        footer_inner = QWidget()
        footer_inner.setMaximumWidth(700)
        footer_inner.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        fi_lay = QHBoxLayout(footer_inner)
        fi_lay.setContentsMargins(0, 0, 0, 0)
        fi_lay.setSpacing(14)

        self.chop_btn = QPushButton("斩")
        self.chop_btn.setObjectName("GhostBtn")
        self.chop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chop_btn.clicked.connect(self.chop_clicked.emit)
        fi_lay.addWidget(self.chop_btn)

        self.next_btn = QPushButton("下一题")
        self.next_btn.setObjectName("SoftBlueBtn")
        self.next_btn.setMinimumHeight(42)
        self.next_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.next_btn.clicked.connect(self.next_clicked.emit)
        fi_lay.addWidget(self.next_btn, 1)

        fw_lay.addWidget(footer_inner)
        root.addWidget(footer_wrap)

    def set_word(
        self,
        word_data: dict[str, Any],
        accent: str = "us",
        next_label: str = "下一题",
        show_chop: bool = True,
    ) -> None:
        self._word = word_data
        self._accent = accent
        self.next_btn.setText(next_label)
        self.chop_btn.setVisible(show_chop)

        disp = word_data.get("display_word", word_data.get("word", ""))
        self.word_lbl.setText(disp)

        pus = str(word_data.get("phonetic_us", "") or "").strip("/")
        puk = str(word_data.get("phonetic_uk", "") or "").strip("/")
        self.us_btn.setVisible(bool(pus))
        self.us_btn.setText(f"美 🔊  /{pus}/")
        self.uk_btn.setVisible(bool(puk))
        self.uk_btn.setText(f"英 🔊  /{puk}/")

        starred = bool(word_data.get("starred"))
        self.star_btn.setText("★" if starred else "☆")
        self.star_btn.setStyleSheet(
            f"background: transparent; border: none; font-size: 26px; color: {'#F59E0B' if starred else '#CBD5E1'};"
        )

        trans_lines = []
        for t in word_data.get("trans") or []:
            pos = str(t.get("pos", "")).strip()
            cn = str(t.get("cn", "")).strip()
            if cn:
                trans_lines.append(f"{pos} {cn}".strip())
        self.trans_lbl.setText("\n".join(trans_lines) or "暂无释义")

        mnem = str(word_data.get("root_mnemonic", "") or "").strip()
        if mnem:
            self.mnemonic_lbl.setText(mnem)
            self.mnemonic_lbl.setStyleSheet("font-size: 14px; color: #1E293B;")
        else:
            self.mnemonic_lbl.setText("暂无词根助记，点击右上角「AI 补充解析」可自动生成并永久离线保存。")
            self.mnemonic_lbl.setStyleSheet("font-size: 13px; color: #94A3B8;")
        self.enrich_btn.setVisible(not mnem or mnem.startswith("构词拆解："))
        self.enrich_btn.setEnabled(True)
        self.enrich_btn.setText("AI 补充解析")

        sents = word_data.get("sentences") or []
        if sents:
            s0 = sents[0]
            self.sent_badge.setText("试卷原句" if s0.get("from_exam") else "例句")
            self.sent_en_lbl.setText(highlight_target_html(s0.get("en", ""), disp))
            self.sent_cn_lbl.setText(s0.get("cn", ""))
            self.sent_cn_lbl.setVisible(bool(s0.get("cn")))
            self.sent_audio_btn.setVisible(True)
        else:
            self.sent_badge.setText("例句")
            self.sent_en_lbl.setText('<span style="color:#94A3B8;">暂无例句，可点击上方「AI 补充解析」生成。</span>')
            self.sent_cn_lbl.setVisible(False)
            self.sent_audio_btn.setVisible(False)

        self._switch_tab(self._active_tab)

    def _switch_tab(self, tab_id: str) -> None:
        self._active_tab = tab_id
        for tid, btn in self._tab_btns.items():
            btn.setProperty("active", "true" if tid == tab_id else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

        w = self._word
        blocks: list[str] = []
        if tab_id == "phrases":
            for p in w.get("phrases") or []:
                blocks.append(f"<b>{html.escape(p.get('en',''))}</b><br><span style='color:#64748B;'>{html.escape(p.get('cn',''))}</span>")
        elif tab_id == "derivatives":
            for grp in w.get("derivatives") or []:
                pos = html.escape(grp.get("pos", ""))
                items = [f"<b>{html.escape(dw.get('word',''))}</b> <span style='color:#64748B;'>{html.escape(dw.get('cn',''))}</span>" for dw in grp.get("words") or []]
                if items:
                    prefix = f"<span style='color:#4F46E5;font-weight:700;'>[{pos}]</span> " if pos else ""
                    blocks.append(prefix + "<br>".join(items))
        elif tab_id == "inflections":
            for inf in w.get("inflections") or []:
                blocks.append(f"<span style='color:#64748B;'>{html.escape(inf.get('label',''))}：</span><b>{html.escape(inf.get('value',''))}</b>")
        elif tab_id == "english":
            ed = str(w.get("english_def", "") or "").strip()
            if ed:
                blocks.append(html.escape(ed).replace("\n", "<br>"))
        elif tab_id == "synonyms":
            for sy in w.get("synonyms") or []:
                pos = html.escape(sy.get("pos", ""))
                cn = html.escape(sy.get("cn", ""))
                ws = " / ".join(html.escape(x) for x in (sy.get("words") or []))
                blocks.append(f"<span style='color:#64748B;'>{pos} {cn}</span><br><b style='color:#2563EB;'>{ws}</b>")
        elif tab_id == "confusables":
            for cf in w.get("confusables") or []:
                blocks.append(f"<b>{html.escape(cf.get('word',''))}</b><br><span style='color:#64748B;'>{html.escape(cf.get('cn',''))}</span>")

        if blocks:
            self.tab_content_lbl.setText("<br><br>".join(blocks))
        else:
            self.tab_content_lbl.setText("<span style='color:#94A3B8;'>暂无该项数据</span>")

    def _play_first_sentence(self) -> None:
        sents = self._word.get("sentences") or []
        if sents and sents[0].get("en"):
            self.audio.play(sents[0]["en"], self._accent)

    def _toggle_star(self) -> None:
        word = self._word.get("word")
        if not word:
            return
        starred = self.study_db.toggle_star(word)
        self._word["starred"] = starred
        self.star_btn.setText("★" if starred else "☆")
        self.star_btn.setStyleSheet(
            f"background: transparent; border: none; font-size: 26px; color: {'#F59E0B' if starred else '#CBD5E1'};"
        )
        self.word_updated.emit(dict(self._word))

    def _on_enrich_clicked(self) -> None:
        from PySide6.QtCore import QThread

        word = self._word.get("word")
        if not word:
            return
        self.enrich_btn.setEnabled(False)
        self.enrich_btn.setText("AI 生成中...")

        cfg = load_config()
        thread = QThread(self)
        worker = _EnrichWorker(self.study_db.db_path, cfg.dict_db_path, word)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)

        def on_done(updated: dict[str, Any]) -> None:
            if self._word.get("word") == updated.get("word"):
                self.set_word(updated, self._accent, self.next_btn.text(), self.chop_btn.isVisible())
            self.word_updated.emit(updated)
            thread.quit()

        def on_err(msg: str) -> None:
            self.enrich_btn.setEnabled(True)
            self.enrich_btn.setText("AI 补充解析")
            self.mnemonic_lbl.setText(f"补全失败：{msg}")
            self.mnemonic_lbl.setStyleSheet("font-size: 13px; color: #DC2626;")
            thread.quit()

        worker.finished.connect(on_done)
        worker.failed.connect(on_err)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        self._enrich_thread = thread
        self._enrich_worker = worker
        thread.start()
