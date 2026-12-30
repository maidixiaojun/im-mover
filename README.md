# IM 搬运工具 v0.1（Windows 桌面 MVP）

把 IM1（只能走 GUI 的企业 IM）置顶群里的搜索结果，逐条搬到钉钉置顶群，并 @ 指定的人。

**当前可下载的版本：2026-12-30 构建，提交 2183dbe，GitHub Actions 运行 #10 成功（2 分 30 秒）。**
下载地址：https://github.com/maidixiaojun/im-mover/actions/runs/52721817968 ，页面底部 Artifacts 里有两个产物：`IM-Mover-Setup.exe-windows`（59 MB，离线安装包）和 `IM-Mover.exe-windows`（38 MB，单个 exe）。
仓库是私有仓库，下载需要登录有该仓库权限的 GitHub 账号。

## v0.1 能做什么

- **启动确认**：打开 exe 先问你——使用当前录制 / 重新录制 / 上传参考视频。
- **录制（分步，不是视频转代码）**：在 Windows 上操作一遍 IM1，录制器把每一步记成步骤清单，存到 `data/recording.json`。也可以在“录制”页手动添加/删除步骤。IM1 界面变了，重新录一遍即可。
- **参考视频**：可以上传一个操作录像，存在 `data/recordings/`，程序里能打开看。视频只是给人看的参考，**不会自动转成自动化步骤**。
- **配置**：IM1 程序路径、置顶群名、搜索筛选（类型/日期/指定人员）、钉钉群名、@ 人手机号、发送间隔、每批条数，存在 `data/config.json`。钉钉群/@ 人变了随时改，不用重录。管理页随时能改，重启程序也会先问你要不要改。
- **提取**：回放录制步骤，每到 `copy` 步骤就读剪贴板，去重后写 `data/results.jsonl`。去重键是 `时间+发送人+正文前200字` 的 SHA256 前 16 位；已在 `results.jsonl` 里的条目再次提取时会被跳过，不会重复入库。
- **发送**：用官方 dws CLI（钉钉 Workspace CLI）逐条发钉钉群，默认 dry-run（只打印命令不真发），支持失败重试 3 次、每条间隔 2–3 秒加随机抖动、`sent.log` 记录本次发送统计、断点续发（已发的跳过）。
- **dws 内置在安装包里**：构建时由 GitHub Actions 从钉钉官方 Releases 下载 dws v1.0.74 并校验 SHA256，再由 PyInstaller 和 Inno Setup 一起打进安装包。安装后 `C:\Program Files\IM-Mover\` 下有 `IM-Mover.exe` 和 `dws.exe` 两个文件。

## v0.1 不能做什么 / 已知限制（先说清楚，别踩坑）

1. **视频不能自动生成自动化**。上传录像只是参考，回放靠的是你录下来的步骤清单。如果有人说“传个视频就能自动点”，那是假的。
2. **IM1 的 GUI 提取很脆**。IM1 升级、换分辨率、改缩放比例，都可能让旧步骤失效，失效时就重新录制。聊天区是自绘界面时，剪贴板复制是主要手段，读不到控件文本是正常的。
3. **@ 人：代码已接通，但参数名必须在真机上核实后才填。** 配置页填 @ 手机号，发送时会自动解析成钉钉 userId（`dws contact user search-mobile`），并按配置页“@ 参数”一栏填的、核实过的参数拼进发送命令（`run_send` 会把 `dws_extra_args` 传给 `send_batch`，`{user_ids}` 会被替换成解析出的 userId）。主命令默认不带任何 @ 参数，代码里也没有编造 @ 参数。想让 @ 真正生效，必须先按下面“操作步骤”第 3 步，在真机上跑 `dws chat +send-to-group --help` 核实 @ 参数名，再填进配置页，例如 `--at-users {user_ids}`。没填之前发送时会明确警告“本次不带 @”。在此之前，**不要只在正文里写“@名字”假装 @ 到了**。
4. **“连续 2 页无新条目自动停”已接通。** 回放时每到 `scroll` 步骤会统计自上次翻页以来的新增条数，连续 2 页没有新条目就提前停止。录制时仍要把翻页步数录够，跑完以“提取完成：库内共 N 条”为准；想分多次提取也可以，已入库的条目会被去重跳过。
5. **自动录制记录鼠标点击和 Ctrl/Alt 组合键。** 录制器的键盘监听会把 Ctrl+C / Ctrl+V 等组合键记成 hotkey 步骤；普通打字不录（拼不出完整文本），输入文字、滚动、等待需要在“录制”页手动添加 `type / scroll / wait` 步骤，或在录制后补录。每次点击后会自动补一个 500ms 的 `wait`。
6. **模板图找图（`click_image`）需要 OpenCV，依赖里已补上。** `click_image` 不在“添加步骤”下拉框里，只能手动改 `recording.json` 才用得到。优先用固定坐标重录，不要依赖找图。
7. **`batch_size`（每批条数）现在生效。** 发送时每发满这个数记一次批次日志，仍按 `results.jsonl` 逐条处理，不会按这个数分批停下来。
8. **数据目录已改持久化，但首次使用仍要验证。** 配置、录制、结果、日志现在存在 `%APPDATA%\IM-Mover\data`（Windows），重装、卸载、重开都不会丢，安装脚本不写也不删这个目录。**首次使用务必做“关闭重开，配置还在不在”的检查**（见步骤 5 的检查点）。如果重开后配置丢失，先不要投产，把现象记下来反馈。
9. **没有做 IM1 / 钉钉的端到端真机测试。** 云端只验证了构建、单元测试和冒烟测试（见“构建说明”），真实 IM1 客户端的登录与复制、真实钉钉组织的登录与群发、@ 参数的实际效果，只能在有企业 IM / 钉钉账号的 Windows 真机上验证。

## 操作步骤（详细版）

### 第 0 步：准备工作清单（开始前先备齐，缺一项就先停下来）

- 一台 Windows 10/11 64 位电脑，安装时需要管理员权限。
- 企业 IM（IM1）已在这台电脑上登录，能打开置顶群、能进群搜索。
- 钉钉已在这台电脑上登录，且组织管理员已在 open-dev.dingtalk.com 开通 CLI Access（dws 授权的前提，没有开通后面 `dws auth login` 会报权限/未授权类错误，具体文案以实际输出为准）。
- 记下这些信息：IM1 置顶群名、搜索筛选条件（类型、开始日期、结束日期、指定人员）、目标钉钉群名、要 @ 的人的手机号（多个用逗号分隔）。
- 确认这台电脑在操作期间不会锁屏、休眠或断网，IM1 和钉钉窗口不要被其他窗口长期遮挡。

### 第 1 步：下载安装包

1. 用浏览器打开 https://github.com/maidixiaojun/im-mover/actions/runs/52721817968 。
   - 需要先登录 GitHub，且该账号要有这个私有仓库的访问权限，否则页面打不开或看不到 Artifacts。
2. 向下翻到页面底部的 **Artifacts** 区域，下载 `IM-Mover-Setup.exe-windows`（59 MB）。
   - 下载下来的是一个 zip 包，解压后得到 `IM-Mover-Setup.exe`。不要直接双击 zip 里的文件，先解压到一个普通文件夹。
   - 另一个产物 `IM-Mover.exe-windows`（38 MB）是单个 exe，不用安装也能跑；建议优先用安装包，dws 和数据目录都已配好。
3. **检查点：** 解压后能看到 `IM-Mover-Setup.exe`，文件大小与页面显示的 59 MB 大致相符。
   - **注意：** GitHub Artifacts 有保留期，过期后下载链接会失效。下载后立即把安装包保存到本地，不要只收藏链接；过期后需要重新触发一次构建（仓库 Actions 页 → Build Windows installer → Run workflow）。

### 第 2 步：安装

1. 右键 `IM-Mover-Setup.exe`，选“以管理员身份运行”。
   - 安装脚本要求管理员权限（`PrivilegesRequired=admin`），不是管理员会装不上。
   - 如果 Windows 弹出 SmartScreen 提示，点“更多信息”→“仍要运行”。
2. 安装向导是英文界面（云端装的 Inno Setup 6.7.1 没有带中文语言文件 `ChineseSimplified.isl`，所以改用了默认英文；程序名仍是中文“IM搬运工具”，不影响使用）。一路点 Next。
3. 安装路径默认是 `C:\Program Files\IM-Mover\`，不要改到其他盘，保持默认即可。
4. 安装向导里有“创建桌面快捷方式”的选项，留意是否勾选。装完后桌面上应有“IM搬运工具”快捷方式；如果没有，从开始菜单找“IM搬运工具”。
5. 安装完成页会问是否“现在运行”，**先不要勾选**，先做第 3 步的钉钉授权。
6. **检查点：** 打开 `C:\Program Files\IM-Mover\`，能看到 `IM-Mover.exe`、`dws.exe` 和 `data` 文件夹。

### 第 3 步：钉钉授权（安装包做不了，必须手动做一次）

dws 的登录 token 存在本机，不能随安装包带走，换电脑要重新扫码。

1. 打开 PowerShell（开始菜单搜 PowerShell，右键“以管理员身份运行”也可以，普通运行一般也行）。
2. 先切到安装目录，再登录：
   ```
   cd "C:\Program Files\IM-Mover"
   .\dws.exe auth login
   ```
   按提示用钉钉扫码完成 OAuth 授权。
3. 验证 dws 能跑：
   ```
   .\dws.exe --help
   ```
   预期结果：正常输出帮助信息，不报“找不到命令/文件”。
4. **核实 @ 参数（必须做，v0.1 的 @ 就卡在这里）：**
   ```
   .\dws.exe chat +send-to-group --help
   ```
   预期结果：看到群发命令的全部参数。逐项确认它是否支持 @、@ 的参数名到底是什么（例如是不是 `--at-users` / `--at-user-ids` 之类——**不要猜，本 README 不写未经核实的 @ 参数名**）。
   - 如果 `--help` 里有 @ 参数，把参数名和用法记下来，告诉开发方接进发送命令。
   - 如果 `--help` 里没有 @ 参数，不要在正文里只写“@名字”假装 @ 到了。备选方案是改用 `dws api` 直接调钉钉群消息发送 OpenAPI，在请求体里传 `atUsers`（userId 列表），具体命令和接口以 `dws api --help` 与钉钉开放平台文档为准。
5. （可选）验证手机号能解析成 userId：
   ```
   .\dws.exe contact user search-mobile --mobile <要@的人的完整手机号> --format json
   ```
   预期结果：输出 JSON，里面有该人的 `userId`（形如 `manager4220` 这类组织内唯一标识）。
6. **检查点：** `.\dws.exe --help` 和 `.\dws.exe chat +send-to-group --help` 都能正常输出；@ 参数名已确认并记下来。
   - 如果登录时报权限/未授权类错误，先找组织管理员在 open-dev.dingtalk.com 的 CLI Access Management 里开通 CLI Access，再重新跑 `dws auth login`。

### 第 4 步：首次打开与启动确认

1. 双击桌面上的“IM搬运工具”快捷方式（或开始菜单里的“IM搬运工具”）。
2. 主界面是 860x620 的窗口，标题“IM 搬运工具 v0.1”，有四个页签：录制 / 配置 / 运行 / 日志。先会弹出一个“启动确认”框，三个按钮：
   - **使用当前录制**：用 `data/recording.json` 里已有的录制步骤。第一次用时里面是空的，选这个没意义。
   - **重新录制**：点它之后会弹提示，让你去“录制”页点“开始自动录制”。注意：它本身不会立刻开始录制，录制动作还是要在“录制”页手动开始。
   - **上传参考视频**：点它之后会弹出文件选择框，让你选一个操作录像（mp4/mov/avi/mkv）作为参考。
   - **第一次用选“重新录制”。**
3. **检查点：** 主界面四个页签都能点开，不报错；“日志”页能看到启动记录。

### 第 5 步：配置页逐字段填写

点“配置”页签，按下表填写，填完点“保存配置”。注意界面提示：**改完配置请重启程序生效**，保存后按提示重启一次再用。

| 界面上的字段 | 填什么 | 格式 / 示例 |
|---|---|---|
| IM1 程序路径 | IM1 客户端 exe 的完整路径 | 如 `C:\Program Files\XXX\XXX.exe`；不知道就先留空，不影响录制和回放 |
| IM1 置顶群名 | IM1 里要操作的置顶群的群名 | 必须和 IM1 里显示的群名一字不差；留空会校验失败 |
| 搜索筛选-类型 | 群搜索里的消息类型筛选 | 如 `文本` / `图片` / `文件`；不限就留空 |
| 搜索筛选-开始日期 | 搜索的开始日期 | `YYYY-MM-DD`，如 `2026-12-01`；不限就留空，格式不对会校验失败 |
| 搜索筛选-结束日期 | 搜索的结束日期 | `YYYY-MM-DD`，如 `2026-12-30`；不限就留空 |
| 搜索指定人员 | 在群搜索框里输入的指定人员 | 填人名；程序本身不校验这个字段，录制时按它操作 |
| 钉钉群名 | 要发到的钉钉置顶群的群名 | 必须和钉钉里显示的群名一致；留空会校验失败 |
| @ 手机号（逗号分隔） | 要 @ 的人的手机号，可多个 | 如 `13800000000,13900000000`；格式不对（不是 7–15 位数字，可带 `+`）会校验失败。注意：v0.1 里这个字段只做格式校验，发送时尚未自动用它去 @ 人，见“已知限制”第 3 条 |
| 发送间隔下限 ms | 每发一条后最短等待毫秒数 | 默认 `2000`，整数 |
| 发送间隔上限 ms | 每发一条后最长等待毫秒数 | 默认 `3000`，整数，必须 >= 下限 |
| 每批条数 | batch_size | 默认 `20`，必须 >= 1；目前只做校验，发送时仍按 `results.jsonl` 全量逐条处理 |
| dws 路径 | dws 可执行文件的位置 | 启动时自动解析：打包内自带 > 安装目录 > PATH，找到真实文件就自动写回配置，不用手动填。发送时报找不到 dws，弹框里会直接写出当前用的 dws 路径，再按提示检查 / 先跑 `dws auth login` |
| dry-run（勾选框） | 是否只打印命令、不真发钉钉 | 默认勾选。首次发送务必保持勾选，先看日志里的命令对不对 |

保存后配置存在 `data/config.json`，按安装设计完整路径是 `C:\Program Files\IM-Mover\data\config.json`。

**检查点（很重要）：保存后关闭程序，再重新打开，看配置页里的值还在不在。**
- 还在：可以继续往下做。
- 变回空白：说明本次打包的数据目录没有持久化（见“已知限制”第 8 条），先不要投产。打开 `C:\Program Files\IM-Mover\data\config.json` 看文件在不在、内容对不对，把现象记下来反馈；也可以先以管理员身份运行一次程序再试（`C:\Program Files\` 默认需要管理员权限才能写入）。

### 第 6 步：录制

1. 点“录制”页签。页面上方是步骤清单，下方有按钮：开始自动录制 / 停止并保存 / 上传参考视频 / 打开参考视频 / 添加步骤 / 删除选中步骤 / 保存录制。
2. （可选）先点“上传参考视频”，选一个你之前录的操作录像（mp4/mov/avi/mkv）。它会被复制到安装目录下的 `data\recordings\`，程序里点“打开参考视频”就能看。**视频只是参考，不会转成步骤。**
3. 点“开始自动录制”，会弹“录制中”提示。切换到 IM1，按下面顺序操作一遍，**每一步之间停 1 秒左右，不要点太快**：
   - 打开 IM1 置顶群；
   - 点群搜索（或群里的搜索入口）；
   - 设置筛选条件（类型、日期范围）；
   - 在搜索框输入指定人员，等搜索结果加载出来；
   - 选中第一条结果，按 Ctrl+C 复制（或按 IM1 的复制方式复制）；
   - 逐条复制后面的结果；
   - 滚动 / 翻到下一页，继续逐条复制；
   - 全部复制完，回到“IM搬运工具”，点“停止并保存”。
4. **注意自动录制只记鼠标点击**（见“已知限制”第 5 条）。输入文字、Ctrl+C、滚动这些动作不会自动记下来，录完后要在步骤清单里手动补：
   - 点“添加步骤”，类型选 `type`，参数填 `{"text": "要输入的文字"}`（中文会走剪贴板粘贴，避免输入法问题）；
   - 类型选 `hotkey`，参数填 `{"keys": ["ctrl", "c"]}`（复制）；
   - 类型选 `scroll`，参数填 `{"amount": -500}`（负数向下滚）；
   - 类型选 `wait`，参数填 `{"wait_ms": 800}`（等 800 毫秒，搜索结果加载慢的地方多加几个）；
   - 类型选 `click`，参数填 `{"x": 100, "y": 200}`（点的屏幕坐标）。
   - 步骤类型共 8 种：`click / click_image / type / hotkey / wait / scroll / copy / paste`；`copy` 等价于 Ctrl+C，`paste` 等价于 Ctrl+V。`click_image` 需要模板图和 OpenCV，v0.1 不推荐用。
   - 删错的步骤：选中它点“删除选中步骤”，再点“保存录制”。
5. 如果点“开始自动录制”时弹“未安装 pynput，无法自动录制”，说明自动录制不可用，改用上面第 4 条的手动添加步骤。安装包里已包含 pynput 1.8.2，正常情况下不会出现这个提示。
6. **检查点：** 点“停止并保存”后，日志里显示“录制结束，共 N 步，已保存到 …recording.json”，步骤清单里的步数和你刚才的操作大体对得上（点击之间会自动补一个 500ms 的 `wait`，所以步数会比你点的次数多）。

### 第 7 步：提取与检查（先提取、检查完再发，不要直接发）

1. 点“运行”页签，点 **“1. 回放录制并提取”**。
   - 程序会按录制步骤在 IM1 里重做一遍，每到 `copy` 步骤就读剪贴板，去重后写进 `data/results.jsonl`。
   - 回放过程中不要动鼠标键盘，不要切换窗口。
   - **紧急停止：** 回放时把鼠标甩到屏幕左上角可以紧急停止（pyautogui 的 FAILSAFE）。
2. 跑完后运行状态会显示“提取完成：库内共 N 条。请检查 results.jsonl 再点发送。”
3. 点“打开 results.jsonl”检查，文件在安装目录下的 `data\results.jsonl`（完整路径 `C:\Program Files\IM-Mover\data\results.jsonl`）。每一行是一条 JSON，字段是：`key`（去重键）、`sender`（发送人）、`sent_at`（发送时间）、`text`（正文）、`sent`（是否已发）、`sent_open_task_id`。
   - 发送人和时间只有在复制文本是“张三 2026-12-30 10:00”加换行加正文这种格式时才能拆出来；拆不出来时 `sender` / `sent_at` 为空，正文就是整段，去重仍然可用。
   - 去重规则：`时间+发送人+正文前200字` 的 SHA256 前 16 位，重复的条目不会重复入库；重新跑一次提取也不会把已有的条目再写一遍。
   - 数一数条数，和 IM1 搜索结果的条数大体对得上；逐条看正文有没有截断、乱码、串行。
4. 删错条：程序里没有删除单条结果的按钮。用记事本打开 `results.jsonl`，整行删掉错的那条，保存为 UTF-8 编码，再重新打开确认。
5. **检查点：** 条数对得上、正文没错、没有重复，才可以进入第 8 步。条数不对先回第 6 步检查录制步骤（是不是漏了翻页、复制前没选中、等待时间太短）。

### 第 8 步：发送（先 dry-run，再发 3–5 条，最后发整批）

1. 确认“配置”页的 dry-run 是勾选的（默认勾选）。点“运行”页的 **“2. 发送到钉钉（按配置）”**。
   - dry-run 时不会真发钉钉，只在“日志”页打印每条要执行的命令，形如 `dws chat +send-to-group --group "<群名>" --content "<内容>" --yes --format json`。
   - 对照日志检查：群名对不对、内容是不是第 7 步检查过的那些、条数对不对。
2. 确认无误后，去“配置”页取消 dry-run 勾选，点“保存配置”，按提示重启程序。
3. 回到“运行”页，再点“2. 发送到钉钉”，**先只发 3–5 条验证**：目前程序没有“只发前 N 条”的按钮，做法是先在 `results.jsonl` 里只留 3–5 行（把其余行先剪走备份到别处），发完确认钉钉群里收到了、群对了、内容对了，再把其余行恢复回去发整批。或者直接发整批，但发完立即去钉钉群里核对前几条。
4. 发送时每条之间会等 2–3 秒（配置里的发送间隔下限/上限，加随机抖动），不要中途关闭程序。
   - 单条发送失败会自动重试，最多 3 次；3 次都失败会记为失败，继续发下一条，不会卡住整批。
   - 发完后运行状态显示“发送完成：成功 X，跳过 Y，失败 Z”。
5. 成功发出的条目会在 `results.jsonl` 里把 `sent` 改成 `true`，并在 `data\sent.log` 里记一条“本次发送 ok=X failed=Y”。下次再点发送时，已发过的条目会被跳过，这就是断点续发。
   - **失败了怎么续发：** 不用改任何东西，直接再点一次“2. 发送到钉钉”，已发过的跳过，没发成的会重新发。
6. **检查点：** 先去钉钉群里核对：群对不对、条数对不对、内容有没有串、@ 是否生效（@ 未接通前，先按第 3 步核实 @ 参数；如果 @ 没生效，不要重复发，先停下来确认参数）。

### 第 9 步：日常使用与变更

- **每天 / 每次搬运的流程：** 打开 exe → 启动确认选“使用当前录制”（录制和配置都没变时）→ “运行”页先提取、检查 `results.jsonl` → 再发送。不用每次都重新录制、重新配置。
- **IM1 界面变了：** 启动时选“重新录制”，或在“录制”页重新录一遍（第 6 步）。旧录制不要接着用，坐标很可能已经失效。
- **钉钉群 / @ 人变了：** 只改“配置”页的钉钉群名和 @ 手机号，点“保存配置”，重启程序即可，不用重录。
- **参考视频更新了：** 在“录制”页重新上传，旧视频会被同名文件覆盖（不同名时会并存）。
- **卸载：** 在 Windows 设置 → 应用里找到“IM搬运工具”卸载，或运行安装目录下的 `unins000.exe`。卸载不会删除你钉钉侧的授权，下次重装后仍需重新跑 `dws auth login`（token 存在本机，换电脑也要重登）。

## 重复安装 / 已安装过怎么办

先说一个容易误会的前提：**安装程序不装 Python。** `IM-Mover.exe` 是 PyInstaller 单文件程序，Python 3.12 和 pyautogui / pyperclip / pynput / opencv 都打在它里面，安装时不会在你的电脑上装 Python，也不会装任何类库，不会动你已有的 Python 或 conda 环境。重复安装也不会往系统里多装东西。

- **重复运行安装包（反复人工测试时）：** 安装程序会先查本机已装的版本。
  - 同版本（都是 0.1.0）：会弹框问你——点“是”就跳过安装，直接打开已安装的程序；点“否”就重新装一遍覆盖；点“取消”就什么也不做，直接退出。
  - 不同版本：会弹框警告“重新安装会覆盖旧版本”，点“是”覆盖，点“否”取消安装，旧版本继续能用。
  - 静默安装（`/VERYSILENT`）时不弹框，直接覆盖安装，因为静默调用方已经明确要求装。
- **dws：** 安装时如果 `C:\Program Files\IM-Mover\dws.exe` 已存在，会直接读它文件自带的版本信息（不执行它）和随包版本（v1.0.74）比对。版本相同就跳过，不重复复制；版本不同、没有版本信息或缺失就替换成随包版本。dws 的登录状态不受影响（token 存在本机，不在安装包里）。
- **dws 路径启动时自动找，不用你手动填：** 程序打开时按顺序找 dws——先找打包内自带的 `dws.exe`，再找安装目录（`IM-Mover.exe` 旁边）下的 `dws.exe`，再找 PATH 里的 `dws`；找到真实文件且和配置里不同时，会自动写回配置并保存。以前“配置里的 dws 路径默认是 `dws`，不在 PATH 里就找不到”这个问题，现在启动时就自动解决了。
- **安装完“现在运行”时以你本人身份启动：** 安装程序是提权（管理员）跑的，但勾选“现在运行”打开程序时，程序会以原来登录的普通用户身份启动（`runasoriginaluser`），不会把配置和 dws 的登录 token 写到管理员的 profile 里。
- **配置、录制、结果重装后还在：** 它们存在 `%APPDATA%\IM-Mover\data`（配置 `config.json`、录制 `recording.json`、结果 `results.jsonl`、日志），安装和卸载都不会动这个目录，重装后打开程序，配置和录制都在。
- **配置文件 / 录制文件损坏不再让程序打不开：** 启动时如果 `config.json` 或 `recording.json` 损坏（JSON 坏了、步骤非法），程序会把坏文件备份成同名的 `.bak`，弹框告诉你，然后用默认配置 / 空步骤启动，不会一打开就崩。修好坏文件后可以把 `.bak` 改回原名再打开。
- **CI 里真的装了一遍安装包才放行：** GitHub Actions 构建时，在打出安装包后会真的在 Windows runner 上静默安装一次（`/VERYSILENT`），检查装好的 `IM-Mover.exe` 在不在、跑一遍冒烟测试，最后再静默卸载。2026-12-30 真机上报的“安装一打开就报 `expand the "app" constant`”就是这类问题，以后构建时就能提前发现，不用等到用户真机上才看到。
- **conda 只和本地手动打包有关：** 如果你在自己电脑上用 `build_windows.bat` 打包，脚本会先问要不要新建/使用一个叫 `im-mover` 的 conda 环境（python=3.12），环境已存在就直接用，不重新创建；不想用就直接用当前 Python。安装包用户不需要管 conda。
- **本地打包时依赖的跳过逻辑：** `build_windows.bat` 会先检查已装的包（pyautogui 0.9.54、pyperclip 1.11.0、pynput 1.8.2、opencv-python 4.10.0.84、pyinstaller 6.22.3），版本与 `requirements.txt` 钉死的一致就跳过安装；版本不同会问你要不要覆盖安装为钉死版本，拒绝的话会明确警告“版本不一致可能导致打包失败或程序无法使用”，然后停止构建，不会悄悄打出一个可能有问题的 exe。

## 构建说明（这个安装包是怎么来的）

- **仓库：** 私有仓库 https://github.com/maidixiaojun/im-mover ，根目录就是项目根目录（`app.py`、`requirements.txt` 都在根目录）。
- **触发方式：** 工作流文件 `.github/workflows/build-windows.yml`，触发条件是 push 到 `main` 分支且改动了 `**.py` / `requirements.txt` / `installer.iss` / `build_windows.bat` / 工作流文件本身，或手动 Run workflow（workflow_dispatch）。只改 README、vendor 说明这类文件不会触发构建。
- **构建步骤（按顺序）：**
  1. Checkout 代码；
  2. Set up Python 3.12（带 pip 缓存）；
  3. 安装依赖：`pip install -r requirements.txt`，再装 `pyinstaller==6.22.3`；
  4. 单元测试：`python -m unittest discover -s tests -v`；
  5. 下载 dws：从钉钉官方 Releases 下载 `dws-windows-amd64.zip`（v1.0.74，2026-12-23 发布），校验 ZIP SHA256 必须是 `b61268695ba8dd4876184a714916187dab6353853eb1ec0650a5ce89a1feff86`，不一致就直接失败；校验通过后解压到 `vendor\`，得到 `vendor\dws.exe`（解压后 SHA256 为 `1e6c9d372ea11d3bc7ef8af900d44e3c7fff86b9839d9a1469f0435c702427e3`，约 61 MB）；
  6. 检查 `vendor\dws.exe` 是否存在并跑 `.\vendor\dws.exe --help`（这一步失败不阻断构建）；
  7. PyInstaller 打包：`pyinstaller --onefile --windowed --name IM-Mover --add-binary "vendor\dws.exe;." app.py`（另加 pynput Windows 后端的 `--hidden-import`，否则自动录制在真机上第一次用就 ImportError），产物 `dist\IM-Mover.exe`；
  8. 冒烟测试：`dist\IM-Mover.exe --help`、`dist\IM-Mover.exe --smoke-test`（只加载配置/录制、构造 dws 命令做 dry-run，不真发、不开 GUI）和 `dist\IM-Mover.exe --check-imports`（验证 pynput / pyautogui / pyperclip 能正常 import）；
  9. `choco install innosetup` 装 Inno Setup，再用 ISCC 编译 `installer.iss`，产物 `dist\IM-Mover-Setup.exe`；编好后在 runner 上真的静默安装一次（`/VERYSILENT`），检查装好的 exe、跑一遍冒烟测试、再静默卸载——这是 2026-12-30 真机安装报错后加的回归测试；
  10. 上传产物：`IM-Mover.exe` 即使前面失败也会尝试上传（`if: always()`）；安装包上传失败则整个构建失败。
- **dws 不在仓库里提交。** 61 MB 的 `dws.exe` 已在提交 71fd57b 里从仓库删除，`.gitignore` 里有 `vendor/dws.exe`。仓库里只有 `vendor/dws-VERSION.txt`（版本号与 SHA256）和 `vendor/README.txt`（手动下载步骤）。安装包里的 `dws.exe` 是构建时现下载、现校验、现打包进去的，见上面第 5 步。本地 `vendor/dws.exe` 如果存在，只是之前下载的副本，不要把它当成“已提交”的证据。
- **本次可下载的构建（运行 #10）：** 提交 2183dbe，2026-12-30 17:31 CST 手动触发，Success，总耗时 2 分 30 秒，产物 `IM-Mover-Setup.exe-windows`（59 MB）和 `IM-Mover.exe-windows`（38 MB）。下载地址见本文开头。
- **之前两次失败的构建（已修好，写在这里备查）：**
  - 运行 #3：单元测试失败，Windows 默认 cp1252 编码下 `--help` / `--smoke-test` 输出中文会 `UnicodeEncodeError`。已修：CLI 输出改成 ASCII 安全、工作流加 `PYTHONUTF8=1`。
  - 运行 #7：Inno Setup 报错，`ChineseSimplified.isl` 文件不存在。云端装的 Inno Setup 6.7.1 不带这个中文语言文件。已修：`installer.iss` 改用默认英文语言文件 `compiler:Default.isl`，安装界面是英文，程序名仍是中文。
- **安装包里有什么（截止 2026-12-30）：**
  - `IM-Mover.exe`：PyInstaller 6.22.3 打包，内含 Python 3.12 运行时 + tkinter 界面 + pyautogui 0.9.54、pyperclip 1.11.0、pynput 1.8.2（精确钉死，见 `requirements.txt`）。
  - `dws.exe`：钉钉官方 Workspace CLI v1.0.74（Windows amd64），来源与 SHA256 见上面构建步骤第 5 步和 `vendor/dws-VERSION.txt`。
  - `data/` 空目录结构（config.json / recording.json / results.jsonl / recordings/ / logs/），首次运行自动创建。
- **云端验证了什么、没验证什么：**
  - 验证了：GitHub Actions 的 windows-latest runner 上，18 个单元测试通过、PyInstaller 能打出 `dist\IM-Mover.exe`、该 exe 的 `--help` 和 `--smoke-test` 能无界面跑通并返回 0、Inno Setup 能打出 `dist\IM-Mover-Setup.exe`、构建时下载的 `dws.exe` 在 Windows runner 上能跑 `--help`。
  - 没验证：真实 IM1 客户端的登录与复制、真实钉钉组织的登录与群发、@ 参数的实际效果、安装包在真实 Win 桌面上的双击安装与运行、数据目录在打包后 exe 上的持久性。这些只能在有企业 IM / 钉钉账号的 Windows 真机上验证。
- **本地手动打包（备用，不推荐）：** 首选 GitHub Actions。只有在没有 GitHub 仓库时才用 `build_windows.bat`：在 Windows 上装 Python 3.12（勾选 Add to PATH），把 `dws.exe` 放到 `vendor\`（手动下载步骤见 `vendor/README.txt`），双击 `build_windows.bat`，产物在 `dist\IM-Mover.exe`；装 Inno Setup 后跑 `ISCC.exe installer.iss` 得到 `dist\IM-Mover-Setup.exe`。`build_windows.bat` 会先检查依赖：已装包版本与 `requirements.txt` 钉死的一致就跳过安装，版本不同会问是否覆盖安装（拒绝则警告并停止构建）；有 conda 时会问是否新建/使用 `im-mover` 环境（python=3.12）。注意 `build_windows.bat` 里第 4 步写的“vendor\dws.exe 已内置”已过时，仓库里现在没有这个文件。

## 故障排查

| 现象 | 可能原因 | 怎么做 |
|---|---|---|
| Artifacts 页面打不开 / 看不到下载 | 没登录 GitHub，或账号没有该私有仓库权限；或 Artifacts 已过期 | 用有仓库权限的账号登录 GitHub；过期后去仓库 Actions 页重新触发一次构建（Build Windows installer → Run workflow） |
| 下载下来的是 zip，不知道哪个是安装包 | GitHub Artifacts 下载下来就是 zip | 解压 zip，里面就是 `IM-Mover-Setup.exe`（安装包）或 `IM-Mover.exe`（单个 exe），不要直接双击 zip 里的文件 |
| 安装包双击没反应 / 打不开 | 没用管理员权限；或 SmartScreen 拦截 | 右键“以管理员身份运行”；SmartScreen 弹出时点“更多信息”→“仍要运行” |
| 安装时报没有权限 | 安装目录在 `C:\Program Files\`，需要管理员权限 | 右键安装包“以管理员身份运行”重装 |
| exe 被杀毒软件拦截 / 报毒 | PyInstaller 打包的 exe 常被误报 | 把 `C:\Program Files\IM-Mover\` 加入杀毒软件白名单；只从本文开头的官方 Actions 产物页下载，不要用第三方来源 |
| `dws auth login` 报权限 / 未授权 | 组织没开通 CLI Access，或扫码的账号不在该组织 | 找组织管理员在 open-dev.dingtalk.com 的 CLI Access Management 里开通，再重新跑 `dws auth login`；换电脑也要重新扫码 |
| `.\dws.exe --help` 报找不到文件 | PowerShell 当前目录不对 | 先 `cd "C:\Program Files\IM-Mover"` 再跑 `.\dws.exe --help` |
| 发送时报找不到 dws | dws 不在启动时自动解析到的位置 | 弹框里会直接写出当前用的 dws 路径：先确认安装目录下有 `dws.exe`，再跑 `dws auth login` 登录；路径确实不对时，在“配置”页把 dws 路径改成完整路径 `C:\Program Files\IM-Mover\dws.exe`，保存后重启程序（重启时会自动重新解析） |
| @ 没生效，群里只看到正文 | v0.1 的发送命令默认不带 @ 参数，配置里的 @ 手机号也没有拼进命令（见“已知限制”第 3 条） | 先跑 `.\dws.exe chat +send-to-group --help` 确认 @ 参数名，不要只在正文写“@名字”；无 @ 参数时改用 `dws api` 传 `atUsers`，以 `dws api --help` 和钉钉开放平台文档为准 |
| 录制点不准 / 回放点错位置 | 坐标依赖分辨率和缩放；录制和回放时窗口位置、缩放比例变了 | 录制和回放用同一台电脑、同一分辨率、同一缩放比例，IM1 窗口放在同一位置；不行就重新录制；不要依赖模板图找图（需要 OpenCV，v0.1 没装） |
| 点“开始自动录制”弹“未安装 pynput” | 自动录制依赖 pynput，不可用 | 改用“录制”页手动添加步骤（第 6 步第 4 条）；安装包里已包含 pynput 1.8.2，正常情况下不应出现 |
| 复制出来是空 / 提取到 0 条 | 复制前没选中内容，或 IM1 加载太慢，复制后只等了 0.3 秒 | 录制里在复制前加 `click` 选中，在复制后、翻页前加 `wait`（如 `{"wait_ms": 1000}`）；确认 IM1 里复制操作本身是有效的 |
| 翻页停不下来 / 一直翻到最后 | 运行页回放里“连续 2 页无新条目自动停”实际不会触发（见“已知限制”第 4 条） | 录制时把翻页步数录够；想分多次做也可以，已入库的条目会被去重跳过 |
| 提取的条数不对 / 正文串行 | 复制时选错了条目，或等待时间太短，上一条还没加载完就复制了下一条 | 在每条复制前加 `wait`，逐条检查 `results.jsonl`；错条用记事本整行删除（保存为 UTF-8） |
| 配置保存后重开变回空白 | 数据目录没有持久化，或 `C:\Program Files\` 写入权限不足（见“已知限制”第 8 条） | 先以管理员身份运行一次程序再试；打开 `C:\Program Files\IM-Mover\data\config.json` 看文件在不在、内容对不对；仍不行先不要投产，把现象记下来反馈 |
| 发送失败，日志显示重试 3 次都失败 | dws 未登录、网络问题、群名不对、或 dws 返回的不是合法 JSON | 先跑 `.\dws.exe auth login` 重新登录，核对钉钉群名一字不差，再点一次发送（已发过的会跳过，没发成的会重新发）；连续失败时看“日志”页的完整错误再处理 |
| 发送完成但钉钉群里没收到 | dry-run 还勾着，或发到了别的群 | 检查“配置”页 dry-run 是否已取消并保存；核对钉钉群名；用 `dws chat message query-send-status --open-task-id <openTaskId> --format json` 查发送状态（openTaskId 在日志 / `sent.log` 里） |
| 回放时鼠标乱点 / 想停下来 | 回放按录制步骤自动点，中间不要动鼠标 | 把鼠标甩到屏幕左上角紧急停止（pyautogui FAILSAFE）；停下后检查录制步骤再重跑 |
| 构建失败（以后自己改代码时） | 先看 Actions 里失败的是哪一步 | 单元测试失败看测试输出；Inno Setup 失败看是不是语言文件或文件路径问题（中文语言文件在云端 Inno Setup 里不存在，已改用英文）；dws 下载失败看 SHA256 是否对得上、官方 Releases 地址是否变了 |

## 项目结构

```
app.py            tkinter 界面（启动确认 + 录制/配置/运行/日志 四页；--smoke-test 无界面冒烟测试）
config.py         配置读写 + 校验（data/config.json）
recorder.py       分步录制（pynput 自动录点击 / 手动加步骤），存 data/recording.json
replay.py         回放引擎；RealDriver（Windows）/ MockDriver（测试）
extractor.py      剪贴板去重 + 写 results.jsonl + 翻页到底判断
dws_sender.py     dws 命令构造、手机号解析 userId、dry-run/重试/断点续发
storage.py        data/ 路径、jsonl、日志、参考视频存放
install_check.py  版本比较、dws 版本解析、已装 Python 包检查（供 build_windows.bat 调用）
build_windows.bat Windows 本地打包（备用；首选 GitHub Actions）
installer.iss     Inno Setup 离线安装脚本（Windows runner 上编译出 IM-Mover-Setup.exe；安装界面英文）
.github/workflows/build-windows.yml  云端 Windows 构建：测试 -> 下载并校验 dws -> 打包 -> 冒烟测试 -> 安装包 -> 上传产物
tests/test_core.py 核心逻辑测试 + --smoke-test / --help 测试（Linux 可跑）
data/             config.json / recording.json / results.jsonl / recordings/ / logs/
vendor/           dws-VERSION.txt（dws 版本与 SHA256）+ README.txt（手动下载步骤）+ wheels 说明；
                  注意：仓库里没有 vendor/dws.exe（已在提交 71fd57b 删除，.gitignore 忽略），
                  dws.exe 由构建时下载，本地如有 vendor/dws.exe 只是之前下载的副本
```

## 本机（Linux）验证结果

- `python -m py_compile`：全部 .py 文件通过。
- `python -m unittest discover -s tests -v`：18 个测试通过（去重、配置校验、dws 命令构造、步骤解析、断点续发 + `--smoke-test` / `--help` 测试）。
- `python app.py --smoke-test`：Linux 上直接跑通，返回 0，输出 SMOKE-TEST OK（不打开 GUI）。
- dws：已下载官方 v1.0.74 的 `dws-windows-amd64.zip`，SHA256 与官方 checksums.txt 一致，解压后 `dws.exe` 经 `file` 确认为 PE32+ x86-64 Windows 程序，未在 Linux 上执行。
- 未验证（必须在 Windows 真机 / 云端 Windows runner 上做）：tkinter 界面实际显示、pynput 自动录制、pyautogui 回放点击、IM1 真实复制、dws 真实登录/发送/@ 参数、exe 打包与运行、Inno Setup 安装包的双击安装、数据目录在打包后 exe 上的持久性。其中“打包 + 冒烟测试 + 安装包构建”已在 GitHub Actions 的 Windows runner 上验证通过（运行 #10，见“构建说明”），但 runner 上同样不验证真实 IM1 / 钉钉账号。
