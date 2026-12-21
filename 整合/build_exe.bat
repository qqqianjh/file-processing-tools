@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".build_venv\Scripts\python.exe" (
    python -m venv .build_venv
)

".build_venv\Scripts\python.exe" -m pip install pyinstaller -r requirements.txt
".build_venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile --windowed --name "文件处理工具整合" --hidden-import=image_converter_app --hidden-import=pdf_compressor_app --hidden-import=pdf_merge_crop_app --hidden-import=pillow_avif --collect-all fitz launcher_app.py

echo.
echo 打包完成：dist\文件处理工具整合.exe
pause
