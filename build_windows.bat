@echo off
REM ============================================================
REM IM 搬运工具 v0.1 — Windows 打包脚本（本地备用）
REM 首选构建方式是 GitHub Actions（.github/workflows/build-windows.yml），
REM 它在云端 Windows runner 上自动完成：测试 -> PyInstaller -> 冒烟测试
REM -> Inno Setup 安装包 -> 上传产物。本脚本只在没有 GitHub 仓库时用。
REM 必须在 Windows 电脑上运行（本 Linux VM 上无法打包/测试 exe）。
REM 步骤：
REM   1. 安装 Python 3.12（勾选 Add to PATH）
REM   2. pip install -r requirements.txt
REM   3. pip install pyinstaller==6.22.3
REM   4. vendor\dws.exe 不提交进仓库。本地打包前先按 vendor\README.txt
REM      手动下载 v1.0.74 放到 vendor\dws.exe；GitHub Actions 会自动下载校验。
REM   5. 双击运行本脚本，产物在 dist\IM-Mover.exe
REM   6. （可选）装 Inno Setup 后跑 ISCC.exe installer.iss，
REM      得到离线安装包 dist\IM-Mover-Setup.exe
REM ============================================================
setlocal
cd /d %~dp0
python --version || (echo 未找到 python，请先安装 Python 3.12 并勾选 Add to PATH & pause & exit /b 1)
pip install -r requirements.txt
pip install pyinstaller==6.22.3
if exist vendor\dws.exe (
  echo 检测到 vendor\dws.exe，将一并打包。
  pyinstaller --onefile --windowed --name IM-Mover --add-binary "vendor\dws.exe;." app.py
) else (
  echo 未检测到 vendor\dws.exe，将只打包程序本体；dws 需首次运行时另行安装。
  pyinstaller --onefile --windowed --name IM-Mover app.py
)
echo.
echo 打包完成：dist\IM-Mover.exe
echo 冒烟测试：dist\IM-Mover.exe --smoke-test
echo 首次运行前请先在命令行跑：dws auth login
pause
