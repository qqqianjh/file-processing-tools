from __future__ import annotations

import ctypes
import inspect
import shutil
import subprocess
import sys
import tempfile
import threading
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

try:
    import fitz  # PyMuPDF
except ImportError:
    fitz = None


APP_TITLE = "PDF文件压缩工具"
DEFAULT_WINDOW_SIZE = "1120x720"
FONT_FAMILY = "Microsoft YaHei UI"
COLOR_BG = "#f5f5f7"
COLOR_SURFACE = "#ffffff"
COLOR_CANVAS = "#f0f3f7"
COLOR_TEXT = "#1d1d1f"
COLOR_MUTED = "#6e6e73"
COLOR_BORDER = "#d8dee8"
COLOR_BLUE = "#0071e3"
COLOR_BLUE_HOVER = "#147ce5"
COLOR_GREEN = "#1f8f5f"

COMPRESSION_PRESETS: Dict[str, Dict[str, object]] = {
    "无损优化": {
        "quality": 0,
        "dpi_threshold": 0,
        "dpi_target": 0,
        "rewrite_images": False,
        "remove_metadata": False,
        "remove_embedded_files": False,
        "grayscale": False,
        "clean": False,
        "garbage": 3,
        "hint": "只清理冗余对象并压缩未压缩流，尽量不改变画面质量。",
    },
    "均衡推荐": {
        "quality": 82,
        "dpi_threshold": 220,
        "dpi_target": 150,
        "rewrite_images": True,
        "remove_metadata": True,
        "remove_embedded_files": False,
        "grayscale": False,
        "clean": True,
        "garbage": 4,
        "hint": "适合常见文档和带图 PDF，压缩率与清晰度比较均衡。",
    },
    "高压缩": {
        "quality": 65,
        "dpi_threshold": 170,
        "dpi_target": 110,
        "rewrite_images": True,
        "remove_metadata": True,
        "remove_embedded_files": True,
        "grayscale": False,
        "clean": True,
        "garbage": 4,
        "hint": "更积极地重采样图片，文件更小，图片细节可能下降。",
    },
    "扫描件优先": {
        "quality": 58,
        "dpi_threshold": 150,
        "dpi_target": 96,
        "rewrite_images": True,
        "remove_metadata": True,
        "remove_embedded_files": True,
        "grayscale": True,
        "clean": True,
        "garbage": 4,
        "hint": "适合主要由扫描图片组成的 PDF，会转灰度并降低图片分辨率。",
    },
}


@dataclass
class PDFState:
    path: Path
    page_count: int
    image_count: int
    encrypted: bool
    fast_web: bool


@dataclass
class CompressionOptions:
    preset_name: str
    quality: int
    dpi_threshold: int
    dpi_target: int
    rewrite_images: bool
    remove_metadata: bool
    remove_embedded_files: bool
    grayscale: bool
    linearize: bool
    keep_smaller: bool
    clean: bool
    garbage: int


@dataclass
class CompressionResult:
    output_path: Path
    input_size: int
    output_size: int
    kept_original: bool
    notes: str


@dataclass
class CompressionCandidate:
    path: Path
    engine: str
    notes: str


def enable_high_dpi_awareness() -> None:
    if sys.platform != "win32":
        return

    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except (AttributeError, OSError):
        pass

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        return
    except (AttributeError, OSError):
        pass

    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except (AttributeError, OSError):
        pass


class PDFCompressorApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(APP_TITLE)
        self.geometry(DEFAULT_WINDOW_SIZE)
        self.minsize(1040, 680)
        self._configure_tk_scaling()
        self.configure(bg=COLOR_BG)

        self.state_data: Optional[PDFState] = None
        self.worker: Optional[threading.Thread] = None

        self.compression_preset = tk.StringVar(value="均衡推荐")
        self.quality_percent = tk.IntVar(value=82)
        self.dpi_threshold = tk.StringVar(value="220")
        self.dpi_target = tk.StringVar(value="150")
        self.rewrite_images = tk.BooleanVar(value=True)
        self.remove_metadata = tk.BooleanVar(value=True)
        self.remove_embedded_files = tk.BooleanVar(value=False)
        self.grayscale = tk.BooleanVar(value=False)
        self.linearize = tk.BooleanVar(value=False)
        self.keep_smaller = tk.BooleanVar(value=True)
        self.output_path = tk.StringVar(value="")
        self.status_text = tk.StringVar(value="请选择一个 PDF 文件开始处理")
        self.info_text = tk.StringVar(value="未导入 PDF")
        self.result_text = tk.StringVar(value="")
        self.option_checkbuttons = []

        self._configure_styles()
        self._build_ui()
        self._bind_events()
        self._on_preset_changed()

        if fitz is None:
            self.after(300, self._show_missing_dependency)

    def _configure_tk_scaling(self) -> None:
        try:
            scaling = max(1.0, self.winfo_fpixels("1i") / 72.0)
            self.tk.call("tk", "scaling", scaling)
        except tk.TclError:
            pass

    def _configure_styles(self) -> None:
        style = ttk.Style(self)
        if "clam" in style.theme_names():
            style.theme_use("clam")

        style.configure("TFrame", background=COLOR_BG)
        style.configure("Panel.TFrame", background=COLOR_SURFACE, relief="flat")
        style.configure("TLabel", background=COLOR_BG, foreground=COLOR_TEXT, font=(FONT_FAMILY, 10))
        style.configure("Panel.TLabel", background=COLOR_SURFACE, foreground=COLOR_TEXT, font=(FONT_FAMILY, 10))
        style.configure("Title.TLabel", background=COLOR_BG, foreground=COLOR_TEXT, font=(FONT_FAMILY, 20, "bold"))
        style.configure("Subtle.TLabel", background=COLOR_SURFACE, foreground=COLOR_MUTED, font=(FONT_FAMILY, 9))
        style.configure("Info.TLabel", background=COLOR_SURFACE, foreground="#344054", font=(FONT_FAMILY, 10))
        style.configure("Status.TLabel", background=COLOR_BG, foreground=COLOR_MUTED, font=(FONT_FAMILY, 9))
        style.configure(
            "TButton",
            font=(FONT_FAMILY, 10),
            padding=(13, 8),
            borderwidth=1,
            relief="flat",
            background="#ffffff",
            bordercolor=COLOR_BORDER,
        )
        style.map(
            "TButton",
            background=[("active", "#eef2f7"), ("pressed", "#e7ebf0")],
            foreground=[("disabled", "#a6a6aa")],
        )
        style.configure(
            "Primary.TButton",
            font=(FONT_FAMILY, 10, "bold"),
            padding=(16, 9),
            background=COLOR_BLUE,
            foreground="#ffffff",
            bordercolor=COLOR_BLUE,
            lightcolor=COLOR_BLUE,
            darkcolor=COLOR_BLUE,
        )
        style.map(
            "Primary.TButton",
            background=[("active", COLOR_BLUE_HOVER), ("pressed", "#005bb5"), ("disabled", "#a7c7f1")],
            foreground=[("active", "#ffffff"), ("pressed", "#ffffff"), ("disabled", "#ffffff")],
        )
        style.configure("TCheckbutton", background=COLOR_SURFACE, foreground=COLOR_TEXT, font=(FONT_FAMILY, 10))
        style.configure("TCombobox", padding=(9, 7), arrowsize=16, fieldbackground="#fbfbfd")
        style.configure("TEntry", padding=(9, 7), fieldbackground="#fbfbfd")
        style.configure("Horizontal.TScale", background=COLOR_SURFACE, troughcolor="#e8edf3")
        style.configure("Accent.Horizontal.TProgressbar", troughcolor="#edf1f6", background=COLOR_BLUE, bordercolor="#edf1f6")

    def _build_ui(self) -> None:
        root = ttk.Frame(self, padding=24)
        root.pack(fill=tk.BOTH, expand=True)

        header = ttk.Frame(root)
        header.pack(fill=tk.X, pady=(0, 16))

        title_area = ttk.Frame(header)
        title_area.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Label(title_area, text=APP_TITLE, style="Title.TLabel").pack(anchor=tk.W)
        ttk.Label(
            title_area,
            text="导入 PDF，选择压缩策略，输出仍保持 PDF 格式",
            foreground=COLOR_MUTED,
            background=COLOR_BG,
            font=(FONT_FAMILY, 10),
        ).pack(anchor=tk.W, pady=(5, 0))

        ttk.Button(header, text="导入PDF", command=self.open_pdf, style="Primary.TButton").pack(side=tk.RIGHT)

        main = ttk.Frame(root)
        main.pack(fill=tk.BOTH, expand=True)
        main.columnconfigure(0, weight=5)
        main.columnconfigure(1, weight=3)
        main.rowconfigure(0, weight=1)

        summary_panel = ttk.Frame(main, style="Panel.TFrame", padding=20)
        summary_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        summary_panel.columnconfigure(0, weight=1)
        summary_panel.rowconfigure(2, weight=1)

        summary_header = ttk.Frame(summary_panel, style="Panel.TFrame")
        summary_header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(summary_header, text="文件信息", style="Panel.TLabel", font=(FONT_FAMILY, 12, "bold")).pack(
            side=tk.LEFT
        )
        ttk.Label(summary_header, textvariable=self.info_text, style="Subtle.TLabel").pack(side=tk.RIGHT)

        self.drop_area = tk.Canvas(
            summary_panel,
            height=220,
            bg=COLOR_CANVAS,
            bd=0,
            highlightthickness=1,
            highlightbackground=COLOR_BORDER,
        )
        self.drop_area.grid(row=1, column=0, sticky="ew")
        self.drop_area.create_text(
            0,
            0,
            text="点击右上角“导入PDF”",
            fill=COLOR_MUTED,
            font=(FONT_FAMILY, 14),
            tags=("placeholder",),
        )

        details = ttk.Frame(summary_panel, style="Panel.TFrame")
        details.grid(row=2, column=0, sticky="nsew", pady=(16, 0))
        details.columnconfigure(0, weight=1)

        ttk.Label(details, text="压缩策略说明", style="Panel.TLabel", font=(FONT_FAMILY, 12, "bold")).grid(
            row=0, column=0, sticky="w"
        )
        self.strategy_text = tk.Text(
            details,
            height=11,
            wrap=tk.WORD,
            relief=tk.FLAT,
            bg=COLOR_SURFACE,
            fg="#344054",
            font=(FONT_FAMILY, 10),
            padx=0,
            pady=8,
        )
        self.strategy_text.grid(row=1, column=0, sticky="nsew")
        self.strategy_text.configure(state=tk.DISABLED)

        self.result_label = ttk.Label(summary_panel, textvariable=self.result_text, style="Info.TLabel", wraplength=650)
        self.result_label.grid(row=3, column=0, sticky="ew", pady=(12, 0))

        controls = ttk.Frame(main, style="Panel.TFrame", padding=18)
        controls.grid(row=0, column=1, sticky="nsew")
        controls.columnconfigure(0, weight=1)

        ttk.Label(controls, text="输出设置", style="Panel.TLabel", font=(FONT_FAMILY, 12, "bold")).grid(
            row=0, column=0, sticky="w"
        )

        self._add_preset_section(controls, row=1)
        self._add_quality_section(controls, row=2)
        self._add_dpi_section(controls, row=3)
        self._add_option_section(controls, row=4)
        self._add_path_section(controls, row=5)

        actions = ttk.Frame(controls, style="Panel.TFrame")
        actions.grid(row=6, column=0, sticky="ew", pady=(18, 0))
        actions.columnconfigure(0, weight=1)
        actions.columnconfigure(1, weight=1)

        ttk.Button(actions, text="重置设置", command=self.reset_settings).grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.compress_button = ttk.Button(actions, text="压缩PDF", command=self.compress_pdf, style="Primary.TButton")
        self.compress_button.grid(row=0, column=1, sticky="ew")

        self.progress_bar = ttk.Progressbar(controls, mode="indeterminate", style="Accent.Horizontal.TProgressbar")
        self.progress_bar.grid(row=7, column=0, sticky="ew", pady=(12, 0))
        self.progress_bar.grid_remove()

        status = ttk.Label(root, textvariable=self.status_text, style="Status.TLabel")
        status.pack(fill=tk.X, pady=(12, 0))

        self._center_placeholder()
        self._update_strategy_text()

    def _add_preset_section(self, parent: ttk.Frame, row: int) -> None:
        section = ttk.Frame(parent, style="Panel.TFrame")
        section.grid(row=row, column=0, sticky="ew", pady=(18, 0))
        section.columnconfigure(0, weight=1)

        ttk.Label(section, text="压缩方案", style="Panel.TLabel").grid(row=0, column=0, sticky="w")
        combo = ttk.Combobox(
            section,
            textvariable=self.compression_preset,
            values=list(COMPRESSION_PRESETS.keys()),
            state="readonly",
        )
        combo.grid(row=1, column=0, sticky="ew", pady=(7, 0))
        combo.bind("<<ComboboxSelected>>", lambda _event: self._on_preset_changed())
        self.preset_hint_label = ttk.Label(section, text="", style="Subtle.TLabel", wraplength=300)
        self.preset_hint_label.grid(row=2, column=0, sticky="w", pady=(7, 0))

    def _add_quality_section(self, parent: ttk.Frame, row: int) -> None:
        section = ttk.Frame(parent, style="Panel.TFrame")
        section.grid(row=row, column=0, sticky="ew", pady=(18, 0))
        section.columnconfigure(0, weight=1)

        label_row = ttk.Frame(section, style="Panel.TFrame")
        label_row.grid(row=0, column=0, sticky="ew")
        ttk.Label(label_row, text="图片压缩质量", style="Panel.TLabel").pack(side=tk.LEFT)
        self.quality_value_label = ttk.Label(label_row, text="82%", style="Subtle.TLabel")
        self.quality_value_label.pack(side=tk.RIGHT)

        self.quality_scale = ttk.Scale(
            section,
            from_=30,
            to=95,
            orient=tk.HORIZONTAL,
            variable=self.quality_percent,
            command=lambda _value: self._on_quality_changed(),
        )
        self.quality_scale.grid(row=1, column=0, sticky="ew", pady=(7, 0))
        ttk.Label(
            section,
            text="仅在启用图片重压缩时生效；数值越低，PDF 越小但图片损失越明显。",
            style="Subtle.TLabel",
            wraplength=300,
        ).grid(row=2, column=0, sticky="w", pady=(7, 0))

    def _add_dpi_section(self, parent: ttk.Frame, row: int) -> None:
        section = ttk.Frame(parent, style="Panel.TFrame")
        section.grid(row=row, column=0, sticky="ew", pady=(18, 0))
        section.columnconfigure(0, weight=1)
        section.columnconfigure(1, weight=1)

        ttk.Label(section, text="图片分辨率", style="Panel.TLabel").grid(row=0, column=0, sticky="w", columnspan=2)
        ttk.Label(section, text="超过DPI", style="Subtle.TLabel").grid(row=1, column=0, sticky="w", pady=(10, 3))
        ttk.Label(section, text="压到DPI", style="Subtle.TLabel").grid(row=1, column=1, sticky="w", pady=(10, 3), padx=(8, 0))

        threshold_entry = ttk.Entry(section, textvariable=self.dpi_threshold)
        target_entry = ttk.Entry(section, textvariable=self.dpi_target)
        threshold_entry.grid(row=2, column=0, sticky="ew", padx=(0, 8))
        target_entry.grid(row=2, column=1, sticky="ew", padx=(8, 0))
        ttk.Label(
            section,
            text="填 0 表示不按 DPI 重采样；目标 DPI 必须小于超过 DPI。",
            style="Subtle.TLabel",
            wraplength=300,
        ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(7, 0))

    def _add_option_section(self, parent: ttk.Frame, row: int) -> None:
        section = ttk.Frame(parent, style="Panel.TFrame")
        section.grid(row=row, column=0, sticky="ew", pady=(18, 0))

        ttk.Label(section, text="附加选项", style="Panel.TLabel").grid(row=0, column=0, sticky="w")
        self._add_check_option(section, "重压缩 PDF 内图片", self.rewrite_images, self._update_strategy_text, 1, (7, 0))
        self._add_check_option(section, "转为灰度", self.grayscale, self._update_strategy_text, 2, (5, 0))
        self._add_check_option(section, "移除元数据", self.remove_metadata, self._update_strategy_text, 3, (5, 0))
        self._add_check_option(section, "移除内嵌附件", self.remove_embedded_files, self._update_strategy_text, 4, (5, 0))
        self._add_check_option(section, "优化网络打开", self.linearize, self._update_strategy_text, 5, (5, 0))
        self._add_check_option(section, "压缩后变大则保留较小文件", self.keep_smaller, None, 6, (5, 0))

    def _add_check_option(
        self,
        parent: ttk.Frame,
        text: str,
        variable: tk.BooleanVar,
        command: Optional[object],
        row: int,
        pady: tuple,
    ) -> None:
        button = tk.Checkbutton(
            parent,
            text=text,
            variable=variable,
            command=command,
            indicatoron=False,
            selectcolor=COLOR_SURFACE,
            bg=COLOR_SURFACE,
            activebackground=COLOR_SURFACE,
            fg=COLOR_TEXT,
            activeforeground=COLOR_TEXT,
            font=(FONT_FAMILY, 10),
            anchor="w",
            bd=0,
            highlightthickness=0,
            padx=0,
            pady=0,
        )
        button.grid(row=row, column=0, sticky="w", pady=pady)
        variable.trace_add("write", lambda *_args, btn=button, var=variable, label=text: self._sync_check_icon(btn, var, label))
        self.option_checkbuttons.append((button, variable, text))
        self._sync_check_icon(button, variable, text)

    def _sync_check_icon(self, button: tk.Checkbutton, variable: tk.BooleanVar, text: str) -> None:
        icon = "✓" if variable.get() else "□"
        color = COLOR_GREEN if variable.get() else "#98a2b3"
        button.configure(text=f"{icon}  {text}", fg=color if variable.get() else COLOR_TEXT)

    def _add_path_section(self, parent: ttk.Frame, row: int) -> None:
        section = ttk.Frame(parent, style="Panel.TFrame")
        section.grid(row=row, column=0, sticky="ew", pady=(18, 0))
        section.columnconfigure(0, weight=1)

        ttk.Label(section, text="导出位置", style="Panel.TLabel").grid(row=0, column=0, sticky="w", columnspan=2)
        path_entry = ttk.Entry(section, textvariable=self.output_path)
        path_entry.grid(row=1, column=0, sticky="ew", pady=(7, 0), padx=(0, 8))
        ttk.Button(section, text="选择", command=self.choose_output_path).grid(row=1, column=1, sticky="e", pady=(7, 0))

    def _bind_events(self) -> None:
        self.drop_area.bind("<Configure>", lambda _event: self._center_placeholder())

    def _show_missing_dependency(self) -> None:
        messagebox.showwarning(
            "缺少依赖",
            "当前 Python 环境未安装 PyMuPDF。\n\n请在本项目目录运行：\npip install -r requirements.txt",
        )

    def open_pdf(self) -> None:
        if fitz is None:
            self._show_missing_dependency()
            return

        path = filedialog.askopenfilename(
            title="选择PDF",
            filetypes=[("PDF 文件", "*.pdf"), ("所有文件", "*.*")],
        )
        if not path:
            return

        pdf_path = Path(path)
        try:
            with fitz.open(pdf_path) as doc:
                encrypted = bool(doc.needs_pass)
                if encrypted:
                    raise RuntimeError("该 PDF 已加密或需要密码，当前工具无法直接压缩。")
                image_count = sum(len(doc.get_page_images(page_index, full=True)) for page_index in range(doc.page_count))
                state = PDFState(
                    path=pdf_path,
                    page_count=doc.page_count,
                    image_count=image_count,
                    encrypted=encrypted,
                    fast_web=bool(getattr(doc, "is_fast_webaccess", False)),
                )
        except Exception as exc:
            messagebox.showerror("导入失败", f"无法读取该 PDF：\n{exc}")
            return

        self.state_data = state
        self._set_default_output_path()
        self._update_info()
        self._center_placeholder(self._loaded_placeholder_text())
        self.result_text.set("")
        self.status_text.set("PDF 已导入，可以调整设置后压缩")
        self._flash_drop_border()

    def choose_output_path(self) -> None:
        if not self.state_data:
            messagebox.showinfo("请先导入PDF", "导出前需要先选择一个 PDF 文件。")
            return

        path = filedialog.asksaveasfilename(
            title="保存PDF",
            defaultextension=".pdf",
            initialfile=self._default_output_name(),
            filetypes=[("PDF 文件", "*.pdf"), ("所有文件", "*.*")],
        )
        if path:
            self.output_path.set(str(Path(path).with_suffix(".pdf")))

    def reset_settings(self) -> None:
        self.compression_preset.set("均衡推荐")
        self._on_preset_changed()
        if self.state_data:
            self._set_default_output_path()
        else:
            self.output_path.set("")
        self.result_text.set("")
        self.status_text.set("设置已重置")

    def compress_pdf(self) -> None:
        if fitz is None:
            self._show_missing_dependency()
            return
        if self.worker and self.worker.is_alive():
            return
        if not self.state_data:
            messagebox.showinfo("请先导入PDF", "压缩前需要先选择一个 PDF 文件。")
            return

        output_path_text = self.output_path.get().strip()
        if not output_path_text:
            self.choose_output_path()
            output_path_text = self.output_path.get().strip()
            if not output_path_text:
                return

        try:
            options = self._collect_options()
        except ValueError as exc:
            messagebox.showerror("设置无效", str(exc))
            return

        output_path = Path(output_path_text).with_suffix(".pdf")
        if output_path.resolve() == self.state_data.path.resolve():
            messagebox.showerror("导出位置无效", "输出文件不能覆盖原始 PDF，请选择新的文件名。")
            return

        self.compress_button.configure(state=tk.DISABLED)
        self.status_text.set("正在压缩 PDF，请稍候...")
        self.result_text.set("")
        self._set_busy(True)

        self.worker = threading.Thread(
            target=self._run_compression_worker,
            args=(self.state_data.path, output_path, options),
            daemon=True,
        )
        self.worker.start()

    def _run_compression_worker(self, input_path: Path, output_path: Path, options: CompressionOptions) -> None:
        try:
            result = compress_pdf_file(input_path, output_path, options)
        except Exception as exc:
            error_text = f"{exc}\n\n{traceback.format_exc(limit=3)}"
            self.after(0, lambda: self._finish_compression_error(error_text))
            return

        self.after(0, lambda: self._finish_compression_success(result))

    def _finish_compression_success(self, result: CompressionResult) -> None:
        self.compress_button.configure(state=tk.NORMAL)
        self._set_busy(False)
        ratio_text = self._file_ratio_text(result.input_size, result.output_size)
        kept_text = "\n压缩结果大于原文件，已按设置保留原文件内容。" if result.kept_original else ""
        notes_text = f"\n{result.notes}" if result.notes else ""
        self.result_text.set(
            f"已导出：{result.output_path}\n文件大小：{self._format_bytes(result.output_size)}{ratio_text}"
            f"{kept_text}{notes_text}"
        )
        self.status_text.set("压缩完成")
        self._flash_drop_border([COLOR_GREEN, "#8fd5b5", COLOR_BORDER])

    def _finish_compression_error(self, error_text: str) -> None:
        self.compress_button.configure(state=tk.NORMAL)
        self._set_busy(False)
        messagebox.showerror("压缩失败", error_text)
        self.status_text.set("压缩失败")

    def _collect_options(self) -> CompressionOptions:
        preset = COMPRESSION_PRESETS.get(self.compression_preset.get(), COMPRESSION_PRESETS["均衡推荐"])

        try:
            threshold = int(self.dpi_threshold.get().strip() or "0")
            target = int(self.dpi_target.get().strip() or "0")
        except ValueError as exc:
            raise ValueError("DPI 必须填写整数。") from exc

        if threshold < 0 or target < 0:
            raise ValueError("DPI 不能小于 0。")
        if threshold and target and target >= threshold:
            raise ValueError("目标 DPI 必须小于超过 DPI。")
        if self.rewrite_images.get() and self.quality_percent.get() <= 0:
            raise ValueError("启用图片重压缩时，图片质量必须大于 0。")

        return CompressionOptions(
            preset_name=self.compression_preset.get(),
            quality=int(self.quality_percent.get()),
            dpi_threshold=threshold,
            dpi_target=target,
            rewrite_images=bool(self.rewrite_images.get()),
            remove_metadata=bool(self.remove_metadata.get()),
            remove_embedded_files=bool(self.remove_embedded_files.get()),
            grayscale=bool(self.grayscale.get()),
            linearize=bool(self.linearize.get()),
            keep_smaller=bool(self.keep_smaller.get()),
            clean=bool(preset["clean"]),
            garbage=int(preset["garbage"]),
        )

    def _on_quality_changed(self) -> None:
        self.quality_value_label.configure(text=f"{self.quality_percent.get()}%")
        self._update_strategy_text()

    def _on_preset_changed(self) -> None:
        preset = COMPRESSION_PRESETS.get(self.compression_preset.get(), COMPRESSION_PRESETS["均衡推荐"])
        self.quality_percent.set(int(preset["quality"]) if int(preset["quality"]) > 0 else 82)
        self.dpi_threshold.set(str(preset["dpi_threshold"]))
        self.dpi_target.set(str(preset["dpi_target"]))
        self.rewrite_images.set(bool(preset["rewrite_images"]))
        self.remove_metadata.set(bool(preset["remove_metadata"]))
        self.remove_embedded_files.set(bool(preset["remove_embedded_files"]))
        self.grayscale.set(bool(preset["grayscale"]))
        self.preset_hint_label.configure(text=str(preset["hint"]))
        self.quality_value_label.configure(text=f"{self.quality_percent.get()}%")
        self._update_strategy_text()

    def _update_strategy_text(self) -> None:
        lines = [
            "策略工作方式：",
            "- 工具会生成多个压缩候选，并自动选择体积最小且可正常打开的 PDF。",
            "- 基础候选使用 PyMuPDF 重新保存 PDF，执行对象清理、重复对象合并和流压缩。",
            "- 如果本机安装了 qpdf，会额外执行对象流生成、flate 复压和可减小图片的优化。",
            "- 如果本机安装了 Ghostscript，会额外生成 pdfwrite 重采样候选，常对扫描件和图片型 PDF 更有效。",
            "- 启用图片重压缩后，会按质量和 DPI 参数处理 PDF 内部图片，文字和矢量内容仍保留为 PDF 内容。",
            "- 转为灰度会影响页面上的图片、文字和矢量图形，适合扫描件或黑白资料。",
            "- 移除元数据可减少作者、软件、创建时间等信息；移除内嵌附件会删除 PDF 中打包的附件。",
            "- 优化网络打开会生成线性化 PDF，便于网页按页加载，但不一定让文件更小。",
        ]
        if not self.rewrite_images.get():
            lines.append("")
            lines.append("当前未启用图片重压缩，因此质量和 DPI 参数不会改变 PDF 内图片。")

        self.strategy_text.configure(state=tk.NORMAL)
        self.strategy_text.delete("1.0", tk.END)
        self.strategy_text.insert("1.0", "\n".join(lines))
        self.strategy_text.configure(state=tk.DISABLED)

    def _set_default_output_path(self) -> None:
        if not self.state_data:
            return
        self.output_path.set(str(self.state_data.path.with_name(self._default_output_name())))

    def _default_output_name(self) -> str:
        if not self.state_data:
            return "compressed.pdf"
        return f"{self.state_data.path.stem}_compressed.pdf"

    def _update_info(self) -> None:
        if not self.state_data:
            self.info_text.set("未导入 PDF")
            return
        file_size = self._format_bytes(self.state_data.path.stat().st_size) if self.state_data.path.exists() else "未知"
        fast_text = "已线性化" if self.state_data.fast_web else "未线性化"
        self.info_text.set(f"{self.state_data.page_count} 页 · {self.state_data.image_count} 张图片 · {file_size} · {fast_text}")

    def _loaded_placeholder_text(self) -> str:
        if not self.state_data:
            return "点击右上角“导入PDF”"
        file_size = self._format_bytes(self.state_data.path.stat().st_size) if self.state_data.path.exists() else "未知"
        return (
            f"{self.state_data.path.name}\n\n"
            f"页数：{self.state_data.page_count} 页\n"
            f"图片：{self.state_data.image_count} 张\n"
            f"大小：{file_size}\n\n"
            "设置压缩方案后点击“压缩PDF”"
        )

    def _center_placeholder(self, text: str = "") -> None:
        self.drop_area.delete("placeholder")
        width = max(1, self.drop_area.winfo_width())
        height = max(1, self.drop_area.winfo_height())
        self.drop_area.create_text(
            width // 2,
            max(34, height // 2),
            text=text or (self._loaded_placeholder_text() if self.state_data else "点击右上角“导入PDF”"),
            fill=COLOR_MUTED,
            font=(FONT_FAMILY, 12),
            justify=tk.CENTER,
            width=max(220, width - 44),
            tags=("placeholder",),
        )

    def _set_busy(self, busy: bool) -> None:
        if busy:
            self.progress_bar.grid()
            self.progress_bar.start(12)
            return
        self.progress_bar.stop()
        self.progress_bar.grid_remove()

    def _flash_drop_border(self, colors: Optional[list[str]] = None, step: int = 0) -> None:
        sequence = colors or [COLOR_BLUE, "#76b7ff", COLOR_BORDER]
        if step >= len(sequence):
            self.drop_area.configure(highlightbackground=COLOR_BORDER)
            return
        self.drop_area.configure(highlightbackground=sequence[step])
        self.after(90, lambda: self._flash_drop_border(sequence, step + 1))

    def _file_ratio_text(self, input_size: int, output_size: int) -> str:
        if input_size <= 0:
            return ""
        change = (output_size - input_size) / input_size * 100
        if change <= 0:
            return f"，比原文件小 {abs(change):.1f}%"
        return f"，比原文件大 {change:.1f}%"

    def _format_bytes(self, size: int) -> str:
        units = ["B", "KB", "MB", "GB"]
        value = float(size)
        for unit in units:
            if value < 1024 or unit == units[-1]:
                return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} {unit}"
            value /= 1024
        return f"{size} B"


