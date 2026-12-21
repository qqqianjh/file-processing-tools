# 文件处理工具整合

这个文件夹汇总了三个已经实现的功能：

1. 图片压缩与格式转换
2. PDF 文件压缩
3. PDF 整合与裁剪

## 使用方式

双击 `run_app.bat`，在弹出的选择窗口中点击需要使用的功能。

如果使用已经打包好的 Windows 可执行文件，直接双击：

```bat
dist\文件处理工具整合.exe
```

如果提示缺少依赖，先在当前文件夹运行：

```bat
pip install -r requirements.txt
```

## 文件说明

- `launcher_app.py`：统一功能选择入口。
- `image_converter_app.py`：图片压缩与格式转换功能。
- `pdf_compressor_app.py`：PDF 文件压缩功能。
- `pdf_merge_crop_app.py`：PDF 整合与裁剪功能。
- `requirements.txt`：三个功能合并后的依赖清单。
- `run_app.bat`：Windows 一键启动脚本。
- `build_exe.bat`：重新打包 Windows `.exe` 的脚本。
- `dist/文件处理工具整合.exe`：已经生成的 Windows 可执行文件。

原来的三个项目文件夹没有被修改。
