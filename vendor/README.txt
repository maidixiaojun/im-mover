# vendor/dws.exe — 已内置（2026-12-30 钉住）
# 版本：dws v1.0.74（Windows amd64）
# 详情与 SHA256 见 vendor/dws-VERSION.txt。
# build_windows.bat 与 GitHub Actions 工作流会在 vendor/dws.exe 存在时把它一起打进 IM-Mover.exe。
#
# 如果本目录没有 dws.exe（例如重新拉取仓库后未下载），手动下载步骤：
#   1. 打开 https://github.com/DingTalk-Real-AI/dingtalk-workspace-cli/releases/tag/v1.0.74
#   2. 下载 dws-windows-amd64.zip（约 26 MB）
#   3. 同时下载同页的 checksums.txt，核对其中 dws-windows-amd64.zip 的 SHA256
#      应为 b61268695ba8dd4876184a714916187dab6353853eb1ec0650a5ce89a1feff86
#   4. 解压，把里面的 dws.exe 放到本目录（vendor/dws.exe），再更新 dws-VERSION.txt
# 首次使用前（Windows 上）仍需跑 `dws auth login` 扫码登录，
# 且组织管理员需先在 open-dev.dingtalk.com 开通 CLI Access。
# dws.exe 本身约 61 MB，打包后 IM-Mover.exe 会相应变大，这是正常的。
