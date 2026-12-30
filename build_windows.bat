@echo off
REM ============================================================
REM IM 搬运工具 v0.1 — Windows 打包脚本（本地备用）
REM 首选构建方式是 GitHub Actions（.github/workflows/build-windows.yml），
REM 它在云端 Windows runner 上自动完成：测试 -> PyInstaller -> 冒烟测试
REM -> Inno Setup 安装包 -> 上传产物。本脚本只在没有 GitHub 仓库时用。
REM 必须在 Windows 电脑上运行（本 Linux VM 上无法打包/测试 exe）。
REM
REM 重复打包时的跳过逻辑（本脚本只影响“本地打包这台电脑”，
REM 与最终安装包无关——安装包里的 IM-Mover.exe 是 PyInstaller 单文件，
REM Python 3.12 和 pyautogui 等类库都打在它里面，安装时不会在用户
REM 电脑上装 Python 或类库，所以安装程序那边没有这一步可跳）：
REM   1) 已装包版本与 requirements.txt 钉死的版本相同 -> 跳过安装；
REM   2) 已装包版本不同 -> 询问是否覆盖安装为钉死版本；拒绝则警告并停止构建；
REM   3) 有 conda 时询问是否新建/使用 im-mover 环境（python=3.12）；
REM   4) 非交互运行（没有用户输入）时：不问 conda（用当前 Python），
REM      版本不同时默认覆盖安装为钉死版本（直接回车也是这个默认）。
REM 步骤：
REM   1. 安装 Python 3.12（勾选 Add to PATH）
REM   2. 检查并按需安装 requirements.txt（见上）
REM   3. vendor\dws.exe 不提交进仓库。本地打包前先按 vendor\README.txt
REM      手动下载 v1.0.74 放到 vendor\dws.exe；GitHub Actions 会自动下载校验。
REM   4. 双击运行本脚本，产物在 dist\IM-Mover.exe
REM   5. （可选）装 Inno Setup 后跑 ISCC.exe installer.iss，
REM      得到离线安装包 dist\IM-Mover-Setup.exe
REM ============================================================
setlocal EnableDelayedExpansion
cd /d %~dp0

python --version || (echo 未找到 python，请先安装 Python 3.12 并勾选 Add to PATH & pause & exit /b 1)

REM ---- Python 版本提示（只提示，不强制停止）----
python -c "import sys; exit(0 if sys.version_info[:2]==(3, 12) else 1)" >nul 2>&1
if !ERRORLEVEL! NEQ 0 (
  echo 警告：当前 Python 不是 3.12，钉死的版本是 Python 3.12。
  echo 其他版本可能也能打包，但未验证，建议用 3.12 或 conda 环境。
)

REM ---- conda：有则询问是否新建/使用 im-mover 环境 ----
set PYEXE=python
conda --version >nul 2>&1
if !ERRORLEVEL! EQU 0 (
  echo 检测到 conda。
  set /p CONDA_CHOICE=是否在新建的 conda 环境 im-mover (python=3.12) 里安装? (Y/N，直接回车=否):
  if /i "!CONDA_CHOICE!"=="Y" (
    conda env list | findstr /C:"im-mover" >nul 2>&1
    if !ERRORLEVEL! NEQ 0 (
      echo 正在创建 conda 环境 im-mover (python=3.12)...
      call conda create -n im-mover python=3.12 -y || (echo 创建 conda 环境失败 & pause & exit /b 1)
    ) else (
      echo conda 环境 im-mover 已存在，直接使用，不重新创建。
    )
    set PYEXE=conda run -n im-mover python
    echo 将使用 conda 环境 im-mover 里的 Python 打包。
  ) else (
    echo 不使用 conda，用当前 Python。
  )
) else (
  echo 未检测到 conda，用当前 Python。
)

REM ---- 依赖检查：版本相同跳过，不同则询问是否覆盖 ----
if not exist install_check.py (
  echo 警告：找不到 install_check.py，改用 pip install -r requirements.txt 全量安装。
  !PYEXE! -m pip install -r requirements.txt || (echo pip 安装失败 & pause & exit /b 1)
  goto :after_deps
)
!PYEXE! install_check.py --check requirements.txt
set CHECK_RC=!ERRORLEVEL!
!PYEXE! install_check.py --install-list requirements.txt > "%TEMP%\im-mover-pip.txt"
if !CHECK_RC! EQU 2 (
  echo.
  echo 有已装包的版本与 requirements.txt 钉死的版本不同（见上面 status=mismatch 的行）。
  set /p OVERWRITE=是否覆盖安装为钉死的版本? (Y=覆盖安装 / N=拒绝并停止构建，直接回车=覆盖安装):
  if /i "!OVERWRITE!"=="N" (
    echo.
    echo 警告：你拒绝了覆盖安装。已装包的版本与钉死版本不一致，
    echo 继续用这个环境打包可能失败，或打出的程序在真机上无法正常使用。
    echo 构建已停止。请改用 conda 环境 im-mover 或手动装好钉死版本后再试。
    pause
    exit /b 1
  )
)
set NEED_SIZE=0
for %%A in ("%TEMP%\im-mover-pip.txt") do set NEED_SIZE=%%~zA
if !NEED_SIZE! GTR 0 (
  echo 需要安装/覆盖的包：
  type "%TEMP%\im-mover-pip.txt"
  !PYEXE! -m pip install -r "%TEMP%\im-mover-pip.txt" || (echo pip 安装失败 & pause & exit /b 1)
) else (
  echo 全部依赖已是钉死的版本，跳过 pip 安装。
)
:after_deps

REM ---- dws：已下载就一起打进去，没有就只打程序本体 ----
REM hidden imports：pynput 的 Windows 后端打包时不会被静态分析发现，
REM 不加的话自动录制在真机上第一次用就 ImportError。
set HIDDEN=--hidden-import=pynput.keyboard --hidden-import=pynput.mouse --hidden-import=pynput.keyboard._win32 --hidden-import=pynput.mouse._win32
if exist vendor\dws.exe (
  echo 检测到 vendor\dws.exe，将一并打包。
  !PYEXE! -m PyInstaller --onefile --windowed --name IM-Mover %HIDDEN% --add-binary "vendor\dws.exe;." app.py
) else (
  echo 未检测到 vendor\dws.exe，将只打包程序本体；dws 需首次运行时另行安装。
  echo 手动下载步骤见 vendor\README.txt（v1.0.74，校验 SHA256）。
  !PYEXE! -m PyInstaller --onefile --windowed --name IM-Mover %HIDDEN% app.py
)
echo.
echo 打包完成：dist\IM-Mover.exe
echo 冒烟测试：dist\IM-Mover.exe --smoke-test
echo 首次运行前请先在命令行跑：dws auth login
pause
