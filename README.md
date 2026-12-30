# IM 搬运工具 v0.1（Windows 桌面 MVP）

把 IM1（只能走 GUI 的企业 IM）置顶群里的搜索结果，逐条搬到钉钉置顶群，并 @ 指定的人。

## v0.1 能做什么

- **启动确认**：打开 exe 先问你——使用当前录制 / 重新录制 / 上传参考视频。
- **录制（分步，不是视频转代码）**：在 Windows 上操作一遍 IM1，录制器记下每一步
  `click / type / hotkey / wait / scroll / copy`，存到 `data/recording.json`。
  也可以在“录制”页手动添加/删除步骤。IM1 界面变了，重新录一遍即可。
- **参考视频**：可以上传一个操作录像，存在 `data/recordings/`，程序里能打开看。
  视频只是给人看的参考，**不会自动转成自动化步骤**。
- **配置**：IM1 程序路径、置顶群名、搜索筛选（类型/日期/指定人员）、
  钉钉群名、@ 人手机号、发送间隔、每批条数，存在 `data/config.json`，
  钉钉群/@ 人变了随时改，不用重录。管理页随时能改，重启程序也会先问你要不要改。
- **提取**：回放录制步骤，每到 `copy` 步骤就读剪贴板，去重后写 `data/results.jsonl`。
  去重键是 `时间+发送人+正文前200字` 的哈希；连续 2 页没有新条目就判定到底。
- **发送**：用官方 dws CLI（钉钉 Workspace CLI）逐条发钉钉群，
  默认 dry-run（只打印命令不真发），支持重试 3 次、2–3 秒间隔+随机抖动、
  `sent.log` 记录 openTaskId/messageId、断点续发（已发的跳过）。
- **dws 内置**：打包时把 `vendor/dws.exe` 一起打进 exe；没有的话首次运行时提示安装。

## 离线安装（傻瓜式，2026-12-30 钉住的包）

**你要做的只有四步：下载安装包 → 双击安装 → 打开 exe → 录制 → 配置 → 投产使用。**
安装时不需要联网，也不需要你装 Python、pip、PyInstaller、dws——这些都已经打进安装包了。

1. 从 GitHub Actions 产物页下载 `IM-Mover-Setup.exe`
   （仓库 → Actions → 最新一次 Build Windows installer → Artifacts 里的
   `IM-Mover-Setup.exe-windows`）。
2. 双击 `IM-Mover-Setup.exe`，一路“下一步”，装到 `C:\Program Files\IM-Mover\`，
   桌面会多一个“IM搬运工具”快捷方式。
3. 双击桌面快捷方式打开 exe，启动时先选：使用当前录制 / 重新录制 / 上传参考视频。
4. “配置”页填 IM1 置顶群名、搜索筛选、钉钉群名、@ 人手机号，保存；
   “录制”页录一遍 IM1 操作；“运行”页先提取、检查 `data/results.jsonl`、
   再发送到钉钉。之后 IM1 界面变了重新录制，钉钉群/@ 人变了只改配置。

**安装包里有什么（截止 2026-12-30）：**
- `IM-Mover.exe`：PyInstaller 打包，内含 Python 3.12 运行时 + tkinter 界面
  + pyautogui 0.9.54、pyperclip 1.11.0、pynput 1.8.2（精确钉死，见 requirements.txt）
- `dws.exe`：钉钉官方 Workspace CLI v1.0.74（Windows amd64），
  ZIP SHA256 `b61268695ba8dd4876184a714916187dab6353853eb1ec0650a5ce89a1feff86`，
  dws.exe 本身 SHA256 `1e6c9d372ea11d3bc7ef8af900d44e3c7fff86b9839d9a1469f0435c702427e3`，
  详情见 `vendor/dws-VERSION.txt`。打包用 PyInstaller 6.22.3。
- `data/` 空目录结构（config.json / recording.json / results.jsonl / logs / recordings），
  首次运行自动创建。

**安装后仍需你自己做、安装包做不了的事：**
- 首次用钉钉发送前，在命令行跑一次 `dws auth login` 扫码登录（dws 的 token 存在本机，
  不能随安装包带走）；组织管理员需先在 open-dev.dingtalk.com 开通 CLI Access。
- @ 人参数：安装包里的 dws 是原版官方二进制，未改过。@ 的参数名以你真机上
  `dws chat +send-to-group --help` 的输出为准，见 README 下面的说明。

**云端 Windows runner 验证了什么、没验证什么：**
- 验证了：GitHub Actions 的 windows-latest runner 上，单元测试通过、
  PyInstaller 能打出 `dist\IM-Mover.exe`、该 exe 的 `--help` 和 `--smoke-test`
  能无界面跑通并返回 0、Inno Setup 能打出 `dist\IM-Mover-Setup.exe`、
  内置的 `vendor\dws.exe` 在 Windows runner 上能跑 `--help`。
  （`--smoke-test` 只加载配置/录制、构造 dws 命令做 dry-run，不真发、不开 GUI。）
- 没验证：真实 IM1 客户端的登录与复制、真实钉钉组织的登录与群发、
  @ 参数的实际效果、安装包在真实 Win 桌面上的双击安装与运行。
  这些只能在有企业 IM / 钉钉账号的 Windows 真机上验证，本 Linux 云虚拟机做不到，
  也没有假装做到。

## v0.1 不能做什么（先说清楚，别踩坑）

1. **视频不能自动生成自动化**。上传录像只是参考，回放靠的是你录下来的步骤清单。
   如果有人说“传个视频就能自动点”，那是假的。
2. **IM1 的 GUI 提取很脆**。IM1 升级、换分辨率、改缩放比例，都可能让旧步骤失效，
   失效时就重新录制。聊天区是自绘界面时，剪贴板复制是主要手段，读不到控件文本是正常的。
3. **Windows exe 在这台 Linux 云虚拟机上建不出来、也测不了**。
   `build_windows.bat` 必须在用户的 Windows 电脑上跑；本机只测了核心逻辑（见下）。
4. **@ 人参数还没在真机上核实**。主命令
   `dws chat +send-to-group --group "<群名>" --content "<内容>" --yes --format json`
   是公开资料里的写法，但它是否支持 @、@ 的参数名是什么，
   必须在 Windows 上跑 `dws chat +send-to-group --help` 确认。
   代码里主命令默认不带任何 @ 参数，也没有编造一个 @ 参数。
   如果 CLI 不暴露 @，就改用 `dws api` 直接调钉钉群发 OpenAPI 传 `atUsers`，
   具体命令以 `dws api --help` 和钉钉开放平台文档为准。
5. **没有做 IM1/钉钉的端到端真机测试**。那一步必须在用户的 Win 电脑上做。

## 在 Windows 上怎么用（一步一步）

**首选：上面“离线安装”里的傻瓜式安装包。** 下面是本地手动打包的备用流程，
只在没有 GitHub Actions 产物时用。

### 准备（手动打包才需要）
1. 在 Windows 上装 Python 3.11+（勾选 Add to PATH），解压本项目。
2. `pip install -r requirements.txt`，再 `pip install pyinstaller`。
3. 装 dws：PowerShell 里跑
   `irm https://raw.githubusercontent.com/DingTalk-Real-AI/dingtalk-workspace-cli/main/scripts/install.ps1 | iex`
   然后 `dws auth login` 扫码登录。
   注意：组织管理员需先在 open-dev.dingtalk.com 开通 CLI Access；
   dws 的 token 是 PBKDF2 + AES-256-GCM 加密存本地、绑定设备 MAC。