def compress_pdf_file(input_path: Path, output_path: Path, options: CompressionOptions) -> CompressionResult:
    if fitz is None:
        raise RuntimeError("缺少 PyMuPDF，请先运行 pip install -r requirements.txt")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    input_size = input_path.stat().st_size
    candidates: List[CompressionCandidate] = []
    skipped_notes: List[str] = []

    with tempfile.TemporaryDirectory(prefix=f"{output_path.stem}_compress_", dir=str(output_path.parent)) as temp_dir_text:
        temp_dir = Path(temp_dir_text)

        pymupdf_path = temp_dir / "01_pymupdf.pdf"
        pymupdf_notes = _compress_with_pymupdf(input_path, pymupdf_path, options)
        candidates.append(CompressionCandidate(pymupdf_path, "PyMuPDF", pymupdf_notes))

        qpdf_path = temp_dir / "02_qpdf.pdf"
        qpdf_note = _optimize_with_qpdf(pymupdf_path, qpdf_path, options)
        if qpdf_note and _is_valid_pdf(qpdf_path):
            candidates.append(CompressionCandidate(qpdf_path, "qpdf", qpdf_note))
        elif qpdf_note:
            skipped_notes.append(qpdf_note)

        ghostscript_path = temp_dir / "03_ghostscript.pdf"
        ghostscript_note = _compress_with_ghostscript(input_path, ghostscript_path, options)
        if ghostscript_note and _is_valid_pdf(ghostscript_path):
            candidates.append(CompressionCandidate(ghostscript_path, "Ghostscript", ghostscript_note))
            gs_qpdf_path = temp_dir / "04_ghostscript_qpdf.pdf"
            gs_qpdf_note = _optimize_with_qpdf(ghostscript_path, gs_qpdf_path, options)
            if gs_qpdf_note and _is_valid_pdf(gs_qpdf_path):
                candidates.append(CompressionCandidate(gs_qpdf_path, "Ghostscript + qpdf", gs_qpdf_note))
        elif ghostscript_note:
            skipped_notes.append(ghostscript_note)

        valid_candidates = [candidate for candidate in candidates if _is_valid_pdf(candidate.path)]
        if not valid_candidates:
            raise RuntimeError("没有生成可用的压缩结果。")

        best = min(valid_candidates, key=lambda candidate: candidate.path.stat().st_size)
        best_size = best.path.stat().st_size
        kept_original = False
        if options.keep_smaller and best_size >= input_size:
            shutil.copy2(input_path, output_path)
            output_size = output_path.stat().st_size
            kept_original = True
        else:
            if output_path.exists():
                output_path.unlink()
            shutil.copy2(best.path, output_path)
            output_size = output_path.stat().st_size

        candidate_summary = _candidate_summary(valid_candidates, best, skipped_notes)
        notes = f"{best.notes} {candidate_summary}".strip()

    return CompressionResult(
        output_path=output_path,
        input_size=input_size,
        output_size=output_size,
        kept_original=kept_original,
        notes=notes,
    )


