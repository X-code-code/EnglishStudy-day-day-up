from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk
from PIL import Image, ImageOps

from .cleaner import clean_and_deduplicate
from .cli import resolve_output_path
from .config import PLACEHOLDER_API_KEY, load_config, save_env_settings
from .dictionary import DictionaryService
from .ecdict_setup import setup_ecdict
from .exporter import VocabRecord, format_wordbook_txt, save_wordbook_txt
from .extractor import ExtractedMark, VisionWordExtractor, list_available_models
from .image_utils import SUPPORTED_IMAGE_EXTS, collect_images


# Color palette (Light, Dark)
BG_APP = ("#F3F5F9", "#0F172A")
BG_CARD = ("#FFFFFF", "#1E293B")
BG_SUBTLE = ("#F8FAFC", "#172033")
BORDER_SUBTLE = ("#E2E8F0", "#334155")
TEXT_PRIMARY = ("#0F172A", "#F8FAFC")
TEXT_SECONDARY = ("#64748B", "#94A3B8")
ACCENT = ("#4F46E5", "#6366F1")
ACCENT_HOVER = ("#4338CA", "#4F46E5")
SEG_SELECTED = ("#E0E7FF", "#4F46E5")
SEG_SELECTED_HOVER = ("#C7D2FE", "#4338CA")
SEG_TEXT = ("#1E1B4B", "#F8FAFC")
SUCCESS_BG = ("#ECFDF5", "#064E3B")
SUCCESS_FG = ("#047857", "#6EE7B7")
WARN_BG = ("#FFFBEB", "#78350F")
WARN_FG = ("#B45309", "#FCD34D")
DANGER_FG = ("#DC2626", "#F87171")

BAILIAN_MODELS = ["qwen-vl-plus", "qwen-vl-max", "qwen2.5-vl-72b-instruct", "qwen2.5-vl-7b-instruct"]
OLLAMA_MODELS = ["qwen2.5vl:7b", "qwen2.5vl:3b", "llama3.2-vision:11b"]

FONT_FAMILY = "Microsoft YaHei UI" if sys.platform == "win32" else "PingFang SC"