4. （可选）把 `dws.exe` 复制到 `vendor\dws.exe`，打包时会一起打进去。

### 打包
双击 `build_windows.bat`，产物在 `dist\IM-Mover.exe`。把 exe 和 `data\` 一起拷到要用的电脑上。

### 第一次跑
1. 双击 exe，启动时选“重新录制”或“上传参考视频”。
2. “配置”页填：IM1 置顶群名、搜索筛选、钉钉群名、@ 人手机号，保存。
3. “录制”页点“开始自动录制”，去 IM1 里操作一遍：
   打开置顶群 → 点群搜索 → 设筛选 → 输指定人员 → 逐条复制 → 翻页，
   回来点“停止并保存”。没有 pynput 时改用手动添加步骤。
4. “运行”页点“1. 回放录制并提取”，打开 `data/results.jsonl` 检查一遍，
   删掉错的、确认格式。
5. 先保持 dry-run 开着点“2. 发送到钉钉”，看日志里的命令对不对；
   确认无误后关掉 dry-run，再点一次真发。先发 3–5 条验证 @ 和群都对，
   再发整批。

### 以后 UI/人员变了
- IM1 界面变了：启动时选“重新录制”，或在“录制”页重新录。
- 钉钉群/@ 人变了：“配置”页改完保存，重启程序即可，不用重录。
- 参考视频：随时在“录制”页上传新的，旧的会被新文件覆盖（同名时）。

## 项目结构

```
app.py            tkinter 界面（启动确认 + 录制/配置/运行/日志 四页；--smoke-test 无界面冒烟测试）
config.py         配置读写 + 校验（data/config.json）
recorder.py       分步录制（pynput 自动录 / 手动加步骤），存 data/recording.json
replay.py         回放引擎；RealDriver（Windows）/ MockDriver（测试）
extractor.py      剪贴板去重 + 写 results.jsonl + 翻页到底判断
dws_sender.py     dws 命令构造、手机号解析 userId、dry-run/重试/断点续发
storage.py        data/ 路径、jsonl、日志、参考视频存放
build_windows.bat Windows 本地打包（PyInstaller；首选 GitHub Actions，见下）
installer.iss     Inno Setup 离线安装脚本（Windows runner 上编译出 IM-Mover-Setup.exe）
.github/workflows/build-windows.yml  云端 Windows 构建：测试 -> 打包 -> 冒烟测试 -> 安装包 -> 上传产物
tests/test_core.py 核心逻辑测试 + --smoke-test / --help 测试（Linux 可跑）
data/             config.json / recording.json / results.jsonl / recordings/ / logs/
vendor/           dws.exe（v1.0.74，已内置，见 vendor/dws-VERSION.txt）+ wheels 说明
```

## 本机（Linux）验证结果

- `python -m py_compile`：全部 .py 文件通过。
- `python -m unittest discover -s tests -v`：核心逻辑（去重、配置校验、
  dws 命令构造、步骤解析、断点续发）+ 新增的 `--smoke-test` / `--help` 测试均已覆盖，
  见交付报告。
- `python app.py --smoke-test`：Linux 上直接跑通，返回 0，输出 SMOKE-TEST OK（不打开 GUI）。
- dws：已下载官方 v1.0.74 的 `dws-windows-amd64.zip`，SHA256 与官方 checksums.txt 一致，
  解压后 `dws.exe` 经 `file` 确认为 PE32+ x86-64 Windows 程序，未在 Linux 上执行。
- 未验证（必须在 Windows 真机 / 云端 Windows runner 上做）：tkinter 界面实际显示、pynput 自动录制、
  pyautogui 回放点击、IM1 真实复制、dws 真实登录/发送/@ 参数、exe 打包与运行、
  Inno Setup 安装包的双击安装。其中“打包 + 冒烟测试 + 安装包构建”已交给
  GitHub Actions 的 Windows runner（见 .github/workflows/build-windows.yml），
  但 runner 上同样不验证真实 IM1 / 钉钉账号。
