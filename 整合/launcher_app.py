from __future__ import annotations

import ctypes
import importlib.util
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import tkinter as tk
from tkinter import messagebox, ttk


APP_TITLE = "文件处理工具整合"
DEFAULT_WINDOW_SIZE = "900x560"
FONT_FAMILY = "Microsoft YaHei UI"
COLOR_BG = "#f5f5f7"
COLOR_SURFACE = "#ffffff"
COLOR_TEXT = "#1d1d1f"
COLOR_MUTED = "#6e6e73"
COLOR_BORDER = "#d8dee8"
COLOR_BLUE = "#0071e3"
COLOR_BLUE_HOVER = "#147ce5"
COLOR_GREEN = "#1f8f5f"
COLOR_WARNING = "#b7791f"


@dataclass(frozen=True)
class ToolConfig:
    key: str
    title: str
    description: str
    script_name: str
    dependency_hint: str
    required_modules: tuple[str, ...]


TOOLS: tuple[ToolConfig, ...] = (
    ToolConfig(
        key="image",
        title="图片压缩与格式转换",
        description="导入图片后调整尺寸、压缩质量，并导出为 JPG、PNG、WEBP 等格式。",
        script_name="image_converter_app.py",
        dependency_hint="需要 Pillow、pillow-avif-plugin",
        required_modules=("PIL", "pillow_avif"),
    ),
    ToolConfig(
        key="pdf-compress",
        title="PDF 文件压缩",
        description="按无损优化、均衡、高压缩、扫描件优先等方案压缩 PDF 文件。",
        script_name="pdf_compressor_app.py",
        dependency_hint="需要 PyMuPDF",
        required_modules=("fitz",),
    ),
    ToolConfig(
        key="pdf-merge-crop",
        title="PDF 整合与裁剪",
        description="合并多个 PDF，调整文件和页面顺序，剔除不需要的页面后导出。",
        script_name="pdf_merge_crop_app.py",
        dependency_hint="需要 PyMuPDF",
        required_modules=("fitz",),
    ),
)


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


class LauncherApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(APP_TITLE)
        self.geometry(DEFAULT_WINDOW_SIZE)
        self.minsize(820, 520)
        self.configure(bg=COLOR_BG)
        self.base_dir = Path(__file__).resolve().parent
        self.processes: list[subprocess.Popen[object]] = []

        self._configure_tk_scaling()
        self._configure_styles()
        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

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
        style.configure("Title.TLabel", background=COLOR_BG, foreground=COLOR_TEXT, font=(FONT_FAMILY, 21, "bold"))
        style.configure("CardTitle.TLabel", background=COLOR_SURFACE, foreground=COLOR_TEXT, font=(FONT_FAMILY, 13, "bold"))
        style.configure("Muted.TLabel", background=COLOR_BG, foreground=COLOR_MUTED, font=(FONT_FAMILY, 10))
        style.configure("CardMuted.TLabel", background=COLOR_SURFACE, foreground=COLOR_MUTED, font=(FONT_FAMILY, 10))
        style.configure("StatusOk.TLabel", background=COLOR_SURFACE, foreground=COLOR_GREEN, font=(FONT_FAMILY, 9))
        style.configure("StatusWarn.TLabel", background=COLOR_SURFACE, foreground=COLOR_WARNING, font=(FONT_FAMILY, 9))
        style.configure(
            "TButton",
            font=(FONT_FAMILY, 10),
            padding=(13, 8),
            borderwidth=1,
            relief="flat",
            background="#ffffff",
            bordercolor=COLOR_BORDER,
        )
        style.map("TButton", background=[("active", "#eef2f7"), ("pressed", "#e7ebf0")])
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
            background=[("active", COLOR_BLUE_HOVER), ("pressed", "#005bb5")],
            foreground=[("active", "#ffffff"), ("pressed", "#ffffff")],
        )

    def _build_ui(self) -> None:
        root = ttk.Frame(self, padding=24)
        root.pack(fill=tk.BOTH, expand=True)

        header = ttk.Frame(root)
        header.pack(fill=tk.X, pady=(0, 18))

        title_area = ttk.Frame(header)
        title_area.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Label(title_area, text=APP_TITLE, style="Title.TLabel").pack(anchor=tk.W)
        ttk.Label(
            title_area,
            text="选择需要打开的处理功能",
            style="Muted.TLabel",
        ).pack(anchor=tk.W, pady=(6, 0))

        cards = ttk.Frame(root)
        cards.pack(fill=tk.BOTH, expand=True)
        for index in range(3):
            cards.columnconfigure(index, weight=1, uniform="tool")
        cards.rowconfigure(0, weight=1)

        for index, tool in enumerate(TOOLS):
            self._add_tool_card(cards, tool, index)

        footer = ttk.Frame(root)
        footer.pack(fill=tk.X, pady=(16, 0))
        ttk.Label(
            footer,
            text="打包版无需额外安装依赖；源码运行时如缺少依赖，请运行：pip install -r requirements.txt",
            style="Muted.TLabel",
        ).pack(side=tk.LEFT)

    def _add_tool_card(self, parent: ttk.Frame, tool: ToolConfig, index: int) -> None:
        card = ttk.Frame(parent, style="Panel.TFrame", padding=18)
        card.grid(row=0, column=index, sticky="nsew", padx=(0 if index == 0 else 8, 0 if index == 2 else 8))
        card.columnconfigure(0, weight=1)
        card.rowconfigure(1, weight=1)

        ttk.Label(card, text=tool.title, style="CardTitle.TLabel", wraplength=220).grid(row=0, column=0, sticky="w")
        ttk.Label(
            card,
            text=tool.description,
            style="CardMuted.TLabel",
            wraplength=220,
            justify=tk.LEFT,
        ).grid(row=1, column=0, sticky="new", pady=(12, 14))

        status_text, status_style = self._dependency_status(tool)
        ttk.Label(card, text=status_text, style=status_style).grid(row=2, column=0, sticky="w", pady=(0, 12))
        ttk.Button(
            card,
            text="打开功能",
            style="Primary.TButton",
            command=lambda current_tool=tool: self._launch_tool(current_tool),
        ).grid(row=3, column=0, sticky="ew")

    def _dependency_status(self, tool: ToolConfig) -> tuple[str, str]:
        missing = [name for name in tool.required_modules if importlib.util.find_spec(name) is None]
        if missing:
            return f"依赖未检测到：{tool.dependency_hint}", "StatusWarn.TLabel"
        return f"依赖正常：{tool.dependency_hint}", "StatusOk.TLabel"

    def _launch_tool(self, tool: ToolConfig) -> None:
        launcher_path = Path(__file__).resolve()
        if getattr(sys, "frozen", False):
            command = [sys.executable, "--tool", tool.key]
        else:
            if not launcher_path.exists():
                messagebox.showerror("文件缺失", f"未找到入口文件：{launcher_path.name}")
                return
            command = [sys.executable, str(launcher_path), "--tool", tool.key]

        if not getattr(sys, "frozen", False) and not (self.base_dir / tool.script_name).exists():
            messagebox.showerror("文件缺失", f"未找到功能文件：{tool.script_name}")
            return

        try:
            startupinfo: Optional[subprocess.STARTUPINFO] = None
            creationflags = 0
            if sys.platform == "win32":
                startupinfo = subprocess.STARTUPINFO()
                startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                creationflags = subprocess.CREATE_NEW_PROCESS_GROUP

            process = subprocess.Popen(
                command,
                cwd=str(self.base_dir),
                startupinfo=startupinfo,
                creationflags=creationflags,
            )
        except OSError as exc:
            messagebox.showerror("启动失败", f"{tool.title} 启动失败：{exc}")
            return

        self.processes.append(process)

    def _on_close(self) -> None:
        self.destroy()


def main() -> None:
    enable_high_dpi_awareness()
    if len(sys.argv) == 3 and sys.argv[1] == "--tool":
        run_selected_tool(sys.argv[2])
        return

    app = LauncherApp()
    app.mainloop()


def run_selected_tool(tool_key: str) -> None:
    if tool_key == "image":
        from image_converter_app import ImageConverterApp

        app = ImageConverterApp()
    elif tool_key == "pdf-compress":
        from pdf_compressor_app import PDFCompressorApp

        app = PDFCompressorApp()
    elif tool_key == "pdf-merge-crop":
        from pdf_merge_crop_app import PDFMergeCropApp

        app = PDFMergeCropApp()
    else:
        messagebox.showerror("功能不存在", f"无法识别的功能：{tool_key}")
        return

    app.mainloop()


if __name__ == "__main__":
    main()
