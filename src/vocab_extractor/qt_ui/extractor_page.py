from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QBoxLayout,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..book_builder import ensure_word_in_study_db
from ..cleaner import CleanedCandidate, clean_and_deduplicate
from ..cli import resolve_output_path
from ..config import PLACEHOLDER_API_KEY, load_config, save_env_settings
from ..dictionary import DictionaryService
from ..exporter import VocabRecord, format_wordbook_txt, save_wordbook_txt
from ..extractor import ExtractedMark, VisionWordExtractor, list_available_models
from ..image_utils import SUPPORTED_IMAGE_EXTS, collect_images
from ..study_db import StudyDB


BAILIAN_MODELS = ["qwen-vl-plus", "qwen-vl-max", "qwen2.5-vl-72b-instruct", "qwen2.5-vl-7b-instruct"]
OLLAMA_MODELS = ["qwen2.5vl:7b", "qwen2.5vl:3b", "llama3.2-vision:11b"]


class _DetectModelWorker(QObject):
    finished = Signal(int, str, str, list, list)
    failed = Signal(int, str, str)

    def __init__(self, seq: int, provider: str, key: str, base_url: str) -> None:
        super().__init__()
        self.seq = seq
        self.provider = provider
        self.key = key
        self.base_url = base_url

    @Slot()
    def run(self) -> None:
        try:
            vis, all_m = list_available_models(self.provider, self.key, self.base_url)
            self.finished.emit(self.seq, self.provider, self.key, vis, all_m)
        except Exception as exc:
            self.failed.emit(self.seq, self.provider, str(exc))


class _ExtractWorker(QObject):
    progress = Signal(str, int)
    finished = Signal(list, list, list)  # records_info, rejected, images
    failed = Signal(str)

    def __init__(self, images: list[Path], provider: str, model: str, key: str, dedup: bool, offline: bool) -> None:
        super().__init__()
        self.images = images
        self.provider = provider
        self.model = model
        self.key = key
        self.dedup = dedup
        self.offline = offline

    @Slot()
    def run(self) -> None:
        try:
            if self.provider == "bailian" and self.key:
                os.environ["DASHSCOPE_API_KEY"] = self.key
            cfg = load_config(
                provider_override=self.provider,
                model_override=self.model or None,
                online_fallback_override=not self.offline,
            )
            extractor = VisionWordExtractor(cfg)
            all_marks: list[ExtractedMark] = []
            succeeded = 0
            for idx, img in enumerate(self.images, start=1):
                self.progress.emit(f"[{idx}/{len(self.images)}] 正在识别彩笔标记: {img.name} ...", int(10 + 55 * (idx / len(self.images))))
                try:
                    marks = extractor.extract_from_image(img)
                    succeeded += 1
                    all_marks.extend(marks)
                except Exception as exc:
                    self.progress.emit(f"  -> {img.name} 失败: {exc}", int(10 + 55 * (idx / len(self.images))))

            if succeeded == 0:
                raise RuntimeError("所有图片识别均失败，请检查 API Key、网络或本地 Ollama 状态。")

            cands, rejected = clean_and_deduplicate(all_marks, deduplicate=self.dedup)
            self.progress.emit(f"清洗完成：{len(cands)} 个有效词条，正在查本地 ECDICT 词库...", 75)

            dict_svc = DictionaryService(cfg.dict_db_path, online_fallback=cfg.online_fallback)
            records: list[VocabRecord] = []
            try:
                for i, c in enumerate(cands, start=1):
                    entry = dict_svc.lookup(c.cleaned)
                    records.append(VocabRecord(candidate=c, entry=entry))
                    if cands:
                        self.progress.emit("", int(75 + 25 * (i / len(cands))))
            finally:
                dict_svc.close()

            self.finished.emit(records, rejected, self.images)
        except Exception as exc:
            self.failed.emit(str(exc))


