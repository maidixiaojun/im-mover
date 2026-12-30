# vendor/dws.exe — 不提交进仓库（61MB，见 .gitignore）
# GitHub Actions 构建时从官方 Releases 下载 v1.0.74 并校验 SHA256 后再打包。
# 本地手动打包时，把下载好的 dws.exe 放到本目录即可。
# 版本：dws v1.0.74（Windows amd64）
# 详情与 SHA256 见 vendor/dws-VERSION.txt。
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