def _scrub_document(doc: object, options: CompressionOptions) -> None:
    scrub_kwargs = {
        "attached_files": options.remove_embedded_files,
        "clean_pages": False,
        "embedded_files": options.remove_embedded_files,
        "hidden_text": False,
        "javascript": True,
        "metadata": options.remove_metadata,
        "redactions": True,
        "redact_images": 0,
        "remove_links": False,
        "reset_fields": False,
        "reset_responses": False,
        "thumbnails": True,
        "xml_metadata": options.remove_metadata,
    }
    doc.scrub(**_supported_kwargs(doc.scrub, scrub_kwargs))


def _compress_with_pymupdf(input_path: Path, output_path: Path, options: CompressionOptions) -> str:
    notes = []
    with fitz.open(input_path) as doc:
        if doc.needs_pass:
            raise RuntimeError("该 PDF 已加密或需要密码，当前工具无法直接压缩。")

        if options.remove_metadata or options.remove_embedded_files:
            _scrub_document(doc, options)
            if options.remove_metadata:
                notes.append("已移除元数据。")
            if options.remove_embedded_files:
                notes.append("已移除内嵌附件。")

        if options.rewrite_images:
            if not hasattr(doc, "rewrite_images"):
                notes.append("当前 PyMuPDF 版本不支持图片重压缩，已跳过图片策略。")
            else:
                dpi_threshold = options.dpi_threshold or None
                dpi_target = options.dpi_target if dpi_threshold else 0
                rewrite_kwargs = {
                    "dpi_threshold": dpi_threshold,
                    "dpi_target": dpi_target,
                    "quality": options.quality,
                    "lossy": True,
                    "lossless": True,
                    "bitonal": True,
                    "color": True,
                    "gray": True,
                    "set_to_gray": options.grayscale,
                }
                doc.rewrite_images(**_supported_kwargs(doc.rewrite_images, rewrite_kwargs))
                detail = f"已按质量 {options.quality}% 重压缩图片"
                if dpi_threshold and dpi_target:
                    detail += f"，超过 {dpi_threshold} DPI 的图片降到 {dpi_target} DPI"
                if options.grayscale:
                    detail += "，并转为灰度"
                notes.append(detail + "。")
        elif options.grayscale:
            if hasattr(doc, "recolor"):
                doc.recolor()
                notes.append("已将页面转为灰度。")
            else:
                notes.append("当前 PyMuPDF 版本不支持灰度转换，已跳过该选项。")

        if hasattr(doc, "subset_fonts"):
            try:
                doc.subset_fonts()
                notes.append("已尝试子集化字体。")
            except Exception:
                notes.append("字体子集化未完成，已继续保存。")

        save_kwargs = {
            "garbage": options.garbage,
            "clean": options.clean,
            "deflate": True,
            "deflate_images": True,
            "deflate_fonts": True,
            "linear": options.linearize,
            "pretty": False,
            "no_new_id": True,
            "encryption": fitz.PDF_ENCRYPT_KEEP,
            "compression_effort": 100,
        }
        if not options.linearize:
            save_kwargs["use_objstms"] = 1

        doc.save(str(output_path), **_supported_kwargs(doc.save, save_kwargs))

    return "PyMuPDF 已完成对象清理、流压缩、字体处理和图片策略。 " + " ".join(notes)


