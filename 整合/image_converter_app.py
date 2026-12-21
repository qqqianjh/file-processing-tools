from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageOps, ImageTk, UnidentifiedImageError

try:
    import pillow_avif  # noqa: F401
except ImportError:
    pillow_avif = None


APP_TITLE = "图片压缩与格式转换工具"
DEFAULT_WINDOW_SIZE = "1180x760"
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
SUPPORTED_OUTPUT_FORMATS: Dict[str, Dict[str, object]] = {
    "AVIF": {"extension": ".avif", "supports_quality": True},
    "JPEG": {"extension": ".jpg", "supports_quality": True},
    "PNG": {"extension": ".png", "supports_quality": False},
    "WEBP": {"extension": ".webp", "supports_quality": True},
    "BMP": {"extension": ".bmp", "supports_quality": False},
    "TIFF": {"extension": ".tiff", "supports_quality": True},
    "GIF": {"extension": ".gif", "supports_quality": False},
}
COMPRESSION_PRESETS: Dict[str, Dict[str, object]] = {
    "高清优先": {
        "quality": 92,
        "jpeg_subsampling": 0,
        "avif_subsampling": "4:4:4",
        "avif_speed": 3,
        "hint": "细节保留更好，文件会稍大。",
    },
    "均衡推荐": {
        "quality": 85,
        "jpeg_subsampling": 1,
        "avif_subsampling": "4:2:0",
        "avif_speed": 4,
        "hint": "清晰度和文件大小比较均衡。照片建议优先导出 AVIF。",
    },
    "高压缩": {
        "quality": 75,
        "jpeg_subsampling": 2,
        "avif_subsampling": "4:2:0",
        "avif_speed": 5,
        "hint": "文件更小，细节损失会更明显。",
    },
}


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


@dataclass
class ImageState:
    path: Path
    image: Image.Image


class ImageConverterApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(APP_TITLE)
        self.geometry(DEFAULT_WINDOW_SIZE)
        self.minsize(1100, 720)
        self._configure_tk_scaling()
        self.configure(bg=COLOR_BG)

        self.state_data: Optional[ImageState] = None
        self.preview_photo: Optional[ImageTk.PhotoImage] = None

        self.scale_percent = tk.IntVar(value=100)
        self.quality_percent = tk.IntVar(value=85)
        self.compression_preset = tk.StringVar(value="均衡推荐")
        self.output_format = tk.StringVar(value="AVIF" if self._format_supported("AVIF") else "WEBP")
        self.output_path = tk.StringVar(value="")
        self.keep_ratio = tk.BooleanVar(value=True)
        self.custom_width = tk.StringVar(value="")
        self.custom_height = tk.StringVar(value="")
        self.status_text = tk.StringVar(value="请选择一张图片开始处理")
        self.info_text = tk.StringVar(value="未导入图片")
        self.result_text = tk.StringVar(value="")
        self.option_checkbuttons = []

        self._configure_styles()
        self._build_ui()
        self._bind_events()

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
        style.configure("TRadiobutton", background=COLOR_SURFACE, foreground=COLOR_TEXT, font=(FONT_FAMILY, 10))
        style.configure("TCombobox", padding=(9, 7), arrowsize=16, fieldbackground="#fbfbfd")
        style.configure("TEntry", padding=(9, 7), fieldbackground="#fbfbfd")
        style.configure("Horizontal.TScale", background=COLOR_SURFACE, troughcolor="#e8edf3")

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
            text="导入图片，调整尺寸和压缩质量，然后选择格式导出",
            foreground=COLOR_MUTED,
            background=COLOR_BG,
            font=(FONT_FAMILY, 10),
        ).pack(anchor=tk.W, pady=(5, 0))

        ttk.Button(header, text="导入图片", command=self.open_image, style="Primary.TButton").pack(side=tk.RIGHT)

        main = ttk.Frame(root)
        main.pack(fill=tk.BOTH, expand=True)
        main.columnconfigure(0, weight=5)
        main.columnconfigure(1, weight=3)
        main.rowconfigure(0, weight=1)

        preview_panel = ttk.Frame(main, style="Panel.TFrame", padding=18)
        preview_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        preview_panel.rowconfigure(1, weight=1)
        preview_panel.columnconfigure(0, weight=1)

        preview_header = ttk.Frame(preview_panel, style="Panel.TFrame")
        preview_header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(preview_header, text="预览", style="Panel.TLabel", font=(FONT_FAMILY, 12, "bold")).pack(
            side=tk.LEFT
        )
        ttk.Label(preview_header, textvariable=self.info_text, style="Subtle.TLabel").pack(side=tk.RIGHT)

        self.preview_canvas = tk.Canvas(
            preview_panel,
            bg=COLOR_CANVAS,
            bd=0,
            highlightthickness=1,
            highlightbackground=COLOR_BORDER,
        )
        self.preview_canvas.grid(row=1, column=0, sticky="nsew")
        self.preview_canvas.create_text(
            0,
            0,
            text="点击右上角“导入图片”",
            fill=COLOR_MUTED,
            font=(FONT_FAMILY, 13),
            tags=("placeholder",),
        )

        self.result_label = ttk.Label(preview_panel, textvariable=self.result_text, style="Info.TLabel", wraplength=640)
        self.result_label.grid(row=2, column=0, sticky="ew", pady=(12, 0))

        controls = ttk.Frame(main, style="Panel.TFrame", padding=18)
        controls.grid(row=0, column=1, sticky="nsew")
        controls.columnconfigure(0, weight=1)

        ttk.Label(controls, text="输出设置", style="Panel.TLabel", font=(FONT_FAMILY, 12, "bold")).grid(
            row=0, column=0, sticky="w"
        )

        self._add_scale_section(controls, row=1)
        self._add_size_section(controls, row=2)
        self._add_preset_section(controls, row=3)
        self._add_quality_section(controls, row=4)
        self._add_format_section(controls, row=5)
        self._add_path_section(controls, row=6)

        actions = ttk.Frame(controls, style="Panel.TFrame")
        actions.grid(row=7, column=0, sticky="ew", pady=(18, 0))
        actions.columnconfigure(0, weight=1)
        actions.columnconfigure(1, weight=1)

        ttk.Button(actions, text="重置设置", command=self.reset_settings).grid(row=0, column=0, sticky="ew", padx=(0, 8))
        ttk.Button(actions, text="导出图片", command=self.export_image, style="Primary.TButton").grid(
            row=0, column=1, sticky="ew"
        )

        status = ttk.Label(root, textvariable=self.status_text, style="Status.TLabel")
        status.pack(fill=tk.X, pady=(12, 0))

        self._center_placeholder()

    def _add_scale_section(self, parent: ttk.Frame, row: int) -> None:
        section = ttk.Frame(parent, style="Panel.TFrame")
        section.grid(row=row, column=0, sticky="ew", pady=(18, 0))
        section.columnconfigure(0, weight=1)

        label_row = ttk.Frame(section, style="Panel.TFrame")
        label_row.grid(row=0, column=0, sticky="ew")
        ttk.Label(label_row, text="尺寸缩放比例", style="Panel.TLabel").pack(side=tk.LEFT)
        self.scale_value_label = ttk.Label(label_row, text="100%", style="Subtle.TLabel")
        self.scale_value_label.pack(side=tk.RIGHT)

        ttk.Scale(
            section,
            from_=5,
            to=200,
            orient=tk.HORIZONTAL,
            variable=self.scale_percent,
            command=lambda _value: self._on_scale_changed(),
        ).grid(row=1, column=0, sticky="ew", pady=(7, 0))

    def _add_size_section(self, parent: ttk.Frame, row: int) -> None:
        section = ttk.Frame(parent, style="Panel.TFrame")
        section.grid(row=row, column=0, sticky="ew", pady=(18, 0))
        section.columnconfigure(0, weight=1)
        section.columnconfigure(1, weight=1)

        ttk.Label(section, text="自定义尺寸", style="Panel.TLabel").grid(row=0, column=0, sticky="w", columnspan=2)
        self._add_check_option(section, "保持宽高比例", self.keep_ratio, self._on_custom_size_changed, 1, (7, 0))

        ttk.Label(section, text="宽度(px)", style="Subtle.TLabel").grid(row=2, column=0, sticky="w", pady=(10, 3))
        ttk.Label(section, text="高度(px)", style="Subtle.TLabel").grid(row=2, column=1, sticky="w", pady=(10, 3), padx=(8, 0))

        width_entry = ttk.Entry(section, textvariable=self.custom_width)
        height_entry = ttk.Entry(section, textvariable=self.custom_height)
        width_entry.grid(row=3, column=0, sticky="ew", padx=(0, 8))
        height_entry.grid(row=3, column=1, sticky="ew", padx=(8, 0))
        width_entry.bind("<KeyRelease>", lambda _event: self._on_custom_size_changed(source="width"))
        height_entry.bind("<KeyRelease>", lambda _event: self._on_custom_size_changed(source="height"))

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
            selectcolor="#ffffff",
            bg=COLOR_SURFACE,
            activebackground=COLOR_SURFACE,
            fg=COLOR_TEXT,
            activeforeground=COLOR_TEXT,
            bd=0,
            highlightthickness=0,
            anchor="w",
            cursor="hand2",
            font=(FONT_FAMILY, 10),
        )
        button.grid(row=row, column=0, columnspan=2, sticky="w", pady=pady)
        variable.trace_add("write", lambda *_args, btn=button, var=variable, label=text: self._sync_check_icon(btn, var, label))
        self.option_checkbuttons.append((button, variable, text))
        self._sync_check_icon(button, variable, text)

    def _sync_check_icon(self, button: tk.Checkbutton, variable: tk.BooleanVar, text: str) -> None:
        icon = "✓" if variable.get() else "□"
        color = COLOR_GREEN if variable.get() else COLOR_TEXT
        button.configure(text=f"{icon}  {text}", fg=color)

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
        ttk.Label(label_row, text="压缩质量", style="Panel.TLabel").pack(side=tk.LEFT)
        self.quality_value_label = ttk.Label(label_row, text="85%", style="Subtle.TLabel")
        self.quality_value_label.pack(side=tk.RIGHT)

        self.quality_scale = ttk.Scale(
            section,
            from_=1,
            to=100,
            orient=tk.HORIZONTAL,
            variable=self.quality_percent,
            command=lambda _value: self._on_quality_changed(),
        )
        self.quality_scale.grid(row=1, column=0, sticky="ew", pady=(7, 0))
        ttk.Label(
            section,
            text="AVIF、JPEG、WEBP、TIFF 会使用该质量值；PNG 会自动优化。",
            style="Subtle.TLabel",
            wraplength=300,
        ).grid(row=2, column=0, sticky="w", pady=(7, 0))

    def _add_format_section(self, parent: ttk.Frame, row: int) -> None:
        section = ttk.Frame(parent, style="Panel.TFrame")
        section.grid(row=row, column=0, sticky="ew", pady=(18, 0))
        section.columnconfigure(0, weight=1)

        ttk.Label(section, text="输出格式", style="Panel.TLabel").grid(row=0, column=0, sticky="w")
        combo = ttk.Combobox(
            section,
            textvariable=self.output_format,
            values=list(SUPPORTED_OUTPUT_FORMATS.keys()),
            state="readonly",
        )
        combo.grid(row=1, column=0, sticky="ew", pady=(7, 0))
        combo.bind("<<ComboboxSelected>>", lambda _event: self._on_format_changed())
        self.format_hint_label = ttk.Label(section, text="", style="Subtle.TLabel", wraplength=300)
        self.format_hint_label.grid(row=2, column=0, sticky="w", pady=(7, 0))

    def _add_path_section(self, parent: ttk.Frame, row: int) -> None:
        section = ttk.Frame(parent, style="Panel.TFrame")
        section.grid(row=row, column=0, sticky="ew", pady=(18, 0))
        section.columnconfigure(0, weight=1)

        ttk.Label(section, text="导出位置", style="Panel.TLabel").grid(row=0, column=0, sticky="w", columnspan=2)
        path_entry = ttk.Entry(section, textvariable=self.output_path)
        path_entry.grid(row=1, column=0, sticky="ew", pady=(7, 0), padx=(0, 8))
        ttk.Button(section, text="选择", command=self.choose_output_path).grid(row=1, column=1, sticky="e", pady=(7, 0))

    def _bind_events(self) -> None:
        self.preview_canvas.bind("<Configure>", lambda _event: self.refresh_preview())
        self.output_format.trace_add("write", lambda *_args: self._on_format_changed())

    def open_image(self) -> None:
        path = filedialog.askopenfilename(
            title="选择图片",
            filetypes=[
                ("图片文件", "*.jpg *.jpeg *.png *.webp *.avif *.bmp *.gif *.tif *.tiff *.ico *.ppm *.pgm *.pbm"),
                ("所有文件", "*.*"),
            ],
        )
        if not path:
            return

        try:
            image = Image.open(path)
            image = ImageOps.exif_transpose(image)
            image.load()
        except (UnidentifiedImageError, OSError) as exc:
            messagebox.showerror("导入失败", f"无法读取该图片：\n{exc}")
            return

        self.state_data = ImageState(path=Path(path), image=image)
        self._set_default_output_path()
        self._sync_custom_size_from_scale()
        self._update_info()
        self.refresh_preview()
        self.status_text.set("图片已导入，可以调整设置后导出")
        self._flash_preview_border()

    def choose_output_path(self) -> None:
        if not self.state_data:
            messagebox.showinfo("请先导入图片", "导出前需要先选择一张图片。")
            return

        output_format = self.output_format.get()
        extension = str(SUPPORTED_OUTPUT_FORMATS[output_format]["extension"])
        path = filedialog.asksaveasfilename(
            title="保存图片",
            defaultextension=extension,
            initialfile=self._default_output_name(),
            filetypes=[(f"{output_format} 图片", f"*{extension}"), ("所有文件", "*.*")],
        )
        if path:
            self.output_path.set(self._with_output_extension(Path(path)))

    def reset_settings(self) -> None:
        self.scale_percent.set(100)
        self.compression_preset.set("均衡推荐")
        self.quality_percent.set(int(COMPRESSION_PRESETS["均衡推荐"]["quality"]))
        self.output_format.set("AVIF" if self._format_supported("AVIF") else "WEBP")
        self.keep_ratio.set(True)
        if self.state_data:
            self._sync_custom_size_from_scale()
            self._set_default_output_path()
        else:
            self.custom_width.set("")
            self.custom_height.set("")
            self.output_path.set("")
        self.result_text.set("")
        self._update_labels()
        self.refresh_preview()
        self.status_text.set("设置已重置")

    def export_image(self) -> None:
        if not self.state_data:
            messagebox.showinfo("请先导入图片", "导出前需要先选择一张图片。")
            return

        output_path_text = self.output_path.get().strip()
        if not output_path_text:
            self.choose_output_path()
            output_path_text = self.output_path.get().strip()
            if not output_path_text:
                return

        try:
            target_size = self._target_size()
        except ValueError as exc:
            messagebox.showerror("尺寸无效", str(exc))
            return

        output_format = self.output_format.get()
        if not self._format_supported(output_format):
            messagebox.showerror(
                "格式暂不可用",
                self._unsupported_format_message(output_format),
            )
            return

        output_path = Path(self._with_output_extension(Path(output_path_text)))
        output_path.parent.mkdir(parents=True, exist_ok=True)

        try:
            converted = self._build_output_image(target_size, output_format)
            save_kwargs = self._save_options(output_format)
            converted.save(output_path, output_format, **save_kwargs)
        except OSError as exc:
            messagebox.showerror("导出失败", f"保存图片时出错：\n{exc}")
            return

        input_size = self.state_data.path.stat().st_size if self.state_data.path.exists() else 0
        output_size = output_path.stat().st_size
        ratio_text = self._file_ratio_text(input_size, output_size)
        self.result_text.set(f"已导出：{output_path}\n文件大小：{self._format_bytes(output_size)}{ratio_text}")
        self.status_text.set("导出完成")
        self._flash_preview_border([COLOR_GREEN, "#8fd5b5", COLOR_BORDER])

    def refresh_preview(self) -> None:
        self._update_labels()
        self.preview_canvas.delete("all")

        if not self.state_data:
            self._center_placeholder()
            return

        try:
            preview_image = self._build_preview_image()
        except ValueError:
            self._center_placeholder("请输入有效尺寸")
            return

        canvas_width = max(1, self.preview_canvas.winfo_width())
        canvas_height = max(1, self.preview_canvas.winfo_height())
        max_width = max(1, canvas_width - 36)
        max_height = max(1, canvas_height - 36)

        preview_image.thumbnail((max_width, max_height), Image.LANCZOS)
        self.preview_photo = ImageTk.PhotoImage(preview_image)
        shadow_left = canvas_width // 2 - preview_image.width // 2 + 6
        shadow_top = canvas_height // 2 - preview_image.height // 2 + 8
        self.preview_canvas.create_rectangle(
            shadow_left,
            shadow_top,
            shadow_left + preview_image.width,
            shadow_top + preview_image.height,
            fill="#d6dbe4",
            outline="",
        )
        self.preview_canvas.create_image(canvas_width // 2, canvas_height // 2, image=self.preview_photo, anchor=tk.CENTER)

    def _build_preview_image(self) -> Image.Image:
        assert self.state_data is not None
        target_size = self._target_size()
        image = self.state_data.image.copy()
        if image.size != target_size:
            image = image.resize(target_size, Image.LANCZOS)
        if image.mode not in ("RGB", "RGBA"):
            image = image.convert("RGBA")
        return image

    def _build_output_image(self, target_size: Tuple[int, int], output_format: str) -> Image.Image:
        assert self.state_data is not None
        image = self.state_data.image.copy()
        if image.size != target_size:
            image = image.resize(target_size, Image.LANCZOS)

        if output_format in {"JPEG", "BMP"}:
            image = self._flatten_to_rgb(image)
        elif output_format == "GIF":
            image = image.convert("P", palette=Image.ADAPTIVE)
        elif output_format in {"AVIF", "PNG", "WEBP", "TIFF"}:
            if image.mode == "P":
                image = image.convert("RGBA")
        return image

    def _flatten_to_rgb(self, image: Image.Image) -> Image.Image:
        if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
            rgba = image.convert("RGBA")
            background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            background.alpha_composite(rgba)
            return background.convert("RGB")
        return image.convert("RGB")

    def _target_size(self) -> Tuple[int, int]:
        if not self.state_data:
            raise ValueError("请先导入图片。")

        original_width, original_height = self.state_data.image.size
        width_text = self.custom_width.get().strip()
        height_text = self.custom_height.get().strip()

        if width_text or height_text:
            try:
                width = int(width_text) if width_text else 0
                height = int(height_text) if height_text else 0
            except ValueError as exc:
                raise ValueError("宽度和高度必须是数字。") from exc

            if self.keep_ratio.get():
                if width > 0 and height <= 0:
                    height = round(width * original_height / original_width)
                elif height > 0 and width <= 0:
                    width = round(height * original_width / original_height)
                elif width > 0 and height > 0:
                    height = round(width * original_height / original_width)

            if width <= 0 or height <= 0:
                raise ValueError("宽度和高度都必须大于 0。")
            return width, height

        scale = max(1, self.scale_percent.get()) / 100
        return max(1, round(original_width * scale)), max(1, round(original_height * scale))

    def _save_options(self, output_format: str) -> Dict[str, object]:
        quality = int(self.quality_percent.get())
        preset = COMPRESSION_PRESETS.get(self.compression_preset.get(), COMPRESSION_PRESETS["均衡推荐"])
        if output_format == "AVIF":
            return {
                "quality": quality,
                "speed": int(preset["avif_speed"]),
                "subsampling": str(preset["avif_subsampling"]),
            }
        if output_format == "JPEG":
            return {
                "quality": quality,
                "optimize": True,
                "progressive": True,
                "subsampling": int(preset["jpeg_subsampling"]),
            }
        if output_format == "WEBP":
            return {"quality": quality, "method": 6}
        if output_format == "PNG":
            return {"optimize": True, "compress_level": 9}
        if output_format == "TIFF":
            return {"quality": quality, "compression": "tiff_lzw"}
        if output_format == "GIF":
            return {"optimize": True}
        return {}

    def _on_scale_changed(self) -> None:
        self._sync_custom_size_from_scale()
        self.refresh_preview()

    def _on_quality_changed(self) -> None:
        self._update_labels()

    def _on_preset_changed(self) -> None:
        preset = COMPRESSION_PRESETS.get(self.compression_preset.get(), COMPRESSION_PRESETS["均衡推荐"])
        self.quality_percent.set(int(preset["quality"]))
        self._update_labels()

    def _on_format_changed(self) -> None:
        self._update_quality_state()
        self._update_format_hint()
        if self.state_data and self.output_path.get().strip():
            self.output_path.set(self._with_output_extension(Path(self.output_path.get().strip())))

    def _on_custom_size_changed(self, source: str = "") -> None:
        if not self.state_data:
            return
        if self.keep_ratio.get() and source:
            original_width, original_height = self.state_data.image.size
            try:
                if source == "width" and self.custom_width.get().strip():
                    width = int(self.custom_width.get())
                    self.custom_height.set(str(max(1, round(width * original_height / original_width))))
                elif source == "height" and self.custom_height.get().strip():
                    height = int(self.custom_height.get())
                    self.custom_width.set(str(max(1, round(height * original_width / original_height))))
            except ValueError:
                pass
        self.refresh_preview()

    def _sync_custom_size_from_scale(self) -> None:
        if not self.state_data:
            return
        width, height = self.state_data.image.size
        scale = max(1, self.scale_percent.get()) / 100
        self.custom_width.set(str(max(1, round(width * scale))))
        self.custom_height.set(str(max(1, round(height * scale))))

    def _set_default_output_path(self) -> None:
        if not self.state_data:
            return
        self.output_path.set(str(self.state_data.path.with_name(self._default_output_name())))

    def _default_output_name(self) -> str:
        if not self.state_data:
            return "converted.jpg"
        output_format = self.output_format.get()
        extension = str(SUPPORTED_OUTPUT_FORMATS[output_format]["extension"])
        return f"{self.state_data.path.stem}_converted{extension}"

    def _with_output_extension(self, path: Path) -> str:
        output_format = self.output_format.get()
        extension = str(SUPPORTED_OUTPUT_FORMATS[output_format]["extension"])
        return str(path.with_suffix(extension))

    def _format_supported(self, output_format: str) -> bool:
        Image.init()
        if output_format == "AVIF":
            return ".avif" in Image.registered_extensions() or output_format in Image.SAVE
        return output_format in Image.SAVE or output_format in {"BMP", "GIF", "JPEG", "PNG", "TIFF", "WEBP"}

    def _unsupported_format_message(self, output_format: str) -> str:
        if output_format == "AVIF":
            return (
                "当前 Python 环境还没有启用 AVIF。\n\n"
                "请在本项目目录运行：\n"
                "pip install -r requirements.txt\n\n"
                "安装后重新启动程序即可使用 AVIF 高效压缩。"
            )
        return f"当前 Python 环境不支持导出 {output_format}。"

    def _update_info(self) -> None:
        if not self.state_data:
            self.info_text.set("未导入图片")
            return
        image = self.state_data.image
        file_size = self._format_bytes(self.state_data.path.stat().st_size) if self.state_data.path.exists() else "未知"
        self.info_text.set(f"{image.width} x {image.height}px · {image.format or self.state_data.path.suffix.upper()} · {file_size}")

    def _update_labels(self) -> None:
        self.scale_value_label.configure(text=f"{self.scale_percent.get()}%")
        self.quality_value_label.configure(text=f"{self.quality_percent.get()}%")
        preset = COMPRESSION_PRESETS.get(self.compression_preset.get(), COMPRESSION_PRESETS["均衡推荐"])
        self.preset_hint_label.configure(text=str(preset["hint"]))
        self._update_quality_state()
        self._update_format_hint()

    def _update_quality_state(self) -> None:
        output_format = self.output_format.get()
        supports_quality = bool(SUPPORTED_OUTPUT_FORMATS[output_format]["supports_quality"])
        state = tk.NORMAL if supports_quality else tk.DISABLED
        self.quality_scale.configure(state=state)

    def _update_format_hint(self) -> None:
        output_format = self.output_format.get()
        if output_format == "AVIF":
            if self._format_supported("AVIF"):
                text = "AVIF 是当前推荐的高效压缩格式，适合照片和网页图片。"
            else:
                text = "AVIF 需要安装 pillow-avif-plugin；运行 pip install -r requirements.txt 后可用。"
        elif output_format == "WEBP":
            text = "WEBP 兼容性较好，压缩率通常优于 JPEG。"
        elif output_format == "JPEG":
            text = "JPEG 兼容性最好，适合不需要透明背景的照片。"
        elif output_format == "PNG":
            text = "PNG 适合透明图、截图和文字边缘明显的图片。"
        else:
            text = ""
        self.format_hint_label.configure(text=text)

    def _center_placeholder(self, text: str = "点击右上角“导入图片”") -> None:
        self.preview_canvas.delete("placeholder")
        width = max(1, self.preview_canvas.winfo_width())
        height = max(1, self.preview_canvas.winfo_height())
        self.preview_canvas.create_text(
            width // 2,
            height // 2,
            text=text,
            fill=COLOR_MUTED,
            font=(FONT_FAMILY, 13),
            tags=("placeholder",),
        )

    def _flash_preview_border(self, colors: Optional[list[str]] = None, step: int = 0) -> None:
        sequence = colors or [COLOR_BLUE, "#76b7ff", COLOR_BORDER]
        if step >= len(sequence):
            self.preview_canvas.configure(highlightbackground=COLOR_BORDER)
            return
        self.preview_canvas.configure(highlightbackground=sequence[step])
        self.after(90, lambda: self._flash_preview_border(sequence, step + 1))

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


def main() -> None:
    enable_high_dpi_awareness()
    app = ImageConverterApp()
    app.mainloop()


if __name__ == "__main__":
    main()
