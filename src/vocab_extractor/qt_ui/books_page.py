from __future__ import annotations

from typing import Any

from PySide6.QtCore import QAbstractListModel, QModelIndex, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..audio_service import NativeAudioPlayer
from ..book_builder import ensure_word_in_study_db
from ..cleaner import clean_word_text
from ..config import load_config
from ..study_db import StudyDB, format_primary_meaning
from .word_detail_widget import WordDetailWidget


class WordListModel(QAbstractListModel):
    """High-performance virtual model so 4000+ words scroll smoothly at 60fps."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._items: list[dict[str, Any]] = []

    def set_items(self, items: list[dict[str, Any]]) -> None:
        self.beginResetModel()
        self._items = items
        self.endResetModel()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._items)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None
        if role == Qt.ItemDataRole.UserRole:
            return self._items[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return self._items[index.row()].get("display_word", "")
        return None


class WordRowDelegate(QStyledItemDelegate):
    """Custom fast painter for crisp word rows without creating thousands of QWidgets."""

    def sizeHint(self, option, index) -> QSize:
        return QSize(option.rect.width(), 64)

    def paint(self, painter: QPainter, option, index: QModelIndex) -> None:
        item = index.data(Qt.ItemDataRole.UserRole)
        if not item:
            return
        painter.save()
        rect: QRect = option.rect

        # Hover / selection background
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(rect, QColor("#EFF6FF"))
        elif option.state & QStyle.StateFlag.State_MouseOver:
            painter.fillRect(rect, QColor("#F8FAFC"))
        else:
            painter.fillRect(rect, QColor("#FFFFFF"))

        # Bottom hairline
        painter.setPen(QPen(QColor("#F1F5F9"), 1))
        painter.drawLine(rect.left() + 14, rect.bottom(), rect.right() - 14, rect.bottom())

        # Word title
        f_word = QFont("Microsoft YaHei UI", 11, QFont.Weight.Bold)
        painter.setFont(f_word)
        painter.setPen(QColor("#0F172A"))
        word_text = item.get("display_word", "")
        title_w = painter.fontMetrics().horizontalAdvance(word_text)
        painter.drawText(rect.left() + 16, rect.top() + 8, max(220, title_w + 8), 24, Qt.AlignmentFlag.AlignVCenter, word_text)

        # Phonetic + badge
        f_sub = QFont("Microsoft YaHei UI", 9)
        painter.setFont(f_sub)
        fm = painter.fontMetrics()

        x_cur = rect.left() + 26 + title_w
        ph = str(item.get("phonetic_us") or "").strip("/")
        if ph:
            painter.setPen(QColor("#64748B"))
            ph_str = f"/{ph}/"
            painter.drawText(x_cur, rect.top() + 9, 160, 22, Qt.AlignmentFlag.AlignVCenter, ph_str)
            x_cur += fm.horizontalAdvance(ph_str) + 10

        badge = ""
        badge_bg = QColor("#F1F5F9")
        badge_fg = QColor("#64748B")
        if item.get("in_wrong_book"):
            badge, badge_bg, badge_fg = "错词", QColor("#FEE2E2"), QColor("#DC2626")
        elif item.get("status") == "chopped":
            badge, badge_bg, badge_fg = "已斩", QColor("#F1F5F9"), QColor("#64748B")
        elif item.get("status") == "mastered":
            badge, badge_bg, badge_fg = "已掌握", QColor("#DCFCE7"), QColor("#16A34A")
        elif item.get("status") == "learning":
            badge, badge_bg, badge_fg = "学习中", QColor("#EAEFF9"), QColor("#1D4ED8")

        if badge:
            bw = fm.horizontalAdvance(badge) + 12
            brect = QRect(x_cur, rect.top() + 11, bw, 18)
            painter.setBrush(badge_bg)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(brect, 4, 4)
            painter.setPen(badge_fg)
            painter.drawText(brect, Qt.AlignmentFlag.AlignCenter, badge)

        # Meaning line
        painter.setPen(QColor("#57534E"))
        meaning = item.get("primary_meaning", "")
        elided = fm.elidedText(meaning, Qt.TextElideMode.ElideRight, max(120, rect.width() - 80))
        painter.drawText(rect.left() + 16, rect.top() + 34, rect.width() - 70, 22, Qt.AlignmentFlag.AlignVCenter, elided)

        # Right speaker hint
        painter.setPen(QColor("#1D4ED8"))
        painter.drawText(rect.right() - 42, rect.top(), 30, rect.height(), Qt.AlignmentFlag.AlignCenter, "发音")
        painter.restore()


class ImportWordsDialog(QDialog):
    def __init__(self, target_book_name: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("导入单词 / 新建词书")
        self.resize(460, 400)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        tip = QLabel(f"每行输入一个单词（也可用逗号/空格分隔）。\n留空新词书名则直接导入「{target_book_name}」。")
        tip.setStyleSheet("color:#64748B; font-size:12px;")
        lay.addWidget(tip)

        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("新建词书名称（可选，留空则导入当前选中词书）")
        lay.addWidget(self.name_input)

        self.words_edit = QTextEdit()
        self.words_edit.setPlaceholderText("例如：\nhumiliate\nsibling\nambiguous")
        lay.addWidget(self.words_edit, 1)

        btns = QHBoxLayout()
        btns.addStretch()
        c_btn = QPushButton("取消")
        c_btn.setObjectName("OutlineBtn")
        c_btn.clicked.connect(self.reject)
        ok_btn = QPushButton("确认导入")
        ok_btn.setObjectName("PrimaryBtn")
        ok_btn.clicked.connect(self.accept)
        btns.addWidget(c_btn)
        btns.addWidget(ok_btn)
        lay.addLayout(btns)


class BooksPageWidget(QWidget):
    """Browse built-in & exam books, search 3800+ words at 60fps, inspect details, and import words."""

    book_switched = Signal(str)
    data_changed = Signal()

    def __init__(self, study_db: StudyDB, audio: NativeAudioPlayer, parent=None) -> None:
        super().__init__(parent)
        self.study_db = study_db
        self.audio = audio
        self._active_book_id = "zhuan_sheng_ben"
        self._selected_book_id = "zhuan_sheng_ben"
        self._filter = "all"
        self._accent = "us"
        self._books: list[dict[str, Any]] = []
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.timeout.connect(self._reload_words)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        root.addWidget(self.stack)

        # Page 0: Book + Virtual Word List
        list_page = QWidget()
        list_page.setObjectName("MainBg")
        lay = QVBoxLayout(list_page)
        lay.setContentsMargins(18, 14, 18, 16)
        lay.setSpacing(10)

        # Top book selector header
        strip_hdr = QHBoxLayout()
        strip_hdr.setSpacing(8)
        title = QLabel("词书")
        title.setStyleSheet("font-size:18px; font-weight:700; color:#1C1917;")
        strip_hdr.addWidget(title)

        self.count_lbl = QLabel("共 0 词")
        self.count_lbl.setStyleSheet("color:#78716C; font-size:12px; padding-top:3px;")
        strip_hdr.addWidget(self.count_lbl)
        strip_hdr.addStretch()

        imp_btn = QPushButton("+ 导入 / 新建")
        imp_btn.setObjectName("CompactOutlineBtn")
        imp_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        imp_btn.clicked.connect(self._open_import_dialog)
        strip_hdr.addWidget(imp_btn)
        lay.addLayout(strip_hdr)

        # Horizontally scrollable book cards (prevents cramped truncation on compact windows)
        books_scroll = QScrollArea()
        books_scroll.setObjectName("TransparentScroll")
        books_scroll.setWidgetResizable(True)
        books_scroll.setFrameShape(QFrame.Shape.NoFrame)
        books_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        books_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        books_scroll.setFixedHeight(74)

        books_host = QWidget()
        books_host.setObjectName("MainBg")
        self.books_strip = QHBoxLayout(books_host)
        self.books_strip.setContentsMargins(0, 2, 0, 6)
        self.books_strip.setSpacing(8)
        books_scroll.setWidget(books_host)
        lay.addWidget(books_scroll)

        # Toolbar: search + set active
        tb = QHBoxLayout()
        tb.setSpacing(8)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("搜索英文单词或中文释义...")
        self.search_input.textChanged.connect(lambda: self._search_timer.start(150))
        tb.addWidget(self.search_input, 1)

        self.set_active_btn = QPushButton("设为主修")
        self.set_active_btn.setObjectName("CompactPrimaryBtn")
        self.set_active_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.set_active_btn.clicked.connect(self._on_set_active)
        tb.addWidget(self.set_active_btn)
        lay.addLayout(tb)

        # Compact filter pills row
        ft_row = QHBoxLayout()
        ft_row.setSpacing(6)
        self._filter_btns: dict[str, QPushButton] = {}
        for fid, flabel in [
            ("all", "全部"),
            ("new", "未学"),
            ("learned", "已学"),
            ("wrong", "错词"),
            ("starred", "收藏"),
            ("chopped", "已斩"),
        ]:
            b = QPushButton(flabel)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda checked=False, key=fid: self._set_filter(key))
            ft_row.addWidget(b)
            self._filter_btns[fid] = b
        ft_row.addStretch()
        lay.addLayout(ft_row)

        # Virtualized ListView inside rounded card
        list_card = QFrame()
        list_card.setObjectName("Card")
        lc_lay = QVBoxLayout(list_card)
        lc_lay.setContentsMargins(2, 4, 2, 4)

        self.list_model = WordListModel(self)
        self.list_view = QListView()
        self.list_view.setModel(self.list_model)
        self.list_view.setItemDelegate(WordRowDelegate(self.list_view))
        self.list_view.setMouseTracking(True)
        self.list_view.setUniformItemSizes(True)
        self.list_view.setFrameShape(QFrame.Shape.NoFrame)
        self.list_view.setStyleSheet("background: transparent;")
        self.list_view.clicked.connect(self._on_row_clicked)
        lc_lay.addWidget(self.list_view)
        lay.addWidget(list_card, 1)

        self.stack.addWidget(list_page)

        # Page 1: Detail Inspector
        detail_wrap = QWidget()
        dw_lay = QVBoxLayout(detail_wrap)
        dw_lay.setContentsMargins(0, 0, 0, 0)
        dw_lay.setSpacing(0)
        top_bar = QFrame()
        top_bar.setStyleSheet("background:#FFFFFF; border-bottom:1px solid #E8E4DA;")
        tb_lay = QHBoxLayout(top_bar)
        tb_lay.setContentsMargins(16, 8, 16, 8)
        back_b = QPushButton("‹ 返回词表")
        back_b.setObjectName("GhostBtn")
        back_b.setStyleSheet("color:#1D4ED8; font-weight:700;")
        back_b.setCursor(Qt.CursorShape.PointingHandCursor)
        back_b.clicked.connect(lambda: self.stack.setCurrentIndex(0))
        tb_lay.addWidget(back_b)
        tb_lay.addStretch()
        dw_lay.addWidget(top_bar)

        self.detail_widget = WordDetailWidget(self.study_db, self.audio)
        self.detail_widget.next_clicked.connect(lambda: self.stack.setCurrentIndex(0))
        self.detail_widget.word_updated.connect(lambda _: self._reload_words())
        dw_lay.addWidget(self.detail_widget, 1)
        self.stack.addWidget(detail_wrap)

        self._update_filter_pills()

    def refresh(self, active_book_id: str, accent: str) -> None:
        self._active_book_id = active_book_id
        self._accent = accent
        self._books = self.study_db.list_books()
        if not any(b["id"] == self._selected_book_id for b in self._books):
            self._selected_book_id = active_book_id
        self._render_book_pills()
        self._reload_words()

    def _render_book_pills(self) -> None:
        while self.books_strip.count():
            item = self.books_strip.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        for b in self._books:
            bid = b["id"]
            is_sel = bid == self._selected_book_id
            is_act = bid == self._active_book_id
            line1 = b["name"]
            line2 = f"{b['learned_count']}/{b['total']} 词" + (" · 主修" if is_act else "")
            btn = QPushButton(f"{line1}\n{line2}")
            # Guarantee horizontal card fits full title + counter with zero clipping
            fm = btn.fontMetrics()
            needed_w = max(fm.horizontalAdvance(line1), fm.horizontalAdvance(line2)) + 36
            btn.setMinimumWidth(max(122, needed_w))
            btn.setFixedHeight(56)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(
                f"""
                QPushButton {{
                    background: {'#EAEFF9' if is_sel else '#FFFFFF'};
                    border: 1.5px solid {'#1D4ED8' if is_sel else '#E8E4DA'};
                    border-radius: 12px;
                    padding: 6px 14px;
                    text-align: left;
                    font-size: 12px;
                    font-weight: {'700' if is_sel else '600'};
                    color: #1C1917;
                }}
                QPushButton:hover {{ border-color: #93C5FD; }}
                """
            )
            btn.clicked.connect(lambda checked=False, k=bid: self._select_book(k))
            self.books_strip.addWidget(btn)
        self.books_strip.addStretch()
        self.set_active_btn.setVisible(self._selected_book_id != self._active_book_id)

    def _select_book(self, book_id: str) -> None:
        self._selected_book_id = book_id
        self._render_book_pills()
        self._reload_words()

    def _on_set_active(self) -> None:
        self._active_book_id = self._selected_book_id
        self.study_db.set_setting("active_book_id", self._active_book_id)
        self._render_book_pills()
        self.book_switched.emit(self._active_book_id)

    def _set_filter(self, fid: str) -> None:
        self._filter = fid
        self._update_filter_pills()
        self._reload_words()

    def _update_filter_pills(self) -> None:
        active_qss = (
            "QPushButton { background-color:#1C1917; color:#FFFFFF; border:none; border-radius:12px; "
            "padding:5px 11px; font-size:12px; font-weight:700; }"
        )
        idle_qss = (
            "QPushButton { background-color:#ECE9E0; color:#57534E; border:none; border-radius:12px; "
            "padding:5px 11px; font-size:12px; font-weight:600; }"
            "QPushButton:hover { background-color:#E2DDD1; color:#1C1917; }"
        )
        for fid, b in self._filter_btns.items():
            b.setStyleSheet(active_qss if fid == self._filter else idle_qss)

    def _reload_words(self) -> None:
        # Load up to 4000 rows directly into virtual model — QListView only paints visible ~10 rows!
        res = self.study_db.get_book_words(
            self._selected_book_id,
            search=self.search_input.text().strip(),
            status_filter=self._filter,
            page=1,
            page_size=4500,
        )
        self.list_model.set_items(res["items"])
        self.count_lbl.setText(f"共 {res['total']} 词")

    def _on_row_clicked(self, index: QModelIndex) -> None:
        item = index.data(Qt.ItemDataRole.UserRole)
        if not item:
            return
        # Check if user clicked speaker icon area on the far right
        cursor_x = self.list_view.viewport().mapFromGlobal(self.cursor().pos()).x()
        if cursor_x >= self.list_view.viewport().width() - 48:
            self.audio.play(item.get("display_word", ""), self._accent)
            return
        detail = self.study_db.get_word_detail(item["word"]) or item
        self.detail_widget.set_word(detail, self._accent, next_label="关闭详情", show_chop=False)
        self.stack.setCurrentIndex(1)
        self.audio.play(detail.get("display_word", ""), self._accent)

    def _open_import_dialog(self) -> None:
        cur_name = next((b["name"] for b in self._books if b["id"] == self._selected_book_id), "当前词书")
        dlg = ImportWordsDialog(cur_name, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        raw_text = dlg.words_edit.toPlainText().strip()
        if not raw_text:
            return
        import re

        tokens = [t.strip() for t in re.split(r"[\r\n,;\s]+", raw_text) if t.strip()]
        target_id = self._selected_book_id
        new_name = dlg.name_input.text().strip()
        if new_name:
            import time
            target_id = f"custom_{int(time.time())}"
            self.study_db.create_book(target_id, new_name, "手动导入词书", category="custom")

        cfg = load_config()
        added = 0
        for tok in tokens:
            w = clean_word_text(tok).lower()
            if len(w) < 2:
                continue
            ensure_word_in_study_db(self.study_db, cfg.dict_db_path, w, online_fallback=cfg.online_fallback)
            self.study_db.add_word_to_book(target_id, w, reopen_if_chopped=True)
            added += 1

        self._selected_book_id = target_id
        self.data_changed.emit()
        self.refresh(self._active_book_id, self._accent)
        QMessageBox.information(self, "导入完成", f"已成功导入 {added} 个单词并自动关联词典解析！")