def _optimize_with_qpdf(input_path: Path, output_path: Path, options: CompressionOptions) -> str:
    qpdf = shutil.which("qpdf")
    if not qpdf:
        return "未检测到 qpdf，已跳过 qpdf 结构优化。"

    command = [
        qpdf,
        "--compress-streams=y",
        "--decode-level=generalized",
        "--recompress-flate",
        "--compression-level=9",
        "--object-streams=generate",
    ]
    if options.rewrite_images:
        command.extend(["--optimize-images", f"--jpeg-quality={max(30, min(95, options.quality))}"])
    command.extend([str(input_path), str(output_path)])

    try:
        _run_external(command)
    except RuntimeError as exc:
        return f"qpdf 优化失败，已跳过：{exc}"
    return "qpdf 已执行流复压、对象流生成和可减小图片的安全优化。"


def _compress_with_ghostscript(input_path: Path, output_path: Path, options: CompressionOptions) -> str:
    ghostscript = _find_ghostscript()
    if not ghostscript:
        return "未检测到 Ghostscript，已跳过 Ghostscript pdfwrite 重采样。"
    if not options.rewrite_images and not options.grayscale:
        return "当前设置未启用有损图片策略，已跳过 Ghostscript。"

    dpi = options.dpi_target or options.dpi_threshold or 150
    quality = max(30, min(95, options.quality))
    command = [
        ghostscript,
        "-sDEVICE=pdfwrite",
        "-dCompatibilityLevel=1.7",
        "-dNOPAUSE",
        "-dQUIET",
        "-dBATCH",
        "-dDetectDuplicateImages=true",
        "-dCompressFonts=true",
        "-dSubsetFonts=true",
        "-dDownsampleColorImages=true",
        "-dDownsampleGrayImages=true",
        "-dDownsampleMonoImages=true",
        "-dColorImageDownsampleType=/Bicubic",
        "-dGrayImageDownsampleType=/Bicubic",
        f"-dColorImageResolution={dpi}",
        f"-dGrayImageResolution={dpi}",
        f"-dMonoImageResolution={max(72, min(200, dpi))}",
        f"-dJPEGQ={quality}",
        f"-sOutputFile={output_path}",
    ]
    if options.grayscale:
        command.extend(["-sColorConversionStrategy=Gray", "-dProcessColorModel=/DeviceGray"])
    command.append(str(input_path))

    try:
        _run_external(command)
    except RuntimeError as exc:
        return f"Ghostscript 压缩失败，已跳过：{exc}"
    return f"Ghostscript 已按 {dpi} DPI / JPEGQ {quality} 生成重采样候选。"


