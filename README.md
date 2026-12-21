# 文件处理工具整合（File Processing Tools）

基于 Python + Tkinter 的 Windows 桌面文件处理工具集，整合了以下三个独立工具并提供统一启动入口与单文件 `.exe` 打包脚本：

1. **图片压缩与格式转换**（`图片格式压缩与格式转换/`）
   - 支持导入 JPG、PNG、WEBP、AVIF、BMP、GIF、TIFF、ICO 等格式（自动处理 EXIF 方向）。
   - 支持按百分比缩放或自定义宽高（可选保持比例）、多种压缩方案与质量调节。
   - 支持导出为 AVIF、JPEG、PNG、WEBP、BMP、TIFF、GIF（AVIF 依赖 `pillow-avif-plugin`）。

2. **PDF 文件压缩**（`PDF文件压缩/`）
   - 支持无损优化、均衡推荐、高压缩、扫描件优先四种方案。
   - 基于 PyMuPDF 进行基础压缩与图片重采样，并可自动调用本机已安装的 `qpdf` 与 `Ghostscript` 作为增强引擎，自动对比并导出体积最小且可打开的结果。
   - 支持转灰度、移除元数据/内嵌附件、线性化及保留较小文件。

3. **PDF 整合与裁剪**（`PDF整合-裁剪/`）
   - 支持多选导入未加密 PDF，异步渲染缩略图。
   - 文件列表支持拖拽排序与拖入移除区域删除；页面视图支持拖拽调序、筛选标记不导出页面，以及通过卡片间隙分界线拆分 PDF。

4. **统一入口与打包**（`整合/`）
   - `launcher_app.py`：统一卡片式启动界面，自动检测依赖状态。
   - `build_exe.bat` / `文件处理工具整合.spec`：基于 PyInstaller 打包为 Windows 单文件无控制台 `.exe`。

## 直接使用（Windows）

前往本仓库 **Releases** 页面下载 `v1.0.0` 版本的 `file-processing-tools-v1.0.0.exe`（即 `文件处理工具整合.exe`），双击即可运行，无需安装 Python 环境。

## 源码运行

```bash
cd 整合
pip install -r requirements.txt
python launcher_app.py
```

也可以进入任意子工具目录，安装对应 `requirements.txt` 后运行各自的 `run_app.bat` 或 Python 脚本。
