from __future__ import annotations

import ctypes
import queue
import sys
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

try:
    import fitz  # PyMuPDF
except ImportError:
    fitz = None


APP_TITLE = "PDF整合-裁剪工具"
DEFAULT_WINDOW_SIZE = "1220x780"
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
COLOR_RED = "#ff3b30"
GRID_BACKGROUND = COLOR_CANVAS
CARD_WIDTH = 202
CARD_HEIGHT = 330
CARD_GAP_X = 14
CARD_GAP_Y = 14
GRID_PADDING = 12
REMOVE_ZONE_HEIGHT = 220
PREVIEW_WIDTH = 176
PREVIEW_HEIGHT = 226
SPLIT_HOVER_PADDING = 10
SPLIT_CLICK_PADDING = 4


@dataclass
class PageItem:
    source_path: Path
    page_index: int
    excluded: bool = False

    @property
    def label(self) -> str:
        return f"第 {self.page_index + 1} 页"


@dataclass
class PDFItem:
    path: Path
    page_count: int
    encrypted: bool
    excluded: bool = False
    pages: List[PageItem] = field(default_factory=list)
    display_name: Optional[str] = None
    split_positions: set[int] = field(default_factory=set)
    split_committed: bool = False

    @property
    def active_page_count(self) -> int:
        if self.excluded:
            return 0
        return sum(1 for page in self.pages if not page.excluded)

    @property
    def name(self) -> str:
        return self.display_name or self.path.name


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


class PDFMergeCropApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(APP_TITLE)
        self.geometry(DEFAULT_WINDOW_SIZE)
        self.minsize(1120, 720)
        self._configure_tk_scaling()
        self.configure(bg=COLOR_BG)

        self.pdfs: List[PDFItem] = []
        self.current_pdf_index: Optional[int] = None
        self.thumbnail_cache: Dict[Tuple[str, int], tk.PhotoImage] = {}
        self.thumbnail_pending: set[Tuple[str, int]] = set()
        self.thumbnail_canvases: Dict[Tuple[str, int], List[tk.Canvas]] = {}
        self.thumbnail_results: queue.Queue[Tuple[int, Tuple[str, int], Optional[bytes]]] = queue.Queue()
        self.thumbnail_generation = 0
        self.thumbnail_executor = ThreadPoolExecutor(max_workers=2)
        self.photo_refs: List[tk.PhotoImage] = []
        self.card_widgets: List[tk.Widget] = []
        self.worker: Optional[threading.Thread] = None

        self.tool_mode = tk.StringVar(value="sort")
        self.output_path = tk.StringVar(value="")
        self.status_text = tk.StringVar(value="请选择 PDF 文件开始处理")
        self.info_text = tk.StringVar(value="未导入 PDF")
        self.result_text = tk.StringVar(value="")
        self.view_text = tk.StringVar(value="文件列表")
        self.summary_text = tk.StringVar(value="")
        self.filter_button_text = tk.StringVar(value="筛选")

        self._drag_start_index: Optional[int] = None
        self._drag_start_xy: Tuple[int, int] = (0, 0)
        self._drag_active = False
        self._drag_target_index: Optional[int] = None
        self._drag_source_card: Optional[tk.Widget] = None
        self._drag_ghost: Optional[tk.Toplevel] = None
        self._drag_ghost_photo: Optional[tk.PhotoImage] = None
        self._drag_placeholder: Optional[tk.Frame] = None
        self.remove_zone_canvas: Optional[tk.Canvas] = None
        self.split_hover_position: Optional[int] = None
        self.split_hover_line: Optional[tk.Frame] = None
        self.split_line_widgets: Dict[int, tk.Frame] = {}

        self._configure_styles()
        self._build_ui()
        self._bind_events()
        self._refresh_grid()
        self._update_summary()
        self.after(80, self._process_thumbnail_results)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        if fitz is None:
            self.after(300, self._show_missing_dependency)

    def _on_close(self) -> None:
        self.thumbnail_generation += 1
        self.thumbnail_pending.clear()
        self.thumbnail_executor.shutdown(wait=False, cancel_futures=True)
        self.destroy()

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
        style.configure("Tool.TRadiobutton", background=COLOR_SURFACE, foreground=COLOR_TEXT, font=(FONT_FAMILY, 10))
        style.configure("TEntry", padding=(9, 7), fieldbackground="#fbfbfd")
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
            text="整理多个 PDF 的文件顺序和页面顺序，剔除不需要的文件或页面后导出",
            foreground=COLOR_MUTED,
            background=COLOR_BG,
            font=(FONT_FAMILY, 10),
        ).pack(anchor=tk.W, pady=(5, 0))

        ttk.Button(header, text="导入PDF", command=self.open_pdfs, style="Primary.TButton").pack(side=tk.RIGHT)

        self.main = ttk.Frame(root)
        self.main.pack(fill=tk.BOTH, expand=True)
        self.main.columnconfigure(0, weight=6)
        self.main.columnconfigure(1, weight=3)
        self.main.rowconfigure(0, weight=1)

        self.workspace = ttk.Frame(self.main, style="Panel.TFrame", padding=18)
        self.workspace.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        self.workspace.rowconfigure(1, weight=1)
        self.workspace.columnconfigure(0, weight=1)

        workspace_header = ttk.Frame(self.workspace, style="Panel.TFrame")
        workspace_header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(workspace_header, textvariable=self.view_text, style="Panel.TLabel", font=(FONT_FAMILY, 12, "bold")).pack(
            side=tk.LEFT
        )

        self.header_actions = ttk.Frame(workspace_header, style="Panel.TFrame")
        self.header_actions.pack(side=tk.RIGHT)

        ttk.Label(self.header_actions, textvariable=self.info_text, style="Subtle.TLabel").pack(side=tk.LEFT, padx=(0, 14))
        self.filter_button = ttk.Button(self.header_actions, textvariable=self.filter_button_text, command=self.toggle_filter_mode)
        self.filter_button.pack(side=tk.LEFT, padx=(0, 8))
        self.split_button = ttk.Button(self.header_actions, text="拆分", command=self.commit_split_state)
        self.split_button.pack(side=tk.LEFT, padx=(0, 8))
        self.clear_split_button = ttk.Button(self.header_actions, text="清除拆分状态", command=self.clear_split_state)
        self.clear_split_button.pack(side=tk.LEFT, padx=(0, 8))
        self.split_button.pack_forget()
        self.clear_split_button.pack_forget()
        self.preview_back_button = ttk.Button(self.header_actions, text="后退", command=self.back_to_files)
        self.preview_back_button.pack(side=tk.LEFT, padx=(0, 8))
        self.preview_back_button.configure(state=tk.DISABLED)
        self.preview_export_button = ttk.Button(
            self.header_actions,
            text="确定",
            command=self.confirm_preview,
            style="Primary.TButton",
        )
        self.preview_export_button.pack(side=tk.LEFT)
        self.header_actions.pack_forget()

        grid_shell = ttk.Frame(self.workspace, style="Panel.TFrame")
        grid_shell.grid(row=1, column=0, sticky="nsew")
        grid_shell.rowconfigure(0, weight=1)
        grid_shell.columnconfigure(0, weight=1)

        self.grid_canvas = tk.Canvas(
            grid_shell,
            bg=GRID_BACKGROUND,
            bd=0,
            highlightthickness=1,
            highlightbackground=COLOR_BORDER,
        )
        self.grid_canvas.grid(row=0, column=0, sticky="nsew")

        scrollbar = ttk.Scrollbar(grid_shell, orient=tk.VERTICAL, command=self.grid_canvas.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.grid_canvas.configure(yscrollcommand=scrollbar.set)

        self.grid_frame = tk.Frame(self.grid_canvas, bg=GRID_BACKGROUND, padx=GRID_PADDING, pady=GRID_PADDING)
        self.grid_window = self.grid_canvas.create_window((0, 0), window=self.grid_frame, anchor=tk.NW)

        self.result_label = ttk.Label(self.workspace, textvariable=self.result_text, style="Info.TLabel", wraplength=720)
        self.result_label.grid(row=2, column=0, sticky="ew", pady=(12, 0))

        self.controls = ttk.Frame(self.main, style="Panel.TFrame", padding=18)
        self.controls.grid(row=0, column=1, sticky="nsew")
        self.controls.columnconfigure(0, weight=1)
        self.controls.rowconfigure(3, weight=1)
        self.controls.rowconfigure(5, weight=1)

        ttk.Label(self.controls, text="操作", style="Panel.TLabel", font=(FONT_FAMILY, 12, "bold")).grid(
            row=0, column=0, sticky="w"
        )

        self._add_output_section(self.controls, row=1)

        ttk.Label(self.controls, textvariable=self.summary_text, style="Info.TLabel", wraplength=310, justify=tk.LEFT).grid(
            row=2, column=0, sticky="ew", pady=(24, 0)
        )

        self._add_remove_zone_section(self.controls, row=4)
        self._add_action_section(self.controls, row=5)
        self._add_export_section(self.controls, row=6)

        self.progress_bar = ttk.Progressbar(self.controls, mode="indeterminate", style="Accent.Horizontal.TProgressbar")
        self.progress_bar.grid(row=7, column=0, sticky="ew", pady=(12, 0))
        self.progress_bar.grid_remove()

        status = ttk.Label(root, textvariable=self.status_text, style="Status.TLabel")
        status.pack(fill=tk.X, pady=(12, 0))

    def _add_output_section(self, parent: ttk.Frame, row: int) -> None:
        section = ttk.Frame(parent, style="Panel.TFrame")
        section.grid(row=row, column=0, sticky="ew", pady=(18, 0))
        section.columnconfigure(0, weight=1)

        ttk.Label(section, text="导出位置", style="Panel.TLabel").grid(row=0, column=0, sticky="w", columnspan=2)
        path_entry = ttk.Entry(section, textvariable=self.output_path)
        path_entry.grid(row=1, column=0, sticky="ew", pady=(7, 0), padx=(0, 8))
        ttk.Button(section, text="选择", command=self.choose_output_path).grid(row=1, column=1, sticky="e", pady=(7, 0))

    def _add_action_section(self, parent: ttk.Frame, row: int) -> None:
        section = ttk.Frame(parent, style="Panel.TFrame")
        section.grid(row=row, column=0, sticky="ew", pady=(18, 0))
        section.columnconfigure(0, weight=1)
        section.columnconfigure(1, weight=1)

        ttk.Button(section, text="清除裁剪", command=self.clear_exclusions).grid(row=0, column=0, sticky="ew", padx=(0, 8))
        ttk.Button(section, text="清空列表", command=self.clear_all).grid(row=0, column=1, sticky="ew")

    def _add_remove_zone_section(self, parent: ttk.Frame, row: int) -> None:
        section = ttk.Frame(parent, style="Panel.TFrame")
        section.grid(row=row, column=0, sticky="ew")
        section.columnconfigure(0, weight=1)

        self.remove_zone_canvas = tk.Canvas(
            section,
            height=REMOVE_ZONE_HEIGHT,
            bg=COLOR_SURFACE,
            bd=0,
            highlightthickness=0,
        )
        self.remove_zone_canvas.grid(row=0, column=0, sticky="ew")
        self.remove_zone_canvas.bind("<Configure>", lambda _event: self._draw_remove_zone())
        self._draw_remove_zone()

    def _add_export_section(self, parent: ttk.Frame, row: int) -> None:
        section = ttk.Frame(parent, style="Panel.TFrame")
        section.grid(row=row, column=0, sticky="ew")
        section.columnconfigure(0, weight=1)

        self.export_button = ttk.Button(section, text="导出PDF", command=self.export_pdf, style="Primary.TButton")
        self.export_button.grid(row=0, column=0, sticky="ew")

    def _bind_events(self) -> None:
        self.grid_frame.bind("<Configure>", lambda _event: self._sync_scroll_region())
        self.grid_frame.bind("<Motion>", self._on_split_motion)
        self.grid_frame.bind("<Leave>", self._on_split_leave)
        self.grid_frame.bind("<ButtonPress-1>", self._on_split_click)
        self.grid_canvas.bind("<Configure>", self._on_canvas_configure)
        self.grid_canvas.bind_all("<MouseWheel>", self._on_mouse_wheel)

    def _show_missing_dependency(self) -> None:
        messagebox.showwarning(
            "缺少依赖",
            "当前 Python 环境未安装 PyMuPDF。\n\n请在本项目目录运行：\npip install -r requirements.txt",
        )

    def open_pdfs(self) -> None:
        if fitz is None:
            self._show_missing_dependency()
            return

        paths = filedialog.askopenfilenames(
            title="选择PDF",
            filetypes=[("PDF 文件", "*.pdf"), ("所有文件", "*.*")],
        )
        if not paths:
            return

        added = 0
        errors = []
        existing = {item.path.resolve() for item in self.pdfs if item.path.exists()}

        for path_text in paths:
            path = Path(path_text)
            try:
                resolved = path.resolve()
                if resolved in existing:
                    continue
                item = self._load_pdf_item(path)
                self.pdfs.append(item)
                existing.add(resolved)
                added += 1
            except Exception as exc:
                errors.append(f"{path.name}: {exc}")

        if added and not self.output_path.get().strip():
            self._set_default_output_path()

        self.current_pdf_index = None
        self.tool_mode.set("sort")
        self._sync_filter_button_text()
        self._refresh_grid()
        self._update_summary()
        self.status_text.set(f"已导入 {added} 个 PDF" if added else "没有新增 PDF")

        if errors:
            messagebox.showwarning("部分文件未导入", "\n".join(errors[:8]))

    def _load_pdf_item(self, path: Path) -> PDFItem:
        with fitz.open(path) as doc:
            encrypted = bool(doc.needs_pass)
            if encrypted:
                raise RuntimeError("该 PDF 已加密或需要密码。")
            pages = [PageItem(source_path=path, page_index=index) for index in range(doc.page_count)]
            return PDFItem(path=path, page_count=doc.page_count, encrypted=encrypted, pages=pages)

    def choose_output_path(self) -> None:
        initial_file = self._default_output_name()
        path = filedialog.asksaveasfilename(
            title="保存PDF",
            defaultextension=".pdf",
            initialfile=initial_file,
            filetypes=[("PDF 文件", "*.pdf"), ("所有文件", "*.*")],
        )
        if path:
            self.output_path.set(str(Path(path).with_suffix(".pdf")))

    def back_to_files(self) -> None:
        self.current_pdf_index = None
        self.tool_mode.set("sort")
        self._sync_filter_button_text()
        self._refresh_grid()
        self._update_summary()
        self.status_text.set("已返回文件列表")

    def clear_exclusions(self) -> None:
        for pdf in self.pdfs:
            pdf.excluded = False
            for page in pdf.pages:
                page.excluded = False
        self._refresh_grid()
        self._update_summary()
        self.status_text.set("已清除裁剪标记")

    def clear_all(self) -> None:
        if not self.pdfs:
            return
        if not messagebox.askyesno("清空列表", "确定要移除当前列表中的所有 PDF 吗？"):
            return
        self.pdfs.clear()
        self.current_pdf_index = None
        self.tool_mode.set("sort")
        self._sync_filter_button_text()
        self.thumbnail_cache.clear()
        self.output_path.set("")
        self.result_text.set("")
        self._refresh_grid()
        self._update_summary()
        self.status_text.set("列表已清空")

    def toggle_filter_mode(self) -> None:
        if self.tool_mode.get() == "crop":
            self.tool_mode.set("sort")
            self._sync_filter_button_text()
            self.status_text.set("已切换到排序模式")
        else:
            self.tool_mode.set("crop")
            self._sync_filter_button_text()
            self.status_text.set("已进入筛选模式")
        self._refresh_grid()

    def export_pdf(self) -> None:
        if fitz is None:
            self._show_missing_dependency()
            return
        if self.worker and self.worker.is_alive():
            return
        if not self.pdfs:
            messagebox.showinfo("请先导入PDF", "导出前需要先选择 PDF 文件。")
            return

        output_path_text = self.output_path.get().strip()
        if not output_path_text:
            self.choose_output_path()
            output_path_text = self.output_path.get().strip()
            if not output_path_text:
                return

        output_path = Path(output_path_text).with_suffix(".pdf")
        try:
            source_paths = [item.path.resolve() for item in self.pdfs if item.path.exists()]
            if output_path.resolve() in source_paths:
                messagebox.showerror("导出位置无效", "输出文件不能覆盖原始 PDF，请选择新的文件名。")
                return
        except OSError:
            pass

        export_plan = self._build_export_plan()
        if not export_plan:
            messagebox.showinfo("没有可导出的页面", "所有文件或页面都已被裁剪。")
            return

        self._set_export_buttons_state(tk.DISABLED)
        self.result_text.set("")
        self.status_text.set("正在导出 PDF，请稍候...")
        self._set_busy(True)

        self.worker = threading.Thread(target=self._run_export_worker, args=(export_plan, output_path), daemon=True)
        self.worker.start()

    def _run_export_worker(self, export_plan: List[Tuple[Path, int]], output_path: Path) -> None:
        try:
            result = merge_pdf_pages(export_plan, output_path)
        except Exception as exc:
            error_text = f"{exc}\n\n{traceback.format_exc(limit=3)}"
            self.after(0, lambda: self._finish_export_error(error_text))
            return

        self.after(0, lambda: self._finish_export_success(result))

    def _finish_export_success(self, result: Tuple[Path, int, int]) -> None:
        output_path, page_count, output_size = result
        self._set_export_buttons_state(tk.NORMAL)
        self._set_busy(False)
        self.result_text.set(f"已导出：{output_path}\n共 {page_count} 页，文件大小：{self._format_bytes(output_size)}")
        self.status_text.set("导出完成")
        self._flash_grid_border([COLOR_GREEN, "#8fd5b5", COLOR_BORDER])

    def _finish_export_error(self, error_text: str) -> None:
        self._set_export_buttons_state(tk.NORMAL)
        self._set_busy(False)
        messagebox.showerror("导出失败", error_text)
        self.status_text.set("导出失败")

    def _set_export_buttons_state(self, state: str) -> None:
        self.export_button.configure(state=state)
        self.preview_export_button.configure(state=state)

    def _set_busy(self, busy: bool) -> None:
        if busy:
            self.progress_bar.grid()
            self.progress_bar.start(12)
            return
        self.progress_bar.stop()
        self.progress_bar.grid_remove()

    def _flash_grid_border(self, colors: Optional[list[str]] = None, step: int = 0) -> None:
        sequence = colors or [COLOR_BLUE, "#76b7ff", COLOR_BORDER]
        if step >= len(sequence):
            self.grid_canvas.configure(highlightbackground=COLOR_BORDER)
            return
        self.grid_canvas.configure(highlightbackground=sequence[step])
        self.after(90, lambda: self._flash_grid_border(sequence, step + 1))

    def _build_export_plan(self) -> List[Tuple[Path, int]]:
        export_plan: List[Tuple[Path, int]] = []
        for pdf in self.pdfs:
            if pdf.excluded:
                continue
            for page in pdf.pages:
                if not page.excluded:
                    export_plan.append((page.source_path, page.page_index))
        return export_plan

    def _sync_filter_button_text(self) -> None:
        self.filter_button_text.set("退出筛选" if self.tool_mode.get() == "crop" else "筛选")

    def _on_canvas_configure(self, event: tk.Event) -> None:
        self.grid_canvas.itemconfigure(self.grid_window, width=event.width)
        if not self.card_widgets and self.grid_frame.winfo_children():
            width = max(1, event.width - GRID_PADDING * 2)
            self.grid_frame.winfo_children()[0].configure(width=width)
        self.after_idle(self._layout_cards)

    def _draw_remove_zone(self) -> None:
        if self.remove_zone_canvas is None:
            return

        canvas = self.remove_zone_canvas
        canvas.delete("all")
        width = max(1, canvas.winfo_width())
        height = max(1, canvas.winfo_height())
        margin = 8
        canvas.create_rectangle(
            margin,
            margin,
            width - margin,
            height - margin,
            fill="#fbfbfd",
            outline="#b8c1ce",
            width=2,
            dash=(7, 5),
        )
        canvas.create_oval(
            width // 2 - 22,
            height // 2 - 58,
            width // 2 + 22,
            height // 2 - 14,
            fill="#eef6ff",
            outline="#c7ddff",
        )
        canvas.create_text(
            width // 2,
            height // 2 - 36,
            text="×",
            fill=COLOR_BLUE,
            font=(FONT_FAMILY, 18, "bold"),
        )
        canvas.create_text(
            width // 2,
            height // 2 + 4,
            text="移除区域",
            fill=COLOR_TEXT,
            font=(FONT_FAMILY, 12, "bold"),
        )
        canvas.create_text(
            width // 2,
            height // 2 + 30,
            text="将文件拖到这里移除",
            fill=COLOR_MUTED,
            font=(FONT_FAMILY, 9),
        )

    def _sync_scroll_region(self) -> None:
        self.grid_canvas.configure(scrollregion=self.grid_canvas.bbox("all"))

    def _on_mouse_wheel(self, event: tk.Event) -> None:
        if not self._mouse_is_over_widget(self.grid_canvas):
            return
        delta = -1 * int(event.delta / 120)
        self.grid_canvas.yview_scroll(delta, "units")
        self.after_idle(self._refresh_split_lines)

    def _mouse_is_over_widget(self, widget: tk.Widget) -> bool:
        x, y = self.winfo_pointerxy()
        target = self.winfo_containing(x, y)
        while target is not None:
            if target == widget:
                return True
            target = target.master
        return False

    def _refresh_grid(self) -> None:
        if self._drag_active or self._drag_ghost is not None:
            self._finish_drag_visuals()

        self.thumbnail_generation += 1
        self.thumbnail_pending.clear()
        self.thumbnail_canvases.clear()
        self._clear_split_visuals()

        for child in self.grid_frame.winfo_children():
            child.destroy()
        self._drag_placeholder = None

        self.photo_refs = []
        self.card_widgets = []

        items = self._visible_items()
        self._update_header()
        if not items:
            self._draw_empty_state()
        else:
            for index, item in enumerate(items):
                card = self._create_card(index, item)
                self.card_widgets.append(card)
            self._layout_cards()

        self._sync_scroll_region()

    def _draw_empty_state(self) -> None:
        self.grid_frame.configure(padx=GRID_PADDING, pady=GRID_PADDING)
        width = max(1, self.grid_canvas.winfo_width() - GRID_PADDING * 2)
        frame = tk.Frame(self.grid_frame, bg=GRID_BACKGROUND, width=width, height=400)
        frame.grid_propagate(False)
        frame.grid(row=0, column=0, sticky="ew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        text = "点击右上角“导入PDF”" if self.current_pdf_index is None else "当前 PDF 没有页面"
        tk.Label(
            frame,
            text=text,
            bg=GRID_BACKGROUND,
            fg=COLOR_MUTED,
            font=(FONT_FAMILY, 14),
        ).grid(row=0, column=0, sticky="nsew", pady=120)

    def _visible_items(self) -> List[object]:
        if self.current_pdf_index is None:
            return list(self.pdfs)
        if not self._valid_current_index():
            self.current_pdf_index = None
            return list(self.pdfs)
        return list(self.pdfs[self.current_pdf_index].pages)

    def _valid_current_index(self) -> bool:
        return self.current_pdf_index is not None and 0 <= self.current_pdf_index < len(self.pdfs)

    def _create_card(self, index: int, item: object) -> tk.Frame:
        excluded = self._item_is_effectively_excluded(item)
        background, border = self._card_colors(excluded)

        card = tk.Frame(
            self.grid_frame,
            width=CARD_WIDTH,
            height=CARD_HEIGHT,
            bg=background,
            highlightbackground=border,
            highlightthickness=1,
            bd=0,
            padx=11,
            pady=11,
            cursor="hand2",
        )
        card.grid_propagate(False)
        setattr(card, "_item_index", index)
        setattr(card, "_preview_canvas", None)
        setattr(card, "_label_widget", None)
        setattr(card, "_meta_widget", None)
        setattr(card, "_thumbnail_key", None)
        setattr(card, "_preview_placeholder_text", "加载中...")
        setattr(card, "_excluded", excluded)

        preview = tk.Canvas(card, width=PREVIEW_WIDTH, height=PREVIEW_HEIGHT, bg="#f6f7f9", bd=0, highlightthickness=0)
        preview.grid(row=0, column=0, sticky="n")
        setattr(card, "_preview_canvas", preview)

        request = self._thumbnail_request_for_item(item)
        if request is None:
            setattr(card, "_preview_placeholder_text", "无法预览")
            self._paint_preview_placeholder(preview, "无法预览", excluded)
        else:
            path, page_index = request
            key = self._thumbnail_key(path, page_index)
            setattr(card, "_thumbnail_key", key)
            image = self.thumbnail_cache.get(key)
            if image is not None:
                self._paint_preview_image(preview, image, excluded)
            else:
                self._paint_preview_placeholder(preview, "加载中...", excluded)
                self._register_thumbnail_canvas(key, preview, excluded)
                self._schedule_thumbnail_render(path, page_index)

        label_text = self._label_for_item(item)
        label = tk.Label(
            card,
            text=label_text,
            bg=background,
            fg=COLOR_TEXT,
            font=(FONT_FAMILY, 10),
            wraplength=PREVIEW_WIDTH,
            justify=tk.CENTER,
            height=1,
        )
        label.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        setattr(card, "_label_widget", label)

        meta_text = self._meta_for_item(item)
        meta = tk.Label(
            card,
            text=meta_text,
            bg=background,
            fg=COLOR_MUTED,
            font=(FONT_FAMILY, 8),
            wraplength=PREVIEW_WIDTH,
            justify=tk.CENTER,
            height=1,
        )
        meta.grid(row=2, column=0, sticky="ew", pady=(4, 0))
        setattr(card, "_meta_widget", meta)

        self._bind_card_events(card)
        self._bind_card_events(preview)
        self._bind_card_events(label)
        self._bind_card_events(meta)
        return card

    def _bind_card_events(self, widget: tk.Widget) -> None:
        widget.bind("<ButtonPress-1>", self._on_card_press)
        widget.bind("<Motion>", self._on_split_motion)
        widget.bind("<B1-Motion>", self._on_card_motion)
        widget.bind("<ButtonRelease-1>", self._on_card_release)
        widget.bind("<Enter>", self._on_card_enter, add="+")
        widget.bind("<Leave>", self._on_card_leave, add="+")

    def _on_card_enter(self, event: tk.Event) -> None:
        index = self._card_index_from_widget(event.widget)
        if index is None or index >= len(self.card_widgets):
            return
        card = self.card_widgets[index]
        if bool(getattr(card, "_excluded", False)):
            return
        card.configure(highlightbackground=COLOR_BLUE, highlightthickness=2)

    def _on_card_leave(self, event: tk.Event) -> None:
        index = self._card_index_from_widget(event.widget)
        if index is None or index >= len(self.card_widgets):
            return
        self._update_card_state(index)

    def _layout_cards(self) -> None:
        if not self.card_widgets:
            return

        columns, left_padding, _top_padding = self._grid_layout_metrics()
        self.grid_frame.configure(padx=left_padding, pady=GRID_PADDING)

        display_cards = list(self.card_widgets)
        if self._drag_active and self._drag_source_card in display_cards:
            display_cards.remove(self._drag_source_card)
            target_index = self._drag_target_index
            if target_index is None:
                target_index = self._drag_start_index if self._drag_start_index is not None else 0
            target_index = max(0, min(target_index, len(display_cards)))
            placeholder = self._ensure_drag_placeholder()
            display_cards.insert(target_index, placeholder)

        for index, card in enumerate(display_cards):
            row = index // columns
            column = index % columns
            card.grid(
                row=row,
                column=column,
                padx=(CARD_GAP_X // 2, CARD_GAP_X // 2),
                pady=(CARD_GAP_Y // 2, CARD_GAP_Y // 2),
                sticky="n",
            )
        self._sync_scroll_region()
        self._refresh_split_lines()

    def _grid_layout_metrics(self) -> Tuple[int, int, int]:
        canvas_width = max(1, self.grid_canvas.winfo_width())
        inner_width = max(1, canvas_width - GRID_PADDING * 2)
        columns = max(1, (inner_width + CARD_GAP_X) // (CARD_WIDTH + CARD_GAP_X))
        total_width = columns * (CARD_WIDTH + CARD_GAP_X)
        left_padding = max(GRID_PADDING, (canvas_width - total_width) // 2)
        return columns, left_padding, GRID_PADDING

    def _on_split_motion(self, event: tk.Event) -> None:
        position = self._split_position_at(event.x_root, event.y_root)
        if position == self.split_hover_position:
            return

        self.split_hover_position = position
        self._refresh_split_hover_line()

    def _on_split_leave(self, _event: tk.Event) -> None:
        self.split_hover_position = None
        self._refresh_split_hover_line()

    def _on_split_click(self, event: tk.Event) -> None:
        position = self._split_position_at(event.x_root, event.y_root, for_click=True)
        if position is None or not self._valid_current_index():
            return

        pdf = self.pdfs[self.current_pdf_index]
        if pdf.split_committed:
            return

        if position in pdf.split_positions:
            pdf.split_positions.remove(position)
        else:
            pdf.split_positions.add(position)
        self.split_hover_position = None
        self._refresh_split_lines()
        self._update_split_buttons()
        self.status_text.set("已更新拆分分界线")

    def _split_position_at(self, root_x: int, root_y: int, for_click: bool = False) -> Optional[int]:
        if self.current_pdf_index is None or not self._valid_current_index():
            return None
        if self.tool_mode.get() == "crop" or self._drag_active:
            return None

        pdf = self.pdfs[self.current_pdf_index]
        if pdf.split_committed or len(self.card_widgets) < 2:
            return None

        for position in range(1, len(self.card_widgets)):
            hit_area = self._split_hit_area(position, for_click=for_click)
            if hit_area is None:
                continue
            left, top, right, bottom = hit_area
            if left <= root_x <= right and top <= root_y <= bottom:
                return position
        return None

    def _split_hit_area(self, position: int, for_click: bool = False) -> Optional[Tuple[int, int, int, int]]:
        if position <= 0 or position >= len(self.card_widgets):
            return None

        previous_card = self.card_widgets[position - 1]
        next_card = self.card_widgets[position]
        if not previous_card.winfo_ismapped() or not next_card.winfo_ismapped():
            return None

        prev_left = previous_card.winfo_rootx()
        prev_top = previous_card.winfo_rooty()
        prev_right = prev_left + previous_card.winfo_width()
        prev_bottom = prev_top + previous_card.winfo_height()
        next_left = next_card.winfo_rootx()
        next_top = next_card.winfo_rooty()
        next_right = next_left + next_card.winfo_width()
        next_bottom = next_top + next_card.winfo_height()
        padding = SPLIT_CLICK_PADDING if for_click else SPLIT_HOVER_PADDING

        if abs(prev_top - next_top) < CARD_HEIGHT // 2:
            left = min(prev_right, next_left) - padding
            right = max(prev_right, next_left) + padding
            top = min(prev_top, next_top) - padding
            bottom = max(prev_bottom, next_bottom) + padding
            return left, top, right, bottom

        left = min(prev_left, next_left) - padding
        right = max(prev_right, next_right) + padding
        top = min(prev_bottom, next_top) - padding
        bottom = max(prev_bottom, next_top) + padding
        return left, top, right, bottom

    def _split_line_geometry(self, position: int) -> Optional[Tuple[int, int, int, int]]:
        if position <= 0 or position >= len(self.card_widgets):
            return None

        previous_card = self.card_widgets[position - 1]
        next_card = self.card_widgets[position]
        if not previous_card.winfo_ismapped() or not next_card.winfo_ismapped():
            return None

        canvas_root_x = self.grid_canvas.winfo_rootx()
        canvas_root_y = self.grid_canvas.winfo_rooty()
        previous_x = previous_card.winfo_rootx() - canvas_root_x
        previous_y = previous_card.winfo_rooty() - canvas_root_y
        next_x = next_card.winfo_rootx() - canvas_root_x
        next_y = next_card.winfo_rooty() - canvas_root_y

        if abs(previous_y - next_y) < CARD_HEIGHT // 2:
            x = (previous_x + previous_card.winfo_width() + next_x) // 2 - 1
            y = min(previous_y, next_y)
            return x, y, 3, max(previous_card.winfo_height(), next_card.winfo_height())

        x = next_x
        y = (previous_y + previous_card.winfo_height() + next_y) // 2 - 1
        return x, y, next_card.winfo_width(), 3

    def _clear_split_visuals(self) -> None:
        if self.split_hover_line is not None:
            self.split_hover_line.destroy()
        self.split_hover_line = None
        self.split_hover_position = None
        for widget in self.split_line_widgets.values():
            if widget.winfo_exists():
                widget.destroy()
        self.split_line_widgets.clear()

    def _refresh_split_hover_line(self) -> None:
        if self.split_hover_line is not None:
            self.split_hover_line.destroy()
            self.split_hover_line = None

        if self.split_hover_position is None:
            return
        if self._valid_current_index() and self.split_hover_position in self.pdfs[self.current_pdf_index].split_positions:
            return

        geometry = self._split_line_geometry(self.split_hover_position)
        if geometry is None:
            return
        self.split_hover_line = self._create_split_line(geometry, "#2e90fa", dashed=False)

    def _refresh_split_lines(self) -> None:
        for widget in self.split_line_widgets.values():
            if widget.winfo_exists():
                widget.destroy()
        self.split_line_widgets.clear()

        if not self._valid_current_index():
            self._refresh_split_hover_line()
            return

        pdf = self.pdfs[self.current_pdf_index]
        line_color = "#175cd3" if pdf.split_committed else "#1570ef"
        for position in sorted(pdf.split_positions):
            geometry = self._split_line_geometry(position)
            if geometry is None:
                continue
            self.split_line_widgets[position] = self._create_split_line(geometry, line_color, dashed=False)
        self._refresh_split_hover_line()

    def _create_split_line(self, geometry: Tuple[int, int, int, int], color: str, dashed: bool) -> tk.Frame:
        x, y, width, height = geometry
        line = tk.Frame(self.grid_canvas, bg=color, width=width, height=height)
        line.place(x=x, y=y, width=width, height=height)
        line.bind("<Motion>", self._on_split_motion)
        line.bind("<ButtonPress-1>", self._on_split_click)
        line.lift()
        return line

    def _update_split_buttons(self) -> None:
        if not self._valid_current_index():
            self.split_button.pack_forget()
            self.clear_split_button.pack_forget()
            return

        pdf = self.pdfs[self.current_pdf_index]
        if not pdf.split_positions:
            self.split_button.pack_forget()
            self.clear_split_button.pack_forget()
            return

        self.split_button.configure(text="已拆分" if pdf.split_committed else "拆分")
        self.split_button.configure(state=tk.DISABLED if pdf.split_committed else tk.NORMAL)
        if not self.split_button.winfo_manager():
            self.split_button.pack(side=tk.LEFT, padx=(0, 8), before=self.preview_back_button)
        if not self.clear_split_button.winfo_manager():
            self.clear_split_button.pack(side=tk.LEFT, padx=(0, 8), before=self.preview_back_button)

    def commit_split_state(self) -> None:
        if not self._valid_current_index():
            return
        pdf = self.pdfs[self.current_pdf_index]
        if not pdf.split_positions:
            return
        pdf.split_committed = True
        self.split_hover_position = None
        self._refresh_split_lines()
        self._update_split_buttons()
        self.status_text.set("拆分状态已固定，点击“确定”后会替换文件列表中的当前 PDF")

    def clear_split_state(self) -> None:
        if not self._valid_current_index():
            return
        pdf = self.pdfs[self.current_pdf_index]
        pdf.split_positions.clear()
        pdf.split_committed = False
        self._clear_split_visuals()
        self._update_split_buttons()
        self.status_text.set("已清除拆分状态")

    def confirm_preview(self) -> None:
        if self._valid_current_index():
            pdf = self.pdfs[self.current_pdf_index]
            if pdf.split_positions:
                if not pdf.split_committed:
                    messagebox.showinfo("请先固定拆分", "请先点击“拆分”，再点击“确定”。")
                    return
                self._apply_split_to_current_pdf()
                return
        self.export_pdf()

    def _apply_split_to_current_pdf(self) -> None:
        if not self._valid_current_index():
            return

        current_index = self.current_pdf_index
        pdf = self.pdfs[current_index]
        positions = sorted(position for position in pdf.split_positions if 0 < position < len(pdf.pages))
        if not positions:
            return

        boundaries = [0, *positions, len(pdf.pages)]
        split_items: List[PDFItem] = []
        stem = Path(pdf.name).stem
        for segment_index, (start, end) in enumerate(zip(boundaries, boundaries[1:]), start=1):
            segment_pages = [
                PageItem(source_path=page.source_path, page_index=page.page_index, excluded=page.excluded)
                for page in pdf.pages[start:end]
            ]
            if not segment_pages:
                continue
            split_items.append(
                PDFItem(
                    path=pdf.path,
                    page_count=len(segment_pages),
                    encrypted=pdf.encrypted,
                    excluded=pdf.excluded,
                    pages=segment_pages,
                    display_name=f"{stem}_拆分{segment_index}.pdf",
                )
            )

        if len(split_items) < 2:
            return

        self.pdfs[current_index : current_index + 1] = split_items
        self.current_pdf_index = None
        self.tool_mode.set("sort")
        self._sync_filter_button_text()
        self._clear_split_visuals()
        self._refresh_grid()
        self._update_summary()
        self.status_text.set(f"已拆分为 {len(split_items)} 个文档")

    def _on_card_press(self, event: tk.Event) -> None:
        index = self._card_index_from_widget(event.widget)
        if index is None:
            return
        self._drag_start_index = index
        self._drag_start_xy = (event.x_root, event.y_root)
        self._drag_active = False
        self._drag_target_index = index
        self._drag_source_card = None

    def _on_card_motion(self, event: tk.Event) -> None:
        if self._drag_start_index is None or self.tool_mode.get() == "crop":
            return

        moved = abs(event.x_root - self._drag_start_xy[0]) + abs(event.y_root - self._drag_start_xy[1])
        if not self._drag_active:
            if moved < 8:
                return
            self._begin_drag(event)

        if not self._drag_active:
            return

        self._move_drag_ghost(event.x_root, event.y_root)
        target_index = self._insertion_index_at(event.x_root, event.y_root)
        if target_index != self._drag_target_index:
            self._drag_target_index = target_index
            self._layout_cards()

    def _on_card_release(self, event: tk.Event) -> None:
        if self._drag_start_index is None:
            return

        start_index = self._drag_start_index
        target_index = self._drag_target_index
        was_dragging = self._drag_active
        dropped_on_remove_zone = was_dragging and self._release_is_over_remove_zone(event.x_root, event.y_root)
        self._finish_drag_visuals()
        moved = abs(event.x_root - self._drag_start_xy[0]) + abs(event.y_root - self._drag_start_xy[1])

        if dropped_on_remove_zone and self.current_pdf_index is None:
            self._remove_pdf_at(start_index)
            return

        if not was_dragging and (moved < 8 or self.tool_mode.get() == "crop"):
            self._handle_card_click(start_index)
            return

        if target_index is None or target_index == start_index:
            return
        self._move_visible_item(start_index, target_index)

    def _release_is_over_remove_zone(self, root_x: int, root_y: int) -> bool:
        if self.remove_zone_canvas is None or not self.remove_zone_canvas.winfo_ismapped():
            return False

        padding = 10
        left = self.remove_zone_canvas.winfo_rootx()
        top = self.remove_zone_canvas.winfo_rooty()
        right = left + self.remove_zone_canvas.winfo_width()
        bottom = top + self.remove_zone_canvas.winfo_height()
        return left - padding <= root_x <= right + padding and top - padding <= root_y <= bottom + padding

    def _remove_pdf_at(self, index: int) -> None:
        if index < 0 or index >= len(self.pdfs):
            return
        removed = self.pdfs.pop(index)
        if not self.pdfs:
            self.output_path.set("")
        self._refresh_grid()
        self._update_summary()
        self.status_text.set(f"已移除：{removed.path.name}")

    def _begin_drag(self, event: tk.Event) -> None:
        if self._drag_start_index is None:
            return
        if self._drag_start_index >= len(self.card_widgets):
            return

        self._drag_active = True
        self._drag_source_card = self.card_widgets[self._drag_start_index]
        self._drag_target_index = self._drag_start_index
        self._drag_source_card.grid_remove()
        self._create_drag_ghost(self._drag_start_index, event.x_root, event.y_root)
        self._layout_cards()
        self.bind_all("<B1-Motion>", self._on_card_motion, add="+")
        self.bind_all("<ButtonRelease-1>", self._on_card_release, add="+")
        self.status_text.set("拖动到目标位置后松开鼠标")

    def _finish_drag_visuals(self) -> None:
        self._drag_start_index = None
        self._drag_active = False
        self._drag_target_index = None
        self._drag_source_card = None
        self.unbind_all("<B1-Motion>")
        self.unbind_all("<ButtonRelease-1>")
        if self._drag_placeholder is not None:
            self._drag_placeholder.grid_forget()
        self._destroy_drag_ghost()
        self._layout_cards()

    def _card_index_from_widget(self, widget: tk.Widget) -> Optional[int]:
        current = widget
        while current is not None:
            index = getattr(current, "_item_index", None)
            if isinstance(index, int):
                return index
            current = current.master
        return None

    def _card_index_at(self, root_x: int, root_y: int) -> Optional[int]:
        for index, card in enumerate(self.card_widgets):
            left = card.winfo_rootx()
            top = card.winfo_rooty()
            right = left + card.winfo_width()
            bottom = top + card.winfo_height()
            if left <= root_x <= right and top <= root_y <= bottom:
                return index
        return None

    def _insertion_index_at(self, root_x: int, root_y: int) -> int:
        visible_count = max(0, len(self.card_widgets) - 1)
        if visible_count <= 0:
            return 0

        columns, left_padding, top_padding = self._grid_layout_metrics()
        cell_width = CARD_WIDTH + CARD_GAP_X
        cell_height = CARD_HEIGHT + CARD_GAP_Y
        grid_left = self.grid_frame.winfo_rootx() + left_padding
        grid_top = self.grid_frame.winfo_rooty() + top_padding

        ghost_left = root_x - CARD_WIDTH // 2 - grid_left
        ghost_top = root_y - 24 - grid_top
        band_left = ghost_left + CARD_WIDTH * 0.2
        band_right = ghost_left + CARD_WIDTH * 0.8
        band_top = ghost_top + CARD_HEIGHT * 0.2
        band_bottom = ghost_top + CARD_HEIGHT * 0.8

        for index in range(visible_count + 1):
            row = index // columns
            column = index % columns
            gap_x = column * cell_width + CARD_GAP_X / 2 + CARD_WIDTH / 2
            gap_y = row * cell_height + CARD_GAP_Y / 2 + CARD_HEIGHT / 2
            if band_left <= gap_x <= band_right and band_top <= gap_y <= band_bottom:
                return index

        if self._drag_target_index is not None:
            return self._drag_target_index
        return self._drag_start_index if self._drag_start_index is not None else 0

    def _ensure_drag_placeholder(self) -> tk.Frame:
        if self._drag_placeholder is not None and self._drag_placeholder.winfo_exists():
            return self._drag_placeholder
        self._drag_placeholder = None

        placeholder = tk.Frame(
            self.grid_frame,
            width=CARD_WIDTH,
            height=CARD_HEIGHT,
            bg="#eef6ff",
            highlightbackground=COLOR_BLUE,
            highlightthickness=2,
            bd=0,
            padx=10,
            pady=10,
        )
        placeholder.grid_propagate(False)
        tk.Label(
            placeholder,
            text="放置到这里",
            bg="#eef6ff",
            fg=COLOR_BLUE,
            font=(FONT_FAMILY, 11, "bold"),
        ).place(relx=0.5, rely=0.5, anchor=tk.CENTER)
        self._drag_placeholder = placeholder
        return placeholder

    def _create_drag_ghost(self, index: int, root_x: int, root_y: int) -> None:
        self._destroy_drag_ghost()
        item = self._visible_items()[index]
        ghost = tk.Toplevel(self)
        ghost.overrideredirect(True)
        ghost.attributes("-topmost", True)
        try:
            ghost.attributes("-alpha", 0.92)
        except tk.TclError:
            pass

        frame = tk.Frame(
            ghost,
            width=CARD_WIDTH,
            height=CARD_HEIGHT,
            bg=COLOR_SURFACE,
            highlightbackground=COLOR_BLUE,
            highlightthickness=2,
            bd=0,
            padx=10,
            pady=10,
        )
        frame.pack()
        frame.pack_propagate(False)

        preview = tk.Canvas(frame, width=PREVIEW_WIDTH, height=PREVIEW_HEIGHT, bg="#f6f7f9", bd=0, highlightthickness=0)
        preview.pack()
        image = self._thumbnail_for_item(item)
        if image:
            self._drag_ghost_photo = image
            preview.create_image(PREVIEW_WIDTH // 2, PREVIEW_HEIGHT // 2, image=image, anchor=tk.CENTER)
        else:
            self._paint_preview_placeholder(preview, "加载中...", False)

        tk.Label(
            frame,
            text=self._label_for_item(item),
            bg=COLOR_SURFACE,
            fg=COLOR_TEXT,
            font=(FONT_FAMILY, 10),
            height=1,
        ).pack(pady=(10, 0))
        tk.Label(
            frame,
            text=self._meta_for_item(item),
            bg=COLOR_SURFACE,
            fg=COLOR_MUTED,
            font=(FONT_FAMILY, 8),
            height=1,
        ).pack(pady=(4, 0))

        self._drag_ghost = ghost
        self._move_drag_ghost(root_x, root_y)

    def _move_drag_ghost(self, root_x: int, root_y: int) -> None:
        if self._drag_ghost is None:
            return
        self._drag_ghost.geometry(f"+{root_x - CARD_WIDTH // 2}+{root_y - 24}")

    def _destroy_drag_ghost(self) -> None:
        if self._drag_ghost is not None:
            self._drag_ghost.destroy()
        self._drag_ghost = None
        self._drag_ghost_photo = None

    def _handle_card_click(self, index: int) -> None:
        if self.current_pdf_index is None:
            self.tool_mode.set("sort")
            self._sync_filter_button_text()
            self.current_pdf_index = index
            self.status_text.set("已进入页面视图")
        else:
            if not self._valid_current_index():
                return
            page = self.pdfs[self.current_pdf_index].pages[index]
            if self.tool_mode.get() == "crop":
                page.excluded = not page.excluded
                self._set_card_excluded_state(index, page.excluded)
                self._update_header()
                self._update_summary()
                self.status_text.set("已更新页面裁剪标记")
                return
            else:
                self.status_text.set("拖动页面可调整导出顺序")
                return

        self._refresh_grid()
        self._update_summary()

    def _move_visible_item(self, start_index: int, target_index: int) -> None:
        if self.current_pdf_index is None:
            item = self.pdfs.pop(start_index)
            self.pdfs.insert(target_index, item)
            self.status_text.set("已调整 PDF 顺序")
        else:
            if not self._valid_current_index():
                return
            pages = self.pdfs[self.current_pdf_index].pages
            item = pages.pop(start_index)
            pages.insert(target_index, item)
            self.status_text.set("已调整页面顺序")

        self._refresh_grid()
        self._update_summary()

    def _item_is_effectively_excluded(self, item: object) -> bool:
        if isinstance(item, PDFItem):
            return item.excluded
        if isinstance(item, PageItem):
            if item.excluded:
                return True
            if self._valid_current_index():
                return self.pdfs[self.current_pdf_index].excluded
        return False

    def _card_colors(self, excluded: bool) -> Tuple[str, str]:
        if excluded:
            return "#fff7f6", COLOR_RED
        return COLOR_SURFACE, COLOR_BORDER

    def _set_card_excluded_state(self, index: int, excluded: bool) -> None:
        self._update_card_state(index, excluded=excluded, repaint_preview=True)

    def _update_card_state(
        self,
        index: int,
        excluded: Optional[bool] = None,
        repaint_preview: bool = False,
    ) -> None:
        if index < 0 or index >= len(self.card_widgets):
            return

        card = self.card_widgets[index]
        if excluded is None:
            items = self._visible_items()
            if index >= len(items):
                return
            item = items[index]
            if excluded is None:
                excluded = self._item_is_effectively_excluded(item)

        background, border = self._card_colors(bool(excluded))
        setattr(card, "_excluded", bool(excluded))
        card.configure(bg=background, highlightbackground=border, highlightthickness=1)
        label = getattr(card, "_label_widget", None)
        if label is not None:
            label.configure(bg=background)
        meta = getattr(card, "_meta_widget", None)
        if meta is not None:
            meta.configure(bg=background)

        preview = getattr(card, "_preview_canvas", None)
        if preview is not None:
            setattr(preview, "_thumbnail_excluded", bool(excluded))
            if repaint_preview:
                key = getattr(card, "_thumbnail_key", None)
                image = self.thumbnail_cache.get(key) if key is not None else None
                if image is not None:
                    self._paint_preview_image(preview, image, bool(excluded))
                else:
                    text = str(getattr(card, "_preview_placeholder_text", "加载中..."))
                    self._paint_preview_placeholder(preview, text, bool(excluded))

    def _preview_page_index_for_pdf(self, item: PDFItem) -> Optional[int]:
        for page in item.pages:
            if not page.excluded:
                return page.page_index
        return item.pages[0].page_index if item.pages else None

    def _thumbnail_for_item(self, item: object) -> Optional[tk.PhotoImage]:
        request = self._thumbnail_request_for_item(item)
        if request is None:
            return None
        path, page_index = request
        return self.thumbnail_cache.get(self._thumbnail_key(path, page_index))

    def _thumbnail_request_for_item(self, item: object) -> Optional[Tuple[Path, int]]:
        if fitz is None:
            return None
        if isinstance(item, PDFItem):
            page_index = self._preview_page_index_for_pdf(item)
            if page_index is None:
                return None
            return item.path, page_index
        if isinstance(item, PageItem):
            return item.source_path, item.page_index
        return None

    def _thumbnail_key(self, path: Path, page_index: int) -> Tuple[str, int]:
        return str(path.resolve()), page_index

    def _register_thumbnail_canvas(self, key: Tuple[str, int], canvas: tk.Canvas, excluded: bool) -> None:
        setattr(canvas, "_thumbnail_excluded", excluded)
        self.thumbnail_canvases.setdefault(key, []).append(canvas)

    def _schedule_thumbnail_render(self, path: Path, page_index: int) -> None:
        key = self._thumbnail_key(path, page_index)
        if key in self.thumbnail_cache or key in self.thumbnail_pending:
            return

        self.thumbnail_pending.add(key)
        generation = self.thumbnail_generation
        self.thumbnail_executor.submit(self._render_thumbnail_worker, generation, key, path, page_index)

    def _render_thumbnail_worker(
        self,
        generation: int,
        key: Tuple[str, int],
        path: Path,
        page_index: int,
    ) -> None:
        png_bytes: Optional[bytes]
        try:
            png_bytes = render_thumbnail_png(path, page_index)
        except Exception:
            png_bytes = None
        self.thumbnail_results.put((generation, key, png_bytes))

    def _process_thumbnail_results(self) -> None:
        while True:
            try:
                generation, key, png_bytes = self.thumbnail_results.get_nowait()
            except queue.Empty:
                break

            self.thumbnail_pending.discard(key)
            if generation != self.thumbnail_generation or png_bytes is None:
                continue

            try:
                image = tk.PhotoImage(data=png_bytes)
            except tk.TclError:
                continue

            self.thumbnail_cache[key] = image
            for canvas in self.thumbnail_canvases.get(key, []):
                if not canvas.winfo_exists():
                    continue
                excluded = bool(getattr(canvas, "_thumbnail_excluded", False))
                self._paint_preview_image(canvas, image, excluded)

        self.after(80, self._process_thumbnail_results)

    def _paint_preview_image(self, canvas: tk.Canvas, image: tk.PhotoImage, excluded: bool) -> None:
        canvas.delete("all")
        canvas.create_rectangle(5, 7, PREVIEW_WIDTH - 5, PREVIEW_HEIGHT - 3, fill="#dce2ea", outline="")
        canvas.create_image(PREVIEW_WIDTH // 2, PREVIEW_HEIGHT // 2, image=image, anchor=tk.CENTER)
        if excluded:
            self._paint_excluded_overlay(canvas)

    def _paint_preview_placeholder(self, canvas: tk.Canvas, text: str, excluded: bool) -> None:
        canvas.delete("all")
        canvas.create_text(
            PREVIEW_WIDTH // 2,
            PREVIEW_HEIGHT // 2,
            text=text,
            fill=COLOR_MUTED,
            font=(FONT_FAMILY, 11),
        )
        if excluded:
            self._paint_excluded_overlay(canvas)

    def _paint_excluded_overlay(self, canvas: tk.Canvas) -> None:
        canvas.create_rectangle(0, 0, PREVIEW_WIDTH, PREVIEW_HEIGHT, fill=COLOR_RED, stipple="gray25", outline="")
        canvas.create_text(
            PREVIEW_WIDTH // 2,
            PREVIEW_HEIGHT // 2,
            text="不导出",
            fill="#ffffff",
            font=(FONT_FAMILY, 15, "bold"),
        )

    def _label_for_item(self, item: object) -> str:
        if isinstance(item, PDFItem):
            return self._short_pdf_item_name(item)
        if isinstance(item, PageItem):
            return item.label
        return ""

    def _meta_for_item(self, item: object) -> str:
        if isinstance(item, PDFItem):
            return f"{item.active_page_count}/{item.page_count} 页"
        if isinstance(item, PageItem):
            return self._short_pdf_name(item.source_path)
        return ""

    def _short_pdf_name(self, path: Path) -> str:
        name = path.stem
        if len(name) <= 5:
            return name
        return f"{name[:5]}..."

    def _short_pdf_item_name(self, item: PDFItem) -> str:
        name = Path(item.name).stem
        if len(name) <= 5:
            return name
        return f"{name[:5]}..."

    def _update_header(self) -> None:
        if self.current_pdf_index is None:
            self.view_text.set("文件列表")
            self.preview_back_button.configure(state=tk.DISABLED)
            self.split_button.pack_forget()
            self.clear_split_button.pack_forget()
            if self.header_actions.winfo_manager():
                self.header_actions.pack_forget()
            self.main.columnconfigure(0, weight=6)
            self.main.columnconfigure(1, weight=3)
            self.controls.grid()
            self.workspace.grid_configure(padx=(0, 14))
            if self.pdfs:
                self.info_text.set(f"{len(self.pdfs)} 个 PDF")
            else:
                self.info_text.set("未导入 PDF")
            return

        if not self._valid_current_index():
            self.current_pdf_index = None
            self._update_header()
            return

        pdf = self.pdfs[self.current_pdf_index]
        self.view_text.set(pdf.name)
        self.info_text.set(f"{pdf.active_page_count}/{pdf.page_count} 页")
        self._sync_filter_button_text()
        self._update_split_buttons()
        self.preview_back_button.configure(state=tk.NORMAL)
        self.main.columnconfigure(0, weight=1)
        self.main.columnconfigure(1, weight=0)
        self.controls.grid_remove()
        self.workspace.grid_configure(padx=0)
        if not self.header_actions.winfo_manager():
            self.header_actions.pack(side=tk.RIGHT)

    def _update_summary(self) -> None:
        total_files = len(self.pdfs)
        active_files = sum(1 for pdf in self.pdfs if not pdf.excluded)
        total_pages = sum(pdf.page_count for pdf in self.pdfs)
        active_pages = sum(pdf.active_page_count for pdf in self.pdfs)
        removed_files = total_files - active_files
        removed_pages = total_pages - active_pages
        self.summary_text.set(
            f"导出内容\n"
            f"PDF：{active_files}/{total_files} 个\n"
            f"页面：{active_pages}/{total_pages} 页\n"
            f"已裁剪：{removed_files} 个文件，{removed_pages} 页"
        )

    def _set_default_output_path(self) -> None:
        if not self.pdfs:
            return
        first_path = self.pdfs[0].path
        self.output_path.set(str(first_path.with_name(self._default_output_name())))

    def _default_output_name(self) -> str:
        if not self.pdfs:
            return "merged_cropped.pdf"
        if len(self.pdfs) == 1:
            return f"{self.pdfs[0].path.stem}_merged_cropped.pdf"
        return "merged_cropped.pdf"

    def _format_bytes(self, size: int) -> str:
        units = ["B", "KB", "MB", "GB"]
        value = float(size)
        for unit in units:
            if value < 1024 or unit == units[-1]:
                return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} {unit}"
            value /= 1024
        return f"{size} B"


def merge_pdf_pages(export_plan: List[Tuple[Path, int]], output_path: Path) -> Tuple[Path, int, int]:
    if fitz is None:
        raise RuntimeError("缺少 PyMuPDF，请先运行 pip install -r requirements.txt")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = output_path.with_name(f"{output_path.stem}.tmp{output_path.suffix}")
    if temp_path.exists():
        temp_path.unlink()

    output_doc = fitz.open()
    opened_docs: Dict[Path, fitz.Document] = {}
    try:
        for source_path, page_index in export_plan:
            resolved = source_path.resolve()
            source_doc = opened_docs.get(resolved)
            if source_doc is None:
                source_doc = fitz.open(source_path)
                if source_doc.needs_pass:
                    raise RuntimeError(f"{source_path.name} 已加密或需要密码。")
                opened_docs[resolved] = source_doc
            output_doc.insert_pdf(source_doc, from_page=page_index, to_page=page_index)

        if output_doc.page_count == 0:
            raise RuntimeError("没有可导出的页面。")

        save_kwargs = {
            "garbage": 4,
            "deflate": True,
            "deflate_images": True,
            "deflate_fonts": True,
            "use_objstms": 1,
        }
        output_doc.save(str(temp_path), **save_kwargs)
    finally:
        output_doc.close()
        for doc in opened_docs.values():
            doc.close()

    if output_path.exists():
        output_path.unlink()
    temp_path.replace(output_path)
    return output_path, len(export_plan), output_path.stat().st_size


def render_thumbnail_png(path: Path, page_index: int) -> bytes:
    if fitz is None:
        raise RuntimeError("缺少 PyMuPDF，请先运行 pip install -r requirements.txt")

    with fitz.open(path) as doc:
        page = doc.load_page(page_index)
        rect = page.rect
        zoom = min(PREVIEW_WIDTH / rect.width, PREVIEW_HEIGHT / rect.height, 2.0)
        zoom = max(0.1, zoom)
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
        return pix.tobytes("png")


def main() -> None:
    enable_high_dpi_awareness()
    app = PDFMergeCropApp()
    app.mainloop()


if __name__ == "__main__":
    main()