def _find_ghostscript() -> Optional[str]:
    for name in ("gswin64c", "gswin32c", "gs"):
        path = shutil.which(name)
        if path:
            return path
    return None


def _run_external(command: List[str]) -> None:
    result = subprocess.run(command, capture_output=True, text=True, timeout=600, check=False)
    if result.returncode != 0:
        message = (result.stderr or result.stdout or "外部工具返回错误").strip()
        raise RuntimeError(message[:500])


def _is_valid_pdf(path: Path) -> bool:
    if not path.exists() or path.stat().st_size <= 0:
        return False
    try:
        with fitz.open(path) as doc:
            return doc.page_count > 0 and not doc.needs_pass
    except Exception:
        return False


def _candidate_summary(
    candidates: List[CompressionCandidate],
    best: CompressionCandidate,
    skipped_notes: List[str],
) -> str:
    parts = [f"已比较 {len(candidates)} 个有效候选，采用 {best.engine} 结果。"]
    parts.extend(note for note in skipped_notes if note)
    return " ".join(parts)


def _supported_kwargs(function: object, kwargs: Dict[str, object]) -> Dict[str, object]:
    try:
        parameters = inspect.signature(function).parameters
    except (TypeError, ValueError):
        return kwargs
    return {key: value for key, value in kwargs.items() if key in parameters}


def main() -> None:
    enable_high_dpi_awareness()
    app = PDFCompressorApp()
    app.mainloop()


if __name__ == "__main__":
    main()