class ExtractorPageWidget(QWidget):
    """Native Qt6 Color-Marked Exam Extractor -> Direct Import into Study System or Export TXT."""

    imported_to_study = Signal()

    def __init__(self, study_db: StudyDB, parent=None) -> None:
        super().__init__(parent)
        self.study_db = study_db
        self._images: list[Path] = []
        self._records: list[VocabRecord] = []
        self._rejected: list[ExtractedMark] = []
        self._detect_seq = 0
        self._last_checked_key = ""
        self._model_cache: dict[str, list[str]] = {}
        self._threads: list[Any] = []
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.timeout.connect(lambda: self._detect_models(silent=True))

        try:
            self.cfg = load_config()
        except Exception:
            self.cfg = load_config(provider_override="bailian")

        self._build_ui()
        self._sync_provider_ui()
        self._detect_models(silent=True)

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
        root = QVBoxLayout(wrap)
        root.setContentsMargins(18, 14, 18, 18)
        root.setSpacing(10)

        # Header
        title = QLabel("试卷彩笔生词提取")
        title.setStyleSheet("font-size:18px; font-weight:700; color:#1C1917;")
        root.addWidget(title)

        sub = QLabel("拍照提取带原句进入记忆曲线，或导出 .txt 生词本")
        sub.setWordWrap(True)
        sub.setStyleSheet("color:#78716C; font-size:12px;")
        root.addWidget(sub)

        # Adaptive container: stacks vertically on compact windows (< 780px), side-by-side when wide
        self.cards_flow = QBoxLayout(QBoxLayout.Direction.TopToBottom)
        self.cards_flow.setSpacing(14)

        # ---- Card 1: Photos & Model Config ----
        left_card = QFrame()
        left_card.setObjectName("Card")
        left_lay = QVBoxLayout(left_card)
        left_lay.setContentsMargins(16, 12, 16, 12)
        left_lay.setSpacing(8)

        img_btn_row = QHBoxLayout()
        img_btn_row.setSpacing(8)
        add_img_b = QPushButton("+ 添加照片")
        add_img_b.setObjectName("CompactPrimaryBtn")
        add_img_b.setCursor(Qt.CursorShape.PointingHandCursor)
        add_img_b.clicked.connect(self._add_images)
        add_dir_b = QPushButton("+ 文件夹")
        add_dir_b.setObjectName("CompactOutlineBtn")
        add_dir_b.setCursor(Qt.CursorShape.PointingHandCursor)
        add_dir_b.clicked.connect(self._add_folder)
        clr_b = QPushButton("清空")
        clr_b.setObjectName("GhostBtn")
        clr_b.clicked.connect(self._clear_images)
        img_btn_row.addWidget(add_img_b)
        img_btn_row.addWidget(add_dir_b)
        img_btn_row.addStretch()
        img_btn_row.addWidget(clr_b)
        left_lay.addLayout(img_btn_row)

        self.img_list = QListWidget()
        self.img_list.setFixedHeight(64)
        self.img_list.currentRowChanged.connect(self._on_select_img)
        left_lay.addWidget(self.img_list)

        self.preview_lbl = QLabel("点击上方照片可预览")
        self.preview_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_lbl.setFixedHeight(96)
        self.preview_lbl.setStyleSheet(
            "background:#F9F8F4; border:1px solid #E8E4DA; border-radius:10px; color:#78716C; font-size:12px;"
        )
        left_lay.addWidget(self.preview_lbl)

        # Provider & API Key
        prov_row = QHBoxLayout()
        prov_row.setSpacing(8)
        prov_lbl = QLabel("识别引擎")
        prov_lbl.setStyleSheet("color:#57534E; border:none;")
        prov_row.addWidget(prov_lbl)
        self.provider_combo = QComboBox()
        self.provider_combo.addItems(["阿里云百炼", "本地 Ollama (4060)"])
        self.provider_combo.setCurrentIndex(1 if self.cfg.provider == "ollama" else 0)
        self.provider_combo.currentIndexChanged.connect(self._on_provider_changed)
        prov_row.addWidget(self.provider_combo, 1)
        left_lay.addLayout(prov_row)

        self.key_widget = QWidget()
        kw_lay = QHBoxLayout(self.key_widget)
        kw_lay.setContentsMargins(0, 0, 0, 0)
        kw_lay.setSpacing(8)
        self.key_input = QLineEdit()
        self.key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_input.setPlaceholderText("输入阿里云百炼 API Key")
        saved_k = os.getenv("DASHSCOPE_API_KEY", "").strip()
        if saved_k and saved_k != PLACEHOLDER_API_KEY:
            self.key_input.setText(saved_k)
        self.key_input.textChanged.connect(self._on_key_changed)
        self.key_input.returnPressed.connect(lambda: self._detect_models(silent=True, force=True))
        kw_lay.addWidget(self.key_input, 1)
        save_key_b = QPushButton("保存")
        save_key_b.setObjectName("CompactOutlineBtn")
        save_key_b.clicked.connect(self._save_env)
        kw_lay.addWidget(save_key_b)
        left_lay.addWidget(self.key_widget)

        m_row = QHBoxLayout()
        m_row.setSpacing(8)
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.addItems(BAILIAN_MODELS)
        self.model_combo.setCurrentText(self.cfg.model)
        m_row.addWidget(self.model_combo, 1)
        self.detect_btn = QPushButton("检测")
        self.detect_btn.setObjectName("CompactOutlineBtn")
        self.detect_btn.clicked.connect(lambda: self._detect_models(silent=False, force=True))
        m_row.addWidget(self.detect_btn)
        left_lay.addLayout(m_row)

        self.model_status_lbl = QLabel("填入 API Key 后自动检测可用视觉模型")
        self.model_status_lbl.setStyleSheet("font-size:11px; color:#78716C; border:none;")
        self.model_status_lbl.setWordWrap(True)
        left_lay.addWidget(self.model_status_lbl)

        self.dedup_chk = QCheckBox("生词去重（按首次出现保留）")
        self.dedup_chk.setChecked(True)
        self.offline_chk = QCheckBox("仅用本地 ECDICT（不联网兜底）")
        self.offline_chk.setChecked(not self.cfg.online_fallback)
        left_lay.addWidget(self.dedup_chk)
        left_lay.addWidget(self.offline_chk)

        self.run_btn = QPushButton("开始提取彩笔生词")
        self.run_btn.setObjectName("PrimaryBtn")
        self.run_btn.setMinimumHeight(42)
        self.run_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.run_btn.clicked.connect(self._start_extract)
        left_lay.addWidget(self.run_btn)

        self.prog_bar = QProgressBar()
        self.prog_bar.setValue(0)
        left_lay.addWidget(self.prog_bar)

        self.status_lbl = QLabel("就绪")
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setStyleSheet("font-size:12px; color:#78716C; border:none;")
        left_lay.addWidget(self.status_lbl)
        left_lay.addStretch(1)

        # ---- Card 2: Extracted Words Preview + Import into Study ----
        right_card = QFrame()
        right_card.setObjectName("Card")
        r_lay = QVBoxLayout(right_card)
        r_lay.setContentsMargins(16, 14, 16, 14)
        r_lay.setSpacing(10)

        r_top = QHBoxLayout()
        r_title = QLabel("识别结果（勾选导入）")
        r_title.setStyleSheet("font-size:14px; font-weight:700; color:#1C1917; border:none;")
        r_top.addWidget(r_title)
        r_top.addStretch()
        self.res_count_lbl = QLabel("0 词")
        self.res_count_lbl.setStyleSheet("color:#78716C; font-size:12px; border:none;")
        r_top.addWidget(self.res_count_lbl)
        r_lay.addLayout(r_top)

        self.res_list = QListWidget()
        self.res_list.setMinimumHeight(130)
        self.res_list.setSizePolicy(self.res_list.sizePolicy().horizontalPolicy(), self.res_list.sizePolicy().verticalPolicy())
        r_lay.addWidget(self.res_list, 1)

        book_row = QHBoxLayout()
        book_row.setSpacing(8)
        imp_lbl = QLabel("导入词书")
        imp_lbl.setStyleSheet("color:#57534E; border:none;")
        book_row.addWidget(imp_lbl)
        self.target_book_combo = QComboBox()
        book_row.addWidget(self.target_book_combo, 1)
        r_lay.addLayout(book_row)

        act_row = QHBoxLayout()
        act_row.setSpacing(8)
        self.import_study_btn = QPushButton("加入学习计划 (带原句)")
        self.import_study_btn.setObjectName("PrimaryBtn")
        self.import_study_btn.setEnabled(False)
        self.import_study_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.import_study_btn.clicked.connect(self._import_to_study)
        act_row.addWidget(self.import_study_btn, 1)

        self.export_txt_btn = QPushButton("导出 .txt")
        self.export_txt_btn.setObjectName("OutlineBtn")
        self.export_txt_btn.setEnabled(False)
        self.export_txt_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.export_txt_btn.clicked.connect(self._export_txt)
        act_row.addWidget(self.export_txt_btn)
        r_lay.addLayout(act_row)

        self.cards_flow.addWidget(left_card, 2)
        self.cards_flow.addWidget(right_card, 3)
        root.addLayout(self.cards_flow, 1)

        scroll.setWidget(wrap)
        outer_root.addWidget(scroll)
        self._scroll = scroll
        self._wrap = wrap
        self._apply_responsive_direction(self.width())
        self.refresh_books()

    def _apply_responsive_direction(self, w: int) -> None:
        if hasattr(self, "cards_flow"):
            direction = QBoxLayout.Direction.LeftToRight if w >= 780 else QBoxLayout.Direction.TopToBottom
            if self.cards_flow.direction() != direction:
                self.cards_flow.setDirection(direction)
                self.cards_flow.invalidate()
                if hasattr(self, "_wrap") and self._wrap.layout():
                    self._wrap.layout().activate()
                    self._wrap.updateGeometry()
                if hasattr(self, "_scroll"):
                    self._scroll.updateGeometry()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._apply_responsive_direction(self.width())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply_responsive_direction(event.size().width())

    def cleanup(self) -> None:
        for t, _ in list(self._threads):
            try:
                if t.isRunning():
                    t.quit()
                    t.wait(1500)
            except RuntimeError:
                pass
        self._threads.clear()

    def refresh_books(self) -> None:
        books = self.study_db.list_books()
        cur = self.target_book_combo.currentData()
        self.target_book_combo.clear()
        for b in books:
            self.target_book_combo.addItem(b["name"], b["id"])
        idx = self.target_book_combo.findData(cur or "exam_notes")
        if idx >= 0:
            self.target_book_combo.setCurrentIndex(idx)

    def _current_provider(self) -> str:
        return "ollama" if "Ollama" in self.provider_combo.currentText() else "bailian"

    def _on_provider_changed(self) -> None:
        self._debounce.stop()
        self._detect_seq += 1
        self.detect_btn.setEnabled(True)
        self.detect_btn.setText("检测")
        self._sync_provider_ui()
        self._detect_models(silent=True)

    def _sync_provider_ui(self) -> None:
        prov = self._current_provider()
        self.key_widget.setVisible(prov == "bailian")
        cached = self._model_cache.get(prov) or (BAILIAN_MODELS if prov == "bailian" else OLLAMA_MODELS)
        cur = self.model_combo.currentText()
        self.model_combo.clear()
        self.model_combo.addItems(cached)
        if cur in cached:
            self.model_combo.setCurrentText(cur)
        else:
            self.model_combo.setCurrentText(cached[0])

    def _on_key_changed(self) -> None:
        self._debounce.stop()
        key = self.key_input.text().strip()
        if key != self._last_checked_key:
            self._model_cache.pop("bailian", None)
        if len(key) >= 12 and key != PLACEHOLDER_API_KEY and key != self._last_checked_key:
            self._debounce.start(800)

    def _detect_models(self, silent: bool = False, force: bool = False) -> None:
        prov = self._current_provider()
        key = self.key_input.text().strip()
        if prov == "bailian":
            if not key or key == PLACEHOLDER_API_KEY:
                if not silent:
                    self.model_status_lbl.setText("请先填写阿里云百炼 API Key")
                return
            if not force and key == self._last_checked_key and "bailian" in self._model_cache:
                return
            base_url = os.getenv("DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1").strip()
        else:
            base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1").strip()
            key = "ollama"

        self._detect_seq += 1
        seq = self._detect_seq
        self.detect_btn.setEnabled(False)
        self.detect_btn.setText("...")
        self.model_status_lbl.setText("正在检测可用视觉模型...")

        t = QThread(self)
        w = _DetectModelWorker(seq, prov, key, base_url)
        w.moveToThread(t)
        t.started.connect(w.run)

        def on_ok(s: int, p: str, k: str, vis: list, all_m: list) -> None:
            t.quit()
            if s != self._detect_seq or p != self._current_provider():
                return
            self.detect_btn.setEnabled(True)
            self.detect_btn.setText("检测")
            if p == "bailian":
                self._last_checked_key = k
            chosen = vis or all_m
            if chosen:
                self._model_cache[p] = chosen
                cur = self.model_combo.currentText().strip()
                self.model_combo.clear()
                self.model_combo.addItems(chosen)
                self.model_combo.setCurrentText(cur if cur in chosen else chosen[0])
                self.model_status_lbl.setText(f"✓ 已检测到 {len(vis)} 个可用视觉模型（共 {len(all_m)} 个）")
                self.model_status_lbl.setStyleSheet("font-size:11px; color:#047857;")
            else:
                self.model_status_lbl.setText("连接成功，但未返回模型列表")

        def on_err(s: int, p: str, msg: str) -> None:
            t.quit()
            if s != self._detect_seq or p != self._current_provider():
                return
            self.detect_btn.setEnabled(True)
            self.detect_btn.setText("检测")
            if p == "bailian":
                self._model_cache.pop("bailian", None)
                self._last_checked_key = ""
            friendly = "API Key 无效（401）" if "401" in msg else msg.splitlines()[0][:60]
            self.model_status_lbl.setText(f"✗ {friendly}")
            self.model_status_lbl.setStyleSheet("font-size:11px; color:#DC2626;")

        w.finished.connect(on_ok)
        w.failed.connect(on_err)
        t.finished.connect(w.deleteLater)
        t.finished.connect(t.deleteLater)
        self._threads.append((t, w))
        t.start()

    def _save_env(self) -> None:
        prov = self._current_provider()
        updates = {
            "PROVIDER": prov,
            "ONLINE_FALLBACK": "false" if self.offline_chk.isChecked() else "true",
        }
        k = self.key_input.text().strip()
        if k and k != PLACEHOLDER_API_KEY:
            updates["DASHSCOPE_API_KEY"] = k
        m = self.model_combo.currentText().strip()
        if prov == "bailian" and m:
            updates["DASHSCOPE_MODEL"] = m
        elif prov == "ollama" and m:
            updates["OLLAMA_MODEL"] = m
        path = save_env_settings(updates)
        QMessageBox.information(self, "已保存", f"配置已保存到：\n{path}")

    def _add_images(self) -> None:
        exts = " ".join(f"*{e}" for e in sorted(SUPPORTED_IMAGE_EXTS))
        files, _ = QFileDialog.getOpenFileNames(self, "选择试卷/文章照片", "", f"图片 ({exts})")
        existing = {p.resolve() for p in self._images}
        for f in files:
            p = Path(f)
            if p.resolve() not in existing:
                self._images.append(p)
                self.img_list.addItem(p.name)
        if self._images and self.img_list.currentRow() < 0:
            self.img_list.setCurrentRow(0)

    def _add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择包含试卷照片的文件夹")
        if not folder:
            return
        imgs = collect_images([folder])
        existing = {p.resolve() for p in self._images}
        for p in imgs:
            if p.resolve() not in existing:
                self._images.append(p)
                self.img_list.addItem(p.name)
        if self._images and self.img_list.currentRow() < 0:
            self.img_list.setCurrentRow(0)

    def _clear_images(self) -> None:
        self._images.clear()
        self.img_list.clear()
        self.preview_lbl.setPixmap(QPixmap())
        self.preview_lbl.setText("点击上方照片可预览")

    def _on_select_img(self, row: int) -> None:
        if 0 <= row < len(self._images):
            pix = QPixmap(str(self._images[row]))
            if not pix.isNull():
                self.preview_lbl.setPixmap(
                    pix.scaled(320, 140, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                )
                return
        self.preview_lbl.setPixmap(QPixmap())
        self.preview_lbl.setText("点击上方照片可预览")

    def _start_extract(self) -> None:
        if not self._images:
            QMessageBox.warning(self, "请先选图", "请先添加至少一张带彩笔标记的照片。")
            return
        prov = self._current_provider()
        key = self.key_input.text().strip()
        if prov == "bailian" and (not key or key == PLACEHOLDER_API_KEY):
            QMessageBox.warning(self, "缺少 API Key", "请先填写阿里云百炼 API Key，或切到本地 Ollama。")
            return

        self.run_btn.setEnabled(False)
        self.prog_bar.setValue(5)
        self.res_list.clear()

        t = QThread(self)
        w = _ExtractWorker(
            list(self._images),
            prov,
            self.model_combo.currentText().strip(),
            key,
            self.dedup_chk.isChecked(),
            self.offline_chk.isChecked(),
        )
        w.moveToThread(t)
        t.started.connect(w.run)

        def on_prog(msg: str, val: int) -> None:
            if msg:
                self.status_lbl.setText(msg)
            self.prog_bar.setValue(val)

        def on_done(recs: list[VocabRecord], rej: list[ExtractedMark], imgs: list[Path]) -> None:
            t.quit()
            self._records = recs
            self._rejected = rej
            self.run_btn.setEnabled(True)
            self.prog_bar.setValue(100)
            self.status_lbl.setText(f"提取完成：共 {len(recs)} 个生词")
            self.res_count_lbl.setText(f"{len(recs)} 词")

            self.res_list.clear()
            for r in recs:
                c = r.candidate
                e = r.entry
                meaning = (e.base_translation or e.translation or e.definition or "未命中释义").splitlines()[0]
                sent_tag = f"\n    原句: {c.sentence}" if c.sentence else ""
                item = QListWidgetItem(f"{c.cleaned}  —  {meaning}{sent_tag}")
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked)
                item.setData(Qt.ItemDataRole.UserRole, r)
                self.res_list.addItem(item)

            has_any = len(recs) > 0
            self.import_study_btn.setEnabled(has_any)
            self.export_txt_btn.setEnabled(has_any)

        def on_err(msg: str) -> None:
            t.quit()
            self.run_btn.setEnabled(True)
            self.prog_bar.setValue(0)
            self.status_lbl.setText(f"失败: {msg}")
            QMessageBox.critical(self, "提取失败", msg)

        w.progress.connect(on_prog)
        w.finished.connect(on_done)
        w.failed.connect(on_err)
        t.finished.connect(w.deleteLater)
        t.finished.connect(t.deleteLater)
        self._threads.append((t, w))
        t.start()

    def _import_to_study(self) -> None:
        book_id = self.target_book_combo.currentData() or "exam_notes"
        cfg = load_config()
        added = 0
        for i in range(self.res_list.count()):
            item = self.res_list.item(i)
            if item.checkState() != Qt.CheckState.Checked:
                continue
            rec: VocabRecord = item.data(Qt.ItemDataRole.UserRole)
            word_key = rec.entry.base_lemma or rec.entry.matched_word or rec.candidate.cleaned
            if rec.entry.match_type == "not_found":
                word_key = rec.candidate.cleaned
            ensure_word_in_study_db(self.study_db, cfg.dict_db_path, word_key, online_fallback=cfg.online_fallback)
            self.study_db.add_word_to_book(
                book_id,
                word_key,
                source_sentence=rec.candidate.sentence,
                source_sentence_cn=rec.candidate.sentence_cn,
                source_image=rec.candidate.source_image,
                reopen_if_chopped=True,
            )
            added += 1

        self.imported_to_study.emit()
        QMessageBox.information(
            self,
            "已融入学习体系",
            f"已成功将 {added} 个试卷生词（含原题例句）加入「{self.target_book_combo.currentText()}」！\n"
            "之前“斩”过的词如果本次再次划出，已自动为你恢复到待复习队列。",
        )

    def _export_txt(self) -> None:
        if not self._records or not self._images:
            return
        out_path = resolve_output_path(None, self._images[0])
        txt = format_wordbook_txt(
            self._records,
            self._rejected,
            [p.name for p in self._images],
            f"{self._current_provider()} / {self.model_combo.currentText()}",
        )
        saved = save_wordbook_txt(txt, out_path)
        QMessageBox.information(self, "导出成功", f"生词本已保存到：\n{saved}")
