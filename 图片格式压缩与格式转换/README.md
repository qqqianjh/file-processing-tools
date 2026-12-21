# 图片压缩与格式转换工具

这是一个基于 Python 的桌面图片处理工具，提供完整 UI 界面，可导入常见图片格式，调整输出尺寸、压缩质量，并选择导出格式。

## 功能

- 导入 JPG、PNG、WEBP、BMP、GIF、TIFF、ICO 等 Pillow 支持的图片格式
- 按百分比缩放图片尺寸
- 自定义输出宽度和高度，并可保持宽高比例
- 提供高清优先、均衡推荐、高压缩三种压缩方案
- 调整 AVIF、JPEG、WEBP、TIFF 输出质量
- 导出为 AVIF、JPEG、PNG、WEBP、BMP、TIFF、GIF
- 导出后显示文件大小变化

## 压缩建议

- 照片类图片优先尝试 AVIF，通常能在清晰度接近的情况下进一步减小文件。
- 如果对方环境不支持 AVIF，再选择 WEBP；WEBP 的兼容性通常比 AVIF 更好。
- 如果必须兼容旧系统或旧软件，选择 JPEG，并使用“均衡推荐”或“高清优先”。
- PNG 更适合透明图、图标、截图和文字边缘明显的图片；照片转 PNG 往往不会变小。
- 不建议一味降低质量值，通常先选择更合适的格式，再微调质量更稳。

## 运行方式

Windows 下可以直接双击：

```text
run_app.bat
```

也可以在命令行运行：

```bash
python image_converter_app.py
```

如果缺少 Pillow：

```bash
pip install -r requirements.txt
```

AVIF 高效压缩依赖 `pillow-avif-plugin`。安装依赖后重新启动程序，即可在输出格式里使用 AVIF。