class VocabExtractorApp(ctk.CTk):
    def __init__(self) -> None:
        ctk.set_appearance_mode("light")
        ctk.set_default_color_theme("blue")
        super().__init__()

        self.title("彩色标记生词自动提取工具")
        self.geometry("1160x760")
        self.minsize(980, 660)
        self.configure(fg_color=BG_APP)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self.image_paths: list[Path] = []
        self.selected_preview_path: Path | None = None
        self.preview_ctk_image: ctk.CTkImage | None = None
        self.last_output_path: Path | None = None
        self.last_wordbook_text: str = ""
        self._has_result: bool = False
        self.is_running: bool = False
        self._closing: bool = False
        self._show_key: bool = False
        self._detect_seq: int = 0
        self._detect_debounce_id: str | None = None
        self._last_checked_key: str = ""
        self._in_flight_detect: tuple[str, str] | None = None
        self._detected_models_cache: dict[str, list[str]] = {}
        self._ui_queue: queue.SimpleQueue[Callable[[], None]] = queue.SimpleQueue()
        self._poll_job_id: str | None = None

        # Load current config
        try:
            self.cfg = load_config()
        except Exception:
            self.cfg = load_config(provider_override="bailian")

        self._build_ui()
        self._sync_provider_ui()
        self._refresh_dict_badge()
        self._log("就绪。请添加带彩色笔标记的试卷/文章照片，然后点击“开始提取生词本”。")
        self._poll_ui_queue()
        # Auto-detect models on startup if key is already configured or using local Ollama
        self._detect_models(silent_if_empty=True)

    # ------------------------------------------------------------------
    # Lifecycle & Thread-Safe UI Helpers
    # ------------------------------------------------------------------
    def _on_close(self) -> None:
        self._closing = True
        for job_id in (self._detect_debounce_id, self._poll_job_id):
            if job_id is not None:
                try:
                    self.after_cancel(job_id)
                except tk.TclError:
                    pass
        self._detect_debounce_id = None
        self._poll_job_id = None
        self.destroy()

    def _poll_ui_queue(self) -> None:
        if self._closing:
            return
        while True:
            try:
                cb = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                cb()
            except (tk.TclError, RuntimeError):
                pass
        if not self._closing:
            try:
                self._poll_job_id = self.after(40, self._poll_ui_queue)
            except (tk.TclError, RuntimeError):
                pass

    def _safe_after(self, callback: Callable[[], None]) -> None:
        """Thread-safe dispatch to the Tk main thread via queue."""
        if self._closing:
            return
        self._ui_queue.put(callback)

    def _font(self, size: int, weight: str = "normal") -> ctk.CTkFont:
        return ctk.CTkFont(family=FONT_FAMILY, size=size, weight=weight)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=0, minsize=380)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=0)
        self.grid_rowconfigure(1, weight=1)

        self._build_header()
        self._build_left_panel()
        self._build_right_panel()

    def _build_header(self) -> None:
        header = ctk.CTkFrame(
            self,
            fg_color=BG_CARD,
            corner_radius=0,
            border_width=0,
            height=64,
        )
        header.grid(row=0, column=0, columnspan=2, sticky="ew")
        header.grid_columnconfigure(0, weight=1)
        header.grid_propagate(False)

        divider = ctk.CTkFrame(header, height=1, fg_color=BORDER_SUBTLE, corner_radius=0)
        divider.place(relx=0, rely=1.0, relwidth=1.0, anchor="sw")

        title_box = ctk.CTkFrame(header, fg_color="transparent")
        title_box.grid(row=0, column=0, sticky="w", padx=24, pady=10)

        ctk.CTkLabel(
            title_box,
            text="彩色标记生词提取工具",
            font=self._font(18, "bold"),
            text_color=TEXT_PRIMARY,
        ).pack(side="left")

        ctk.CTkLabel(
            title_box,
            text="  ·  彩笔标记识别  +  本地 ECDICT 词库",
            font=self._font(12),
            text_color=TEXT_SECONDARY,
        ).pack(side="left", pady=(3, 0))

        right_box = ctk.CTkFrame(header, fg_color="transparent")
        right_box.grid(row=0, column=1, sticky="e", padx=24)

        self.dict_badge_btn = ctk.CTkButton(
            right_box,
            text="检测词库...",
            font=self._font(12),
            height=30,
            corner_radius=15,
            fg_color=SUCCESS_BG,
            hover_color=SUCCESS_BG,
            text_color=SUCCESS_FG,
            command=self._on_click_dict_badge,
        )
        self.dict_badge_btn.pack(side="left", padx=(0, 12))

        self.theme_switch = ctk.CTkSegmentedButton(
            right_box,
            values=["浅色", "深色"],
            font=self._font(12),
            height=30,
            fg_color=BG_SUBTLE,
            selected_color=SEG_SELECTED,
            selected_hover_color=SEG_SELECTED_HOVER,
            unselected_color=BG_SUBTLE,
            unselected_hover_color=BORDER_SUBTLE,
            text_color=SEG_TEXT,
            command=self._on_theme_change,
        )
        self.theme_switch.set("浅色")
        self.theme_switch.pack(side="left")

    def _build_left_panel(self) -> None:
        left = ctk.CTkScrollableFrame(
            self,
            fg_color="transparent",
            corner_radius=0,
            scrollbar_button_color=BORDER_SUBTLE,
        )
        left.grid(row=1, column=0, sticky="nsew", padx=(18, 9), pady=16)
        left.grid_columnconfigure(0, weight=1)

        # ---- Card 1: Image Selection ----
        img_card = ctk.CTkFrame(
            left,
            fg_color=BG_CARD,
            corner_radius=14,
            border_width=1,
            border_color=BORDER_SUBTLE,
        )
        img_card.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        img_card.grid_columnconfigure(0, weight=1)

        top_row = ctk.CTkFrame(img_card, fg_color="transparent")
        top_row.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 8))
        top_row.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            top_row,
            text="1. 选择试卷 / 文章图片",
            font=self._font(14, "bold"),
            text_color=TEXT_PRIMARY,
        ).grid(row=0, column=0, sticky="w")

        self.img_count_label = ctk.CTkLabel(
            top_row,
            text="0 张",
            font=self._font(12),
            text_color=TEXT_SECONDARY,
        )
        self.img_count_label.grid(row=0, column=1, sticky="e")

        btn_row = ctk.CTkFrame(img_card, fg_color="transparent")
        btn_row.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 10))
        btn_row.grid_columnconfigure((0, 1), weight=1)

        ctk.CTkButton(
            btn_row,
            text="+ 添加图片",
            font=self._font(12, "bold"),
            height=34,
            corner_radius=8,
            fg_color=ACCENT,
            hover_color=ACCENT_HOVER,
            command=self._add_images,
        ).grid(row=0, column=0, sticky="ew", padx=(0, 6))

        ctk.CTkButton(
            btn_row,
            text="+ 添加文件夹",
            font=self._font(12),
            height=34,
            corner_radius=8,
            fg_color=BG_SUBTLE,
            hover_color=BORDER_SUBTLE,
            text_color=TEXT_PRIMARY,
            border_width=1,
            border_color=BORDER_SUBTLE,
            command=self._add_folder,
        ).grid(row=0, column=1, sticky="ew", padx=(0, 6))

        ctk.CTkButton(
            btn_row,
            text="清空",
            font=self._font(12),
            width=54,
            height=34,
            corner_radius=8,
            fg_color="transparent",
            hover_color=BG_SUBTLE,
            text_color=DANGER_FG,
            command=self._clear_images,
        ).grid(row=0, column=2)

        self.img_list_frame = ctk.CTkScrollableFrame(
            img_card,
            height=110,
            fg_color=BG_SUBTLE,
            corner_radius=10,
            border_width=1,
            border_color=BORDER_SUBTLE,
        )
        self.img_list_frame.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 10))
        self.img_list_frame.grid_columnconfigure(0, weight=1)

        self.preview_box = ctk.CTkFrame(
            img_card,
            height=150,
            fg_color=BG_SUBTLE,
            corner_radius=10,
            border_width=1,
            border_color=BORDER_SUBTLE,
        )
        self.preview_box.grid(row=3, column=0, sticky="ew", padx=16, pady=(0, 14))
        self.preview_box.grid_propagate(False)
        self.preview_box.grid_columnconfigure(0, weight=1)
        self.preview_box.grid_rowconfigure(0, weight=1)

        self.preview_label = ctk.CTkLabel(
            self.preview_box,
            text="点击上方列表中的图片可在此预览",
            font=self._font(12),
            text_color=TEXT_SECONDARY,
        )
        self.preview_label.grid(row=0, column=0)

        self._render_image_list()

        # ---- Card 2: Engine & Settings ----
        cfg_card = ctk.CTkFrame(
            left,
            fg_color=BG_CARD,
            corner_radius=14,
            border_width=1,
            border_color=BORDER_SUBTLE,
        )
        cfg_card.grid(row=1, column=0, sticky="ew", pady=(0, 14))
        cfg_card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            cfg_card,
            text="2. 识别引擎与配置",
            font=self._font(14, "bold"),
            text_color=TEXT_PRIMARY,
        ).grid(row=0, column=0, sticky="w", padx=16, pady=(14, 10))

        self.provider_seg = ctk.CTkSegmentedButton(
            cfg_card,
            values=["阿里云百炼", "本地 Ollama (4060)"],
            font=self._font(12, "bold"),
            height=34,
            fg_color=BG_SUBTLE,
            selected_color=SEG_SELECTED,
            selected_hover_color=SEG_SELECTED_HOVER,
            unselected_color=BG_SUBTLE,
            unselected_hover_color=BORDER_SUBTLE,
            text_color=SEG_TEXT,
            command=self._on_provider_change,
        )
        self.provider_seg.set("本地 Ollama (4060)" if self.cfg.provider == "ollama" else "阿里云百炼")
        self.provider_seg.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 10))

        # API Key row (placed ABOVE model selector so filling key auto-detects models)
        self.key_container = ctk.CTkFrame(cfg_card, fg_color="transparent")
        self.key_container.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 10))
        self.key_container.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            self.key_container,
            text="阿里云百炼 API Key（填完自动检测可用模型）",
            font=self._font(12),
            text_color=TEXT_SECONDARY,
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 4))

        self.api_key_entry = ctk.CTkEntry(
            self.key_container,
            placeholder_text="sk-xxxxxxxxxxxxxxxx",
            show="*",
            font=self._font(12),
            height=34,
            corner_radius=8,
            border_color=BORDER_SUBTLE,
        )
        saved_bailian_key = os.getenv("DASHSCOPE_API_KEY", "").strip()
        if saved_bailian_key and saved_bailian_key != PLACEHOLDER_API_KEY:
            self.api_key_entry.insert(0, saved_bailian_key)
        self.api_key_entry.grid(row=1, column=0, sticky="ew", padx=(0, 6))
        self.api_key_entry.bind("<KeyRelease>", self._on_api_key_edited)
        self.api_key_entry.bind("<Return>", self._on_api_key_commit)

        self.toggle_key_btn = ctk.CTkButton(
            self.key_container,
            text="显示",
            width=54,
            height=34,
            corner_radius=8,
            font=self._font(12),
            fg_color=BG_SUBTLE,
            hover_color=BORDER_SUBTLE,
            text_color=TEXT_PRIMARY,
            border_width=1,
            border_color=BORDER_SUBTLE,
            command=self._toggle_api_key_visibility,
        )
        self.toggle_key_btn.grid(row=1, column=1)

        # Model selection + manual detect button
        model_label_row = ctk.CTkFrame(cfg_card, fg_color="transparent")
        model_label_row.grid(row=3, column=0, sticky="ew", padx=16, pady=(0, 4))
        model_label_row.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            model_label_row,
            text="视觉模型（自动筛选可用识图模型）",
            font=self._font(12),
            text_color=TEXT_SECONDARY,
        ).grid(row=0, column=0, sticky="w")

        model_row = ctk.CTkFrame(cfg_card, fg_color="transparent")
        model_row.grid(row=4, column=0, sticky="ew", padx=16, pady=(0, 4))
        model_row.grid_columnconfigure(0, weight=1)

        self.model_combo = ctk.CTkComboBox(
            model_row,
            values=BAILIAN_MODELS,
            font=self._font(12),
            height=34,
            corner_radius=8,
            border_color=BORDER_SUBTLE,
        )
        self.model_combo.set(self.cfg.model)
        self.model_combo.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        self.detect_models_btn = ctk.CTkButton(
            model_row,
            text="检测",
            width=54,
            height=34,
            corner_radius=8,
            font=self._font(12),
            fg_color=BG_SUBTLE,
            hover_color=BORDER_SUBTLE,
            text_color=TEXT_PRIMARY,
            border_width=1,
            border_color=BORDER_SUBTLE,
            command=lambda: self._detect_models(silent_if_empty=False, force=True),
        )
        self.detect_models_btn.grid(row=0, column=1)

        self.model_status_label = ctk.CTkLabel(
            cfg_card,
            text="填入 API Key 后将自动检测可用视觉模型",
            font=self._font(11),
            text_color=TEXT_SECONDARY,
            anchor="w",
        )
        self.model_status_label.grid(row=5, column=0, sticky="ew", padx=16, pady=(0, 8))

        self.dedup_var = ctk.BooleanVar(value=True)
        self.offline_var = ctk.BooleanVar(value=not self.cfg.online_fallback)

        ctk.CTkCheckBox(
            cfg_card,
            text="生词去重（按首次出现顺序保留）",
            variable=self.dedup_var,
            font=self._font(12),
            text_color=TEXT_PRIMARY,
            checkbox_width=18,
            checkbox_height=18,
        ).grid(row=6, column=0, sticky="w", padx=16, pady=(2, 6))

        ctk.CTkCheckBox(
            cfg_card,
            text="查词仅用本地 ECDICT（不联网兜底）",
            variable=self.offline_var,
            font=self._font(12),
            text_color=TEXT_PRIMARY,
            checkbox_width=18,
            checkbox_height=18,
        ).grid(row=7, column=0, sticky="w", padx=16, pady=(0, 10))

        ctk.CTkButton(
            cfg_card,
            text="保存当前配置到 .env",
            font=self._font(12),
            height=32,
            corner_radius=8,
            fg_color=BG_SUBTLE,
            hover_color=BORDER_SUBTLE,
            text_color=TEXT_PRIMARY,
            border_width=1,
            border_color=BORDER_SUBTLE,
            command=self._save_config_clicked,
        ).grid(row=8, column=0, sticky="ew", padx=16, pady=(0, 14))

        # ---- Primary Run Action ----
        self.run_btn = ctk.CTkButton(
            left,
            text="开始提取生词本",
            font=self._font(15, "bold"),
            height=46,
            corner_radius=12,
            fg_color=ACCENT,
            hover_color=ACCENT_HOVER,
            command=self._start_extraction,
        )
        self.run_btn.grid(row=2, column=0, sticky="ew", pady=(0, 8))

        self.progress_bar = ctk.CTkProgressBar(
            left,
            height=8,
            corner_radius=4,
            progress_color=ACCENT,
        )
        self.progress_bar.grid(row=3, column=0, sticky="ew")
        self.progress_bar.set(0)

    def _build_right_panel(self) -> None:
        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=1, column=1, sticky="nsew", padx=(9, 18), pady=16)
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=1)

        stats_row = ctk.CTkFrame(right, fg_color="transparent")
        stats_row.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        stats_row.grid_columnconfigure((0, 1, 2), weight=1)

        self.stat_found = self._make_stat_card(stats_row, 0, "收录生词", "0", ACCENT)
        self.stat_uncertain = self._make_stat_card(stats_row, 1, "待确认项", "0", WARN_FG)
        self.stat_missed = self._make_stat_card(stats_row, 2, "未命中词", "0", DANGER_FG)

        main_card = ctk.CTkFrame(
            right,
            fg_color=BG_CARD,
            corner_radius=14,
            border_width=1,
            border_color=BORDER_SUBTLE,
        )
        main_card.grid(row=1, column=0, sticky="nsew")
        main_card.grid_columnconfigure(0, weight=1)
        main_card.grid_rowconfigure(0, weight=1)

        self.tabs = ctk.CTkTabview(
            main_card,
            fg_color="transparent",
            segmented_button_fg_color=BG_SUBTLE,
            segmented_button_selected_color=SEG_SELECTED,
            segmented_button_selected_hover_color=SEG_SELECTED_HOVER,
            segmented_button_unselected_color=BG_SUBTLE,
            segmented_button_unselected_hover_color=BORDER_SUBTLE,
            text_color=SEG_TEXT,
            corner_radius=10,
        )
        self.tabs.grid(row=0, column=0, sticky="nsew", padx=14, pady=(8, 10))

        tab_preview = self.tabs.add("生词本预览")
        tab_log = self.tabs.add("运行日志")

        tab_preview.grid_columnconfigure(0, weight=1)
        tab_preview.grid_rowconfigure(0, weight=1)
        tab_log.grid_columnconfigure(0, weight=1)
        tab_log.grid_rowconfigure(0, weight=1)

        self.preview_textbox = ctk.CTkTextbox(
            tab_preview,
            font=self._font(13),
            fg_color=BG_SUBTLE,
            text_color=TEXT_PRIMARY,
            corner_radius=10,
            border_width=1,
            border_color=BORDER_SUBTLE,
            wrap="word",
        )
        self.preview_textbox.grid(row=0, column=0, sticky="nsew")
        self.preview_textbox.insert(
            "1.0",
            "生成的生词本内容会显示在这里。\n\n"
            "使用提示：\n"
            "1. 用红笔、蓝笔、绿笔或荧光笔在试卷/文章上画横线或圈出生词；\n"
            "2. 在左侧点击“+ 添加图片”导入拍照图片；\n"
            "3. 配置阿里云百炼 API Key（或切换本地 4060 Ollama）；\n"
            "4. 点击“开始提取生词本”，即可自动查词并导出 .txt 文件。",
        )

        self.log_textbox = ctk.CTkTextbox(
            tab_log,
            font=ctk.CTkFont(family="Consolas" if sys.platform == "win32" else FONT_FAMILY, size=12),
            fg_color=BG_SUBTLE,
            text_color=TEXT_PRIMARY,
            corner_radius=10,
            border_width=1,
            border_color=BORDER_SUBTLE,
            wrap="word",
            state="disabled",
        )
        self.log_textbox.grid(row=0, column=0, sticky="nsew")

        bottom_bar = ctk.CTkFrame(main_card, fg_color="transparent")
        bottom_bar.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 14))
        bottom_bar.grid_columnconfigure(0, weight=1)

        self.output_path_label = ctk.CTkLabel(
            bottom_bar,
            text="尚未生成文件",
            font=self._font(12),
            text_color=TEXT_SECONDARY,
            anchor="w",
        )
        self.output_path_label.grid(row=0, column=0, sticky="ew", padx=(0, 10))

        action_btns = ctk.CTkFrame(bottom_bar, fg_color="transparent")
        action_btns.grid(row=0, column=1, sticky="e")

        self.copy_btn = ctk.CTkButton(
            action_btns,
            text="复制全部",
            width=82,
            height=32,
            corner_radius=8,
            font=self._font(12),
            fg_color=BG_SUBTLE,
            hover_color=BORDER_SUBTLE,
            text_color=TEXT_PRIMARY,
            border_width=1,
            border_color=BORDER_SUBTLE,
            command=self._copy_wordbook,
        )
        self.copy_btn.pack(side="left", padx=(0, 6))

        self.save_as_btn = ctk.CTkButton(
            action_btns,
            text="另存为...",
            width=82,
            height=32,
            corner_radius=8,
            font=self._font(12),
            fg_color=BG_SUBTLE,
            hover_color=BORDER_SUBTLE,
            text_color=TEXT_PRIMARY,
            border_width=1,
            border_color=BORDER_SUBTLE,
            command=self._save_as,
        )
        self.save_as_btn.pack(side="left", padx=(0, 6))

        self.open_dir_btn = ctk.CTkButton(
            action_btns,
            text="打开目录",
            width=82,
            height=32,
            corner_radius=8,
            font=self._font(12),
            fg_color=BG_SUBTLE,
            hover_color=BORDER_SUBTLE,
            text_color=TEXT_PRIMARY,
            border_width=1,
            border_color=BORDER_SUBTLE,
            command=self._open_output_dir,
        )
        self.open_dir_btn.pack(side="left", padx=(0, 6))

        self.open_file_btn = ctk.CTkButton(
            action_btns,
            text="打开文件",
            width=82,
            height=32,
            corner_radius=8,
            font=self._font(12, "bold"),
            fg_color=ACCENT,
            hover_color=ACCENT_HOVER,
            command=self._open_output_file,
        )
        self.open_file_btn.pack(side="left")

    def _make_stat_card(
        self,
        parent: ctk.CTkFrame,
        col: int,
        title: str,
        value: str,
        color: tuple[str, str],
    ) -> ctk.CTkLabel:
        card = ctk.CTkFrame(
            parent,
            fg_color=BG_CARD,
            corner_radius=12,
            border_width=1,
            border_color=BORDER_SUBTLE,
            height=68,
        )
        pad_l = 0 if col == 0 else 6
        pad_r = 0 if col == 2 else 6
        card.grid(row=0, column=col, sticky="ew", padx=(pad_l, pad_r))
        card.grid_propagate(False)
        card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            card,
            text=title,
            font=self._font(12),
            text_color=TEXT_SECONDARY,
        ).grid(row=0, column=0, sticky="w", padx=14, pady=(8, 0))

        val_lbl = ctk.CTkLabel(
            card,
            text=value,
            font=self._font(22, "bold"),
            text_color=color,
        )
        val_lbl.grid(row=1, column=0, sticky="w", padx=14, pady=(0, 6))
        return val_lbl

    # ------------------------------------------------------------------
    # State & Helpers
    # ------------------------------------------------------------------
    def _current_provider(self) -> str:
        return "ollama" if "Ollama" in self.provider_seg.get() else "bailian"

    def _on_theme_change(self, val: str) -> None:
        ctk.set_appearance_mode("dark" if val == "深色" else "light")

    def _cancel_detect_debounce(self) -> None:
        if self._detect_debounce_id is not None:
            try:
                self.after_cancel(self._detect_debounce_id)
            except tk.TclError:
                pass
            self._detect_debounce_id = None

    def _on_provider_change(self, _val: str) -> None:
        self._sync_provider_ui()
        self._detect_models(silent_if_empty=True)

    def _sync_provider_ui(self) -> None:
        # Invalidate any in-flight detection from a previous provider and reset button state
        self._cancel_detect_debounce()
        self._detect_seq += 1
        self._in_flight_detect = None
        self.detect_models_btn.configure(state="normal", text="检测")

        provider = self._current_provider()
        if provider == "bailian":
            cached = self._detected_models_cache.get("bailian") or BAILIAN_MODELS
            self.model_combo.configure(values=cached)
            if self.model_combo.get() not in cached:
                pref = os.getenv("DASHSCOPE_MODEL", "qwen-vl-plus")
                self.model_combo.set(pref if pref in cached else cached[0])
            self.key_container.grid()
            if "bailian" in self._detected_models_cache:
                self.model_status_label.configure(
                    text=f"✓ 已加载 {len(cached)} 个可用视觉模型",
                    text_color=SUCCESS_FG,
                )
            else:
                self.model_status_label.configure(
                    text="填入 API Key 后将自动检测可用视觉模型",
                    text_color=TEXT_SECONDARY,
                )
        else:
            cached = self._detected_models_cache.get("ollama") or OLLAMA_MODELS
            self.model_combo.configure(values=cached)
            if self.model_combo.get() not in cached:
                pref = os.getenv("OLLAMA_MODEL", "qwen2.5vl:7b")
                self.model_combo.set(pref if pref in cached else cached[0])
            self.key_container.grid_remove()
            if "ollama" in self._detected_models_cache:
                self.model_status_label.configure(
                    text=f"✓ 已加载 {len(cached)} 个本地 Ollama 模型",
                    text_color=SUCCESS_FG,
                )
            else:
                self.model_status_label.configure(
                    text="点击“检测”可读取本机 Ollama 已安装的模型",
                    text_color=TEXT_SECONDARY,
                )

    def _on_api_key_edited(self, _event=None) -> None:
        if self._current_provider() != "bailian":
            return
        self._cancel_detect_debounce()

        key = self.api_key_entry.get().strip()
        if key != self._last_checked_key:
            self._detected_models_cache.pop("bailian", None)
        if len(key) >= 12 and key != PLACEHOLDER_API_KEY and key != self._last_checked_key:
            self._detect_debounce_id = self.after(
                800, lambda: self._detect_models(silent_if_empty=True)
            )

    def _on_api_key_commit(self, _event=None) -> None:
        if self._current_provider() != "bailian":
            return
        self._cancel_detect_debounce()
        key = self.api_key_entry.get().strip()
        if len(key) >= 12 and key != PLACEHOLDER_API_KEY and key != self._last_checked_key:
            self._detect_models(silent_if_empty=True)

    def _detect_models(self, silent_if_empty: bool = False, force: bool = False) -> None:
        provider = self._current_provider()
        key = self.api_key_entry.get().strip()

        if provider == "bailian":
            if not key or key == PLACEHOLDER_API_KEY:
                if not silent_if_empty:
                    self.model_status_label.configure(
                        text="请先在上方填入阿里云百炼 API Key",
                        text_color=WARN_FG,
                    )
                return
            if not force and key == self._last_checked_key and "bailian" in self._detected_models_cache:
                return
            base_url = os.getenv(
                "DASHSCOPE_BASE_URL",
                "https://dashscope.aliyuncs.com/compatible-mode/v1",
            ).strip()
        else:
            base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1").strip()
            key = os.getenv("OLLAMA_API_KEY", "ollama").strip() or "ollama"

        if not force and self._in_flight_detect == (provider, key):
            return

        self._detect_seq += 1
        seq = self._detect_seq
        self._in_flight_detect = (provider, key)
        self.detect_models_btn.configure(state="disabled", text="...")
        self.model_status_label.configure(
            text="正在检测可用模型..." if provider == "bailian" else "正在连接本地 Ollama 检测已装模型...",
            text_color=TEXT_SECONDARY,
        )

        def worker() -> None:
            try:
                vision_models, all_models = list_available_models(
                    provider=provider,
                    api_key=key,
                    base_url=base_url,
                )
            except Exception as exc:
                err_raw = str(exc)
                if "401" in err_raw or "Authentication" in err_raw or "InvalidApiKey" in err_raw:
                    friendly = "API Key 无效（401 认证失败），请检查后重试"
                elif provider == "ollama" and ("Connection" in err_raw or "refused" in err_raw or "11434" in err_raw):
                    friendly = "未检测到本地 Ollama 服务（请先启动 Ollama）"
                else:
                    first_line = err_raw.splitlines()[0] if err_raw else "未知错误"
                    friendly = f"检测失败：{first_line[:60]}"

                def on_err() -> None:
                    if seq != self._detect_seq or self._current_provider() != provider:
                        return
                    self._in_flight_detect = None
                    if provider == "bailian":
                        self._detected_models_cache.pop("bailian", None)
                        self._last_checked_key = ""
                    self.detect_models_btn.configure(state="normal", text="检测")
                    self.model_status_label.configure(text=f"✗ {friendly}", text_color=DANGER_FG)
                    self._log(f"[模型检测] {provider}: {friendly}")

                self._safe_after(on_err)
                return

            def on_ok() -> None:
                if seq != self._detect_seq or self._current_provider() != provider:
                    return
                self._in_flight_detect = None
                self.detect_models_btn.configure(state="normal", text="检测")
                if provider == "bailian":
                    self._last_checked_key = key

                chosen_list = vision_models if vision_models else all_models
                if not chosen_list:
                    fallback = BAILIAN_MODELS if provider == "bailian" else OLLAMA_MODELS
                    self.model_combo.configure(values=fallback)
                    tip = (
                        "连接成功，但本机尚未拉取模型（可运行 ollama pull qwen2.5vl:7b）"
                        if provider == "ollama"
                        else "验证成功，但接口未返回模型列表，可手动输入模型名"
                    )
                    self.model_status_label.configure(text=f"⚠ {tip}", text_color=WARN_FG)
                    self._log(f"[模型检测] {tip}")
                    return

                self._detected_models_cache[provider] = chosen_list
                current = self.model_combo.get().strip()
                self.model_combo.configure(values=chosen_list)
                if current in chosen_list:
                    self.model_combo.set(current)
                else:
                    self.model_combo.set(chosen_list[0])

                if vision_models:
                    status_text = f"✓ 已检测到 {len(vision_models)} 个可用视觉模型（共 {len(all_models)} 个）"
                else:
                    status_text = f"✓ 已检测到 {len(all_models)} 个模型（请确认所选模型支持识图）"

                self.model_status_label.configure(text=status_text, text_color=SUCCESS_FG)
                self._log(f"[模型检测] {provider}: {status_text}，当前选中: {self.model_combo.get()}")

            self._safe_after(on_ok)

        threading.Thread(target=worker, daemon=True).start()

    def _toggle_api_key_visibility(self) -> None:
        self._show_key = not self._show_key
        self.api_key_entry.configure(show="" if self._show_key else "*")
        self.toggle_key_btn.configure(text="隐藏" if self._show_key else "显示")

    def _refresh_dict_badge(self) -> None:
        db_path = self.cfg.dict_db_path
        if db_path.exists():
            size_mb = db_path.stat().st_size / (1024 * 1024)
            self.dict_badge_btn.configure(
                text=f"本地词库就绪 ({size_mb:.0f}MB)",
                fg_color=SUCCESS_BG,
                hover_color=SUCCESS_BG,
                text_color=SUCCESS_FG,
            )
        else:
            self.dict_badge_btn.configure(
                text="本地词库未安装 · 点击下载",
                fg_color=WARN_BG,
                hover_color=WARN_BG,
                text_color=WARN_FG,
            )

    def _on_click_dict_badge(self) -> None:
        if self.cfg.dict_db_path.exists():
            messagebox.showinfo(
                "本地词库状态",
                f"本地 ECDICT SQLite 词库已就绪：\n{self.cfg.dict_db_path}",
            )
            return
        if self.is_running:
            return
        if not messagebox.askyesno("下载本地词库", "是否现在下载 ECDICT 完整版 SQLite 词库（约 206MB 压缩包）？"):
            return

        self.is_running = True
        self.run_btn.configure(state="disabled", text="正在下载本地词库...")
        self.tabs.set("运行日志")
        self.progress_bar.set(0.02)

        def on_progress(msg: str, frac: float | None) -> None:
            self._log_async(msg)
            if frac is not None:
                self._safe_after(lambda p=frac: self.progress_bar.set(p))

        def worker() -> None:
            try:
                self._log_async("开始下载并初始化 ECDICT 本地词库，请稍候...")
                setup_ecdict(self.cfg.dict_db_path, full=True, progress_cb=on_progress)
                self._log_async("本地词库初始化完成！")
            except Exception as exc:
                err_msg = str(exc)
                self._log_async(f"[错误] 词库下载失败: {err_msg}")
                self._safe_after(lambda msg=err_msg: messagebox.showerror("下载失败", msg))
            finally:
                def done() -> None:
                    self.progress_bar.set(0)
                    self.is_running = False
                    self.run_btn.configure(state="normal", text="开始提取生词本")
                    self._refresh_dict_badge()

                self._safe_after(done)

        threading.Thread(target=worker, daemon=True).start()

    def _log(self, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.log_textbox.configure(state="normal")
        self.log_textbox.insert("end", f"[{ts}] {message}\n")
        self.log_textbox.see("end")
        self.log_textbox.configure(state="disabled")

    def _log_async(self, message: str) -> None:
        self._safe_after(lambda m=message: self._log(m))

    # ------------------------------------------------------------------
    # Image List & Preview
    # ------------------------------------------------------------------
    def _clear_preview(self, text: str = "点击上方列表中的图片可在此预览") -> None:
        self.preview_ctk_image = None
        self.preview_label.configure(image=None, text=text)
        # Work around CustomTkinter keeping stale tk PhotoImage reference on underlying label
        if hasattr(self.preview_label, "_label"):
            self.preview_label._label.configure(image="")

    def _add_images(self) -> None:
        exts = " ".join(f"*{e}" for e in sorted(SUPPORTED_IMAGE_EXTS))
        files = filedialog.askopenfilenames(
            title="选择带彩色标记的图片",
            filetypes=[("图片文件", exts), ("所有文件", "*.*")],
        )
        if not files:
            return
        added = 0
        existing = {p.resolve() for p in self.image_paths}
        for f in files:
            p = Path(f)
            if p.resolve() not in existing:
                self.image_paths.append(p)
                existing.add(p.resolve())
                added += 1
        if added and self.image_paths and not self.selected_preview_path:
            self._show_preview(self.image_paths[0])
        else:
            self._render_image_list()
        self._log(f"已添加 {added} 张图片（当前共 {len(self.image_paths)} 张）。")

    def _add_folder(self) -> None:
        folder = filedialog.askdirectory(title="选择包含图片的文件夹")
        if not folder:
            return
        try:
            imgs = collect_images([folder])
        except Exception as exc:
            messagebox.showerror("读取失败", str(exc))
            return
        existing = {p.resolve() for p in self.image_paths}
        added = 0
        for p in imgs:
            if p.resolve() not in existing:
                self.image_paths.append(p)
                existing.add(p.resolve())
                added += 1
        if added and self.image_paths and not self.selected_preview_path:
            self._show_preview(self.image_paths[0])
        else:
            self._render_image_list()
        self._log(f"从文件夹导入 {added} 张图片（当前共 {len(self.image_paths)} 张）。")

    def _clear_images(self) -> None:
        self.image_paths.clear()
        self.selected_preview_path = None
        self._clear_preview()
        self._render_image_list()

    def _remove_image(self, path: Path) -> None:
        self.image_paths = [p for p in self.image_paths if p != path]
        if self.selected_preview_path == path:
            if self.image_paths:
                self._show_preview(self.image_paths[0])
                return
            self.selected_preview_path = None
            self._clear_preview()
        self._render_image_list()

    def _render_image_list(self) -> None:
        for w in self.img_list_frame.winfo_children():
            w.destroy()

        self.img_count_label.configure(text=f"{len(self.image_paths)} 张")

        if not self.image_paths:
            ctk.CTkLabel(
                self.img_list_frame,
                text="暂未添加图片，点击上方按钮选择照片",
                font=self._font(12),
                text_color=TEXT_SECONDARY,
            ).grid(row=0, column=0, pady=32)
            return

        for idx, p in enumerate(self.image_paths):
            row = ctk.CTkFrame(self.img_list_frame, fg_color="transparent")
            row.grid(row=idx, column=0, sticky="ew", pady=2)
            row.grid_columnconfigure(0, weight=1)

            is_sel = self.selected_preview_path == p
            btn = ctk.CTkButton(
                row,
                text=f"{idx + 1}. {p.name}",
                anchor="w",
                height=28,
                corner_radius=6,
                font=self._font(12, "bold" if is_sel else "normal"),
                fg_color=BG_CARD if is_sel else "transparent",
                hover_color=BORDER_SUBTLE,
                text_color=ACCENT if is_sel else TEXT_PRIMARY,
                command=lambda path=p: self._show_preview(path),
            )
            btn.grid(row=0, column=0, sticky="ew", padx=(0, 4))

            rm = ctk.CTkButton(
                row,
                text="×",
                width=26,
                height=26,
                corner_radius=6,
                font=self._font(13, "bold"),
                fg_color="transparent",
                hover_color=BORDER_SUBTLE,
                text_color=TEXT_SECONDARY,
                command=lambda path=p: self._remove_image(path),
            )
            rm.grid(row=0, column=1)

    def _show_preview(self, path: Path) -> None:
        self.selected_preview_path = path
        self._render_image_list()
        try:
            with Image.open(path) as im:
                im = ImageOps.exif_transpose(im)
                if im.mode != "RGB":
                    im = im.convert("RGB")
                im.thumbnail((310, 138), Image.Resampling.LANCZOS)
                w, h = im.size
                self.preview_ctk_image = ctk.CTkImage(light_image=im.copy(), dark_image=im.copy(), size=(w, h))
                self.preview_label.configure(image=self.preview_ctk_image, text="")
        except Exception as exc:
            self._clear_preview(f"无法预览: {exc}")

    # ------------------------------------------------------------------
    # Config Save & Extraction Worker
    # ------------------------------------------------------------------
    def _save_config_clicked(self) -> None:
        provider = self._current_provider()
        model = self.model_combo.get().strip()
        updates = {
            "PROVIDER": provider,
            "ONLINE_FALLBACK": "false" if self.offline_var.get() else "true",
        }
        key = self.api_key_entry.get().strip()
        if key and key != PLACEHOLDER_API_KEY:
            updates["DASHSCOPE_API_KEY"] = key
        if provider == "bailian" and model:
            updates["DASHSCOPE_MODEL"] = model
        elif provider == "ollama" and model:
            updates["OLLAMA_MODEL"] = model

        env_path = save_env_settings(updates)
        self.cfg = load_config()
        self._log(f"配置已保存到 {env_path}")
        messagebox.showinfo("已保存", f"配置已保存到：\n{env_path}")

    def _start_extraction(self) -> None:
        if self.is_running:
            return
        if not self.image_paths:
            messagebox.showwarning("请先选图", "请先点击左侧“+ 添加图片”选择至少一张试卷或文章照片。")
            return

        provider = self._current_provider()
        model = self.model_combo.get().strip()
        key = self.api_key_entry.get().strip()

        if provider == "bailian":
            if not key or key == PLACEHOLDER_API_KEY:
                messagebox.showwarning(
                    "缺少 API Key",
                    "请先在左侧填入阿里云百炼 API Key，或切换到“本地 Ollama (4060)”离线模式。",
                )
                return
            os.environ["DASHSCOPE_API_KEY"] = key

        try:
            config = load_config(
                provider_override=provider,
                model_override=model or None,
                online_fallback_override=not self.offline_var.get(),
            )
        except Exception as exc:
            messagebox.showerror("配置错误", str(exc))
            return

        images = list(self.image_paths)
        dedup = self.dedup_var.get()

        self.is_running = True
        self.run_btn.configure(state="disabled", text="正在识别与查词...")
        self.progress_bar.set(0.05)
        self.tabs.set("运行日志")
        self._log("=" * 48)
        self._log(f"开始任务 | 引擎: {config.provider} / {config.model} | 图片: {len(images)} 张")

        def on_dict_progress(msg: str, frac: float | None) -> None:
            self._log_async(msg)
            if frac is not None:
                self._safe_after(lambda p=0.05 + 0.1 * frac: self.progress_bar.set(p))

        def worker() -> None:
            try:
                if not config.dict_db_path.exists():
                    self._log_async("未检测到本地词库，正在自动下载初始化 ECDICT...")
                    try:
                        setup_ecdict(config.dict_db_path, full=True, progress_cb=on_dict_progress)
                        self._safe_after(self._refresh_dict_badge)
                    except Exception as exc:
                        self._log_async(f"[警告] 词库下载失败 ({exc})，将仅尝试在线查词。")

                extractor = VisionWordExtractor(config)
                all_marks: list[ExtractedMark] = []
                succeeded = 0

                for idx, img in enumerate(images, start=1):
                    self._log_async(f"[{idx}/{len(images)}] 正在识别: {img.name} ...")
                    try:
                        marks = extractor.extract_from_image(img, log_cb=self._log_async)
                        succeeded += 1
                        self._log_async(f"  -> 提取到 {len(marks)} 个彩色标记候选")
                        all_marks.extend(marks)
                    except Exception as exc:
                        self._log_async(f"  -> [失败] {img.name}: {exc}")
                    prog = 0.15 + 0.60 * (idx / len(images))
                    self._safe_after(lambda p=prog: self.progress_bar.set(p))

                if succeeded == 0:
                    raise RuntimeError("所有图片识别均失败，请检查 API Key、网络或本地 Ollama 服务是否已启动。")

                candidates, rejected = clean_and_deduplicate(all_marks, deduplicate=dedup)
                self._log_async(f"清洗完成：有效生词 {len(candidates)} 个（过滤噪声 {len(rejected)} 条），正在查词...")

                dict_service = DictionaryService(
                    db_path=config.dict_db_path,
                    online_fallback=config.online_fallback,
                )
                records: list[VocabRecord] = []
                try:
                    for i, cand in enumerate(candidates, start=1):
                        entry = dict_service.lookup(cand.cleaned)
                        records.append(VocabRecord(candidate=cand, entry=entry))
                        if candidates:
                            prog = 0.75 + 0.2 * (i / len(candidates))
                            self._safe_after(lambda p=prog: self.progress_bar.set(p))
                finally:
                    dict_service.close()

                out_path = resolve_output_path(None, images[0])
                txt = format_wordbook_txt(
                    records=records,
                    rejected_marks=rejected,
                    source_images=[img.name for img in images],
                    provider_label=f"{config.provider} / {config.model}",
                )
                saved = save_wordbook_txt(txt, out_path)

                found_cnt = sum(1 for r in records if r.entry.match_type != "not_found")
                miss_cnt = len(records) - found_cnt
                uncertain_cnt = (
                    sum(1 for r in records if r.candidate.uncertain or r.entry.match_type == "fuzzy")
                    + len(rejected)
                )

                self._log_async(f"完成！收录 {found_cnt} 词，待确认 {uncertain_cnt} 条，未命中 {miss_cnt} 词。")
                self._log_async(f"已保存到: {saved}")

                def on_success() -> None:
                    self.last_output_path = saved
                    self.last_wordbook_text = txt
                    self._has_result = True
                    self.stat_found.configure(text=str(found_cnt))
                    self.stat_uncertain.configure(text=str(uncertain_cnt))
                    self.stat_missed.configure(text=str(miss_cnt))
                    self.output_path_label.configure(text=f"已保存: {saved}")
                    self.preview_textbox.delete("1.0", "end")
                    self.preview_textbox.insert("1.0", txt)
                    self.progress_bar.set(1.0)
                    self.tabs.set("生词本预览")

                self._safe_after(on_success)
            except Exception as exc:
                err_msg = str(exc)
                self._log_async(f"[错误] {err_msg}")
                self._safe_after(lambda msg=err_msg: messagebox.showerror("提取失败", msg))
            finally:
                def reset_btn() -> None:
                    self.is_running = False
                    self.run_btn.configure(state="normal", text="开始提取生词本")

                self._safe_after(reset_btn)

        threading.Thread(target=worker, daemon=True).start()

    # ------------------------------------------------------------------
    # Output Actions
    # ------------------------------------------------------------------
    def _copy_wordbook(self) -> None:
        if not self._has_result:
            messagebox.showinfo("提示", "请先运行提取生成生词本内容。")
            return
        text = self.preview_textbox.get("1.0", "end").strip()
        if not text:
            return
        self.clipboard_clear()
        self.clipboard_append(text)
        self._log("已复制生词本内容到剪贴板。")

    def _save_as(self) -> None:
        if not self._has_result:
            messagebox.showinfo("提示", "请先运行提取生成生词本内容。")
            return
        text = self.preview_textbox.get("1.0", "end").strip()
        if not text:
            messagebox.showinfo("提示", "当前没有可保存的内容。")
            return
        path = filedialog.asksaveasfilename(
            title="另存为生词本",
            defaultextension=".txt",
            initialfile="生词本.txt",
            filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")],
        )
        if not path:
            return
        saved = save_wordbook_txt(text + "\n", Path(path))
        self.last_output_path = saved
        self.output_path_label.configure(text=f"已保存: {saved}")
        self._log(f"已另存为: {saved}")

    def _open_output_file(self) -> None:
        if not self.last_output_path or not self.last_output_path.exists():
            messagebox.showinfo("提示", "请先运行提取生成生词本文件。")
            return
        if sys.platform == "win32":
            os.startfile(str(self.last_output_path))
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(self.last_output_path)])

    def _open_output_dir(self) -> None:
        if not self.last_output_path or not self.last_output_path.exists():
            messagebox.showinfo("提示", "请先运行提取生成生词本文件。")
            return
        if sys.platform == "win32":
            subprocess.Popen(["explorer", f"/select,{self.last_output_path}"])
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(self.last_output_path.parent)])


def main() -> None:
    app = VocabExtractorApp()
    app.mainloop()


if __name__ == "__main__":
    main()
