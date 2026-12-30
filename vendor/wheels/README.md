# vendor/wheels/ — 说明（不提交 wheel 文件）

离线安装的意思是：最终用户拿到 IM-Mover-Setup.exe 后，安装时**不需要联网**。
Python 运行时和第三方包已经由 PyInstaller 打进 IM-Mover.exe，dws.exe 也已随包附带，
安装程序只做复制文件 + 建快捷方式。

但这不等于构建时也不联网。构建（GitHub Actions 的 Windows runner）仍需联网一次，
用来下载 Python 包。离线的是**安装**，不是**构建**。

为保证“截止 2026-12-30 的包”可复现：
- requirements.txt 已全部钉死精确版本（pyautogui / pyperclip / pynput / pyinstaller）。
- .github/workflows/build-windows.yml 里对 pip 启用了缓存：
  actions/setup-python 的 cache: 'pip'，按 requirements.txt 的哈希做缓存键。
  同一版本重复构建时直接用缓存，不重新下载；换版本后缓存失效，重新下载。
- 不要把 .whl 文件提交进本目录：它们体积大、平台相关，且缓存已能解决重复下载问题。
  如需完全离线的构建机（构建机本身也不联网），才需要提前在联网机上跑
  pip download -r requirements.txt -d vendor/wheels/，再把整个目录拷到构建机上，
  并在构建时用 pip install --no-index --find-links vendor/wheels/。
  本项目默认不走这条路，因为 GitHub Actions runner 本身就是联网的云端 Windows 环境。
