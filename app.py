"""GUI：tkinter（只用标准库），Windows 上运行。IM 搬运工具 v0.2。

启动流程（按用户要求）：
  1. 启动先弹确认框：使用当前录制 / 重新录制 / 上传参考视频 / 进入练习模式
  2. 主界面六个页签（按每天使用顺序）：首页 / 录制 / 配置 / 结果 /
     发送与告警 / 日志
     首页：状态卡 + 开始定时/停止/立即跑一次 + 首次设置向导；
     录制页：步骤清单（大白话）、按类型表单添加步骤、清空全部步骤、
     记事本练习模式；
     配置页：通用组在上、IM1 专属组在下，每字段一句大白话说明；
     结果页：表格（勾选/发送人/时间/正文/状态/来源）+ 每轮汇总条；
     发送与告警页：发送进度 + 专用的失败告警列表（不混进日志）；
     日志页：过程日志，技术细节默认收起。

Windows 专属操作（回放/真实录制）只在用户点“运行/录制”时才触发，
Linux 上点这些按钮会弹明确报错，不会静默失败。
练习模式在 Linux 上可模拟跑通（把样例文本直接喂给提取器，日志写明是模拟）。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

# Windows 控制台默认是 cp1252，打印中文会 UnicodeEncodeError 导致
# --help / --smoke-test 在 Actions 上失败。尽早把 stdout/stderr
# 重配为 UTF-8（失败则忽略），CLI 输出本身也只打 ASCII 安全内容。
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def _ascii(s: str) -> str:
    return s.encode("ascii", "backslashreplace").decode("ascii")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from alerts import AlertsStore, STATUS_UNRESOLVED  # noqa: E402
from config import Config, default_config_path, load_config, save_config, validate, validate_im1  # noqa: E402
from dws_sender import DwsSender, at_fallback_note  # noqa: E402
from extractor import Extractor, format_summary, new_run_id, should_confirm_before_send  # noqa: E402
from history import HistoryStore  # noqa: E402
from practice import build_practice_steps, practice_sample_texts, split_practice_text  # noqa: E402
from recorder import (STEP_SPECS, StepRecorder, build_step_from_form,  # noqa: E402
                      capture_screen_info, clear_steps, describe_step,
                      load_recording, load_recording_doc, new_step,
                      save_recording_doc,
                      scale_steps, screen_mismatch_note)
from replay import ReplayEngine, find_anchor  # noqa: E402
from scheduler import Scheduler, format_next_run_text  # noqa: E402
from storage import (ALERTS_PATH, APP_LOG_PATH, HISTORY_PATH,  # noqa: E402
                     PRACTICE_RECORDING_PATH, RECORDING_PATH, RESULTS_PATH,
                     SENT_LOG_PATH, append_log, bundled_path, ensure_dirs,
                     read_jsonl, store_reference_video)

ensure_dirs()


def resolve_dws_path(candidates: list[str] | None = None) -> str:
    """找出真正能用的 dws 可执行文件路径。

    优先级（不要写死 C:\\Program Files 这类路径）：
      1) 打包内自带的 dws.exe（PyInstaller onefile 的 _MEIPASS，开发态是 vendor/）；
      2) exe 所在目录下的 dws.exe（安装包把 dws.exe 放在 IM-Mover.exe 旁边）；
      3) PATH 里的 dws（shutil.which）；
      4) 都找不到就回退到 "dws"，让调用方按 PATH 去找 / 报找不到的错。
    candidates 供测试注入：按顺序返回第一个真实存在的文件，否则回退 "dws"。
    """
    if candidates is None:
        cands: list[str] = []
        bundled = bundled_path("dws.exe")
        if os.path.exists(bundled):
            cands.append(bundled)
        exe_dir_dws = os.path.join(os.path.dirname(sys.executable), "dws.exe")
        if os.path.exists(exe_dir_dws):
            cands.append(exe_dir_dws)
        which = shutil.which("dws")
        if which:
            cands.append(which)
        candidates = cands
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return "dws"


def _backup_corrupt(path: str, exc: Exception) -> str:
    """把损坏的文件备份成 <path>.bak，返回备份路径（备份失败返回 ''）。"""
    bak = path + ".bak"
    try:
        shutil.copyfile(path, bak)
        return bak
    except Exception:  # noqa: BLE001
        return ""


def load_config_safe(path: str | None = None) -> tuple["Config", str]:
    """启动时加载配置：文件损坏（JSON 坏 / 字段非法）时备份成 .bak，
    返回默认配置和错误说明，不让程序在第一次打开就崩。"""
    try:
        return load_config(path), ""
    except Exception as e:  # noqa: BLE001
        p = path or default_config_path()
        bak = _backup_corrupt(p, e) if os.path.exists(p) else ""
        return Config(), f"配置文件损坏（{e}），已备份到 {bak or '（备份失败）'}，已用默认配置启动。"


def load_recording_safe(path: str) -> tuple[list[dict], str]:
    """启动时加载录制：文件损坏时备份成 .bak，返回空步骤和错误说明。"""
    try:
        return load_recording(path), ""
    except Exception as e:  # noqa: BLE001
        bak = _backup_corrupt(path, e) if os.path.exists(path) else ""
        return [], f"录制文件损坏（{e}），已备份到 {bak or '（备份失败）'}，已用空步骤启动。"


def load_recording_doc_safe(path: str) -> tuple[dict, str]:
    """启动时加载整个录制文件（含屏幕信息），损坏时备份并返回空文档。"""
    try:
        return load_recording_doc(path), ""
    except Exception as e:  # noqa: BLE001
        bak = _backup_corrupt(path, e) if os.path.exists(path) else ""
        return {"version": 2, "screen": {}, "steps": []}, \
            f"录制文件损坏（{e}），已备份到 {bak or '（备份失败）'}，已用空步骤启动。"


def check_imports() -> int:
    """--check-imports：验证 Windows 专属依赖能 import，打印结果并返回退出码。
    供 GitHub Actions 在打包出的 exe 上跑，避免自动录制第一次用时才发现缺模块。"""
    mods = ["pynput.keyboard", "pynput.mouse", "pyautogui", "pyperclip"]
    failed = 0
    for name in mods:
        try:
            __import__(name)
            print(f"{name}: OK")
        except Exception as e:  # noqa: BLE001
            print(f"{name}: FAILED: {e}")
            failed += 1
    if failed:
        print(f"check-imports: {failed}/{len(mods)} failed")
        return 1
    print("check-imports: OK")
    return 0


def ask_startup_choice(root: tk.Tk) -> str:
    """启动确认：使用当前录制 / 重新录制 / 上传参考视频 / 进入练习模式。"""
    win = tk.Toplevel(root)
    win.title("启动确认")
    win.geometry("420x280")
    win.grab_set()
    choice = {"value": "使用当前录制"}
    tk.Label(win, text="IM 搬运工具 v0.2\n请选择本次使用的录制：", justify="left").pack(pady=12)
    for label in ("使用当前录制", "重新录制", "上传参考视频", "进入练习模式"):
        tk.Button(win, text=label, width=22,
                  command=lambda v=label: (choice.update(value=v), win.destroy())
                  ).pack(pady=4)
    root.wait_window(win)
    return choice["value"]


# ---------- 不依赖 GUI 的运行逻辑（可单元测试） ----------

def run_extract_cycle(driver, steps: list[dict], cfg: Config,
                      history: HistoryStore | None, results_path: str,
                      on_log=None, source: str = "extract",
                      run_id: str | None = None) -> dict:
    """跑一轮“回放步骤 + 逐条复制 + 去重入库”。

    driver：RealDriver（Windows）或 MockDriver（测试）。
    返回 {"fetched", "new", "duplicate", "error", "run_id"}：
      error 为 None 表示跑完；"anchor_not_found" 表示锚点找不到，
      已停下，没按旧坐标盲点；其他字符串为失败原因。
    方向键导航已排除（D-01）：只依赖点击、Ctrl+C、滚动/翻页。
    连续 2 页无新条目即停；复制失败的条目记为失败，不悄悄跳过。
    """
    def _log(m: str) -> None:
        if on_log:
            on_log(m)

    run_id = run_id or new_run_id()
    # 历史保留期清理：每轮开始前清一次（启动时另清一次，见 App）。
    if history is not None and source != "practice":
        removed = history.purge(cfg.history_retention_days)
        if removed:
            _log(f"历史库清理：删掉了 {removed} 条过期记录")
    ext = Extractor(results_path, history=history, run_id=run_id, source=source)
    # 每轮先锚点重定位：有锚点步骤但找不到图时停下，不盲点。
    anchor = find_anchor(driver, steps)
    if anchor is False:
        _log("找不到搜索结果列表，可能是 IM1 界面变了。请到“录制”页重新录一下锚点，再跑一次。")
        return {"fetched": 0, "new": 0, "duplicate": 0,
                "error": "anchor_not_found", "run_id": run_id}
    if anchor is not None:
        _log(f"已定位搜索结果列表锚点：{anchor}")
    copy_failures = 0
    try:
        for i, step in enumerate(steps):
            t = step["type"]
            _log(f"步骤 {i + 1}/{len(steps)}: {describe_step(step)}")
            if t == "click":
                driver.click(step["x"], step["y"])
            elif t == "click_image":
                driver.click_image(step["image"], step.get("x"), step.get("y"))
            elif t == "type":
                driver.type_text(step["text"])
            elif t == "hotkey":
                driver.hotkey(*step["keys"])
            elif t == "wait":
                driver.wait(step["wait_ms"])
            elif t == "scroll":
                driver.scroll(step["amount"])
                new_in_page = ext.note_page_boundary()
                _log(f"  翻页：自上次翻页新增 {new_in_page} 条")
                if ext.is_finished():
                    _log("连续 2 页无新条目，判定已到底，提前停止。")
                    break
            elif t == "copy":
                driver.copy()
                raw = driver.get_clipboard()
                if not (raw or "").strip():
                    copy_failures += 1
                    _log("  这条复制出来是空的，已记为复制失败（结果页标红可见）")
                    continue
                status = ext.add_raw_status(raw)
                _log(f"  复制入库：{'新内容' if status == 'new' else '重复，已丢弃' if status == 'duplicate' else '空白，已跳过'}")
            elif t == "paste":
                driver.paste()
            else:
                raise ValueError(f"未知步骤类型：{t}")
    except Exception as e:  # noqa: BLE001
        _log(f"回放失败：{e}")
        return {"fetched": ext.fetched, "new": ext.new_count,
                "duplicate": ext.duplicate_count, "error": str(e),
                "run_id": run_id, "copy_failures": copy_failures}
    return {"fetched": ext.fetched, "new": ext.new_count,
            "duplicate": ext.duplicate_count, "error": None,
            "run_id": run_id, "copy_failures": copy_failures}


def run_practice_extract(cfg: Config, history: HistoryStore | None,
                         results_path: str, on_log=None,
                         clipboard_text: str | None = None) -> dict:
    """练习模式提取：把记事本里的 3 条样例消息逐条入库（source=practice）。
    Windows 上由调用方先回放练习步骤再把剪贴板文字传进来；
    Linux 上直接用样例文本（日志写明是模拟）。练习数据不写历史库。"""
    def _log(m: str) -> None:
        if on_log:
            on_log(m)

    raw = clipboard_text if clipboard_text is not None else "\n".join(practice_sample_texts())
    if clipboard_text is None:
        _log("练习模式（模拟）：当前是 Linux，没有记事本，直接用 3 条样例消息演练提取。")
    texts = split_practice_text(raw)
    if not texts:
        texts = practice_sample_texts()
    ext = Extractor(results_path, history=None, source="practice")
    for t in texts:
        ext.add_raw_status(t)
    _log(f"练习提取完成：取到 {ext.fetched} 条，新内容 {ext.new_count} 条（已标“练习”）。")
    return {"fetched": ext.fetched, "new": ext.new_count,
            "duplicate": ext.duplicate_count, "error": None,
            "run_id": ext.run_id, "copy_failures": 0}


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("IM 搬运工具 v0.2")
        self.geometry("900x680")
        self.cfg, cfg_err = load_config_safe()
        doc, rec_err = load_recording_doc_safe(RECORDING_PATH)
        self.steps = doc["steps"]
        self.recorded_screen = doc.get("screen") or {}
        # dws 路径启动时自动解析：打包内自带 > 安装目录 > PATH。
        # 解析到真实文件且和配置里不同时，写回配置并保存（不要写死路径）。
        resolved_dws = resolve_dws_path()
        if resolved_dws != self.cfg.dws_path and os.path.exists(resolved_dws):
            self.cfg.dws_path = resolved_dws
            save_config(self.cfg)
        self._startup_warnings = [m for m in (cfg_err, rec_err) if m]
        self._resolved_dws = resolved_dws
        self.recorder: StepRecorder | None = None
        self.history = HistoryStore(HISTORY_PATH)
        self.alerts = AlertsStore(ALERTS_PATH)
        # 启动时清一次过期历史与过期告警（每轮开始前还会再清）。
        try:
            self.history.purge(self.cfg.history_retention_days)
            self.alerts.purge(self.cfg.alert_retention_days)
        except Exception:
            pass
        self.scheduler = Scheduler(interval_minutes=self.cfg.schedule_interval_minutes,
                                   running=False)
        self._needs_confirm = False  # 单轮 >50 条时，本轮暂停自动发，等人工确认
        self._selected: dict[str, bool] = {}  # 结果页勾选状态 {key: True}
        self._results_rows: list[dict] = []
        self._alert_rows: list[dict] = []
        self._build_ui()
        self._refresh_steps()
        self._refresh_results()
        self._refresh_alerts()
        self._refresh_home()
        self._refresh_log()
        self.log(f"dws 路径：{resolved_dws}")
        if self._startup_warnings:
            for w in self._startup_warnings:
                self.log(f"启动警告：{w}")
            messagebox.showwarning("启动警告", "\n".join(self._startup_warnings))
        # 定时器自动恢复（D-06）：关闭前在运行，重开后自动继续。
        if self.cfg.timer_running and self.cfg.schedule_interval_minutes > 0:
            self.scheduler.interval_minutes = self.cfg.schedule_interval_minutes
            self.scheduler.start()
            self.log("定时器自动恢复：正在运行，下次运行按间隔执行。")
        self.after(1000, self._tick)
        choice = ask_startup_choice(self)
        self.log(f"启动选择：{choice}")
        if choice == "上传参考视频":
            self.after(100, self.upload_video)
        elif choice == "重新录制":
            self.after(100, lambda: messagebox.showinfo(
                "重新录制", "请到“录制”页：点“开始自动录制”，操作一遍 IM1，\n"
                "再点“停止并保存”。没有 pynput 时请手动添加步骤。"))
        elif choice == "进入练习模式":
            self.after(100, self._goto_practice)

    # ---------- 通用 ----------
    def log(self, msg: str) -> None:
        append_log(APP_LOG_PATH, msg)
        if hasattr(self, "log_text"):
            self.log_text.insert(tk.END, msg + "\n")
            self.log_text.see(tk.END)

    def _select_tab(self, index: int) -> None:
        self.notebook.select(index)

    def _goto_practice(self):
        self._select_tab(1)
        messagebox.showinfo("练习模式",
                            "练习模式用记事本，不用 IM1。\n"
                            "点“一键生成练习步骤”，再点“运行练习”，\n"
                            "就能在“结果”页看到 3 条练习数据。")

    # ---------- 定时器 ----------
    def _tick(self):
        try:
            if self.scheduler.due():
                self.scheduler.mark_run_started()
                try:
                    self.run_one_cycle(source="extract", auto=True)
                finally:
                    self.scheduler.mark_run_finished()
            self._refresh_home()
        except Exception as e:  # noqa: BLE001
            self.log(f"定时器出错：{e}")
        self.after(1000, self._tick)

    def _set_timer_running(self, running: bool) -> None:
        self.scheduler.interval_minutes = self.cfg.schedule_interval_minutes
        if running:
            self.scheduler.start()
        else:
            self.scheduler.stop()
        self.cfg.timer_running = running
        save_config(self.cfg)
        self.log("定时器已开始，按每 %s 分钟自动跑一轮。" % self.cfg.schedule_interval_minutes
                 if running else "定时器已停止，今天不会再自动跑。")
        self._refresh_home()

    # ---------- 界面 ----------
    def _build_ui(self):
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True)
        self.tab_home = ttk.Frame(self.notebook)
        self.tab_record = ttk.Frame(self.notebook)
        self.tab_config = ttk.Frame(self.notebook)
        self.tab_results = ttk.Frame(self.notebook)
        self.tab_send = ttk.Frame(self.notebook)
        self.tab_log = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_home, text="首页")
        self.notebook.add(self.tab_record, text="录制")
        self.notebook.add(self.tab_config, text="配置")
        self.notebook.add(self.tab_results, text="结果")
        self.notebook.add(self.tab_send, text="发送与告警")
        self.notebook.add(self.tab_log, text="日志")
        self._build_home_tab()
        self._build_record_tab()
        self._build_config_tab()
        self._build_results_tab()
        self._build_send_tab()
        self._build_log_tab()

    # ---------- 首页 ----------
    def _build_home_tab(self):
        f = self.tab_home
        self.alert_banner = tk.Label(f, text="", fg="red", font=("", 11, "bold"))
        self.alert_banner.pack(anchor="w", padx=10, pady=(8, 0))
        self.alert_banner.bind("<Button-1>", lambda e: self._select_tab(4))
        card = tk.LabelFrame(f, text="状态", padx=10, pady=8)
        card.pack(fill="x", padx=10, pady=8)
        self.home_timer_label = tk.Label(card, text="", anchor="w", justify="left")
        self.home_timer_label.pack(anchor="w")
        self.home_last_label = tk.Label(card, text="上一轮：还没跑过", anchor="w", justify="left")
        self.home_last_label.pack(anchor="w")
        self.home_today_label = tk.Label(card, text="", anchor="w", justify="left")
        self.home_today_label.pack(anchor="w")
        row = tk.Frame(f)
        row.pack(fill="x", padx=10, pady=8)
        self.btn_start_timer = tk.Button(row, text="▶ 开始定时", font=("", 12),
                                         width=14, command=self.start_timer)
        self.btn_start_timer.pack(side="left", padx=4)
        self.btn_stop_timer = tk.Button(row, text="■ 停止", font=("", 12),
                                        width=14, command=self.stop_timer)
        self.btn_stop_timer.pack(side="left", padx=4)
        self.btn_run_now = tk.Button(row, text="⟳ 立即跑一次", font=("", 12),
                                     width=14, command=self.run_now_clicked)
        self.btn_run_now.pack(side="left", padx=4)
        info = tk.LabelFrame(f, text="现在用的设置", padx=10, pady=8)
        info.pack(fill="x", padx=10, pady=8)
        self.home_settings_label = tk.Label(info, text="", anchor="w", justify="left")
        self.home_settings_label.pack(anchor="w")
        tk.Button(info, text="去改设置", command=lambda: self._select_tab(2)).pack(anchor="w", pady=4)
        # 首次设置向导（只走一次的检查清单，不是挡住程序的弹窗）
        wiz = tk.LabelFrame(f, text="首次设置（只走一次，做完打勾）", padx=10, pady=8)
        wiz.pack(fill="x", padx=10, pady=8)
        self._wizard_vars: dict[str, tk.BooleanVar] = {}
        steps = [
            ("w1", "1. 检查钉钉登录：在安装目录跑 dws auth login，用户扫码登录。",
             "检查钉钉登录", self.wizard_check_login),
            ("w2", "2. 填 @ 参数：在真机上跑 dws chat +send-to-group --help 核实参数名，填进配置页。",
             "去配置页填", lambda: self._select_tab(2)),
            ("w3", "3. 录一次 IM1：在录制页点“开始自动录制”，在 IM1 里完整操作一遍。",
             "去录制页", lambda: self._select_tab(1)),
            ("w4", "4. 校准屏幕：比对录制时的分辨率/缩放和现在是不是一样。",
             "现在校准", self.wizard_calibrate),
            ("w5", "5. 试发 3~5 条：先勾 dry-run 跑一轮，再真发 3~5 条到钉钉群，群里能看到、@ 到人了。",
             "去结果页", lambda: self._select_tab(3)),
        ]
        for key, text, btn_text, cmd in steps:
            r = tk.Frame(wiz)
            r.pack(fill="x", pady=2)
            var = tk.BooleanVar(value=key in (self.cfg.wizard_done or []))
            self._wizard_vars[key] = var
            tk.Checkbutton(r, variable=var,
                           command=lambda k=key, v=var: self._wizard_toggle(k, v)).pack(side="left")
            tk.Label(r, text=text, anchor="w", justify="left", wraplength=620).pack(side="left")
            tk.Button(r, text=btn_text, command=cmd).pack(side="right")

    def _wizard_toggle(self, key: str, var: tk.BooleanVar) -> None:
        done = list(self.cfg.wizard_done or [])
        if var.get() and key not in done:
            done.append(key)
        elif not var.get() and key in done:
            done.remove(key)
        self.cfg.wizard_done = done
        save_config(self.cfg)

    def wizard_check_login(self):
        import subprocess as _sp
        try:
            p = _sp.run([self.cfg.dws_path, "contact", "user", "get-self",
                         "--format", "json"], capture_output=True, text=True, timeout=60)
        except (OSError, _sp.TimeoutExpired) as e:
            messagebox.showerror("检查失败",
                                 f"dws 调用出错：{e}\n当前 dws 路径：{self.cfg.dws_path}\n"
                                 "请先在安装目录跑 dws auth login 扫码登录。")
            return
        if p.returncode == 0 and p.stdout.strip():
            messagebox.showinfo("钉钉登录正常", "能看到自己的信息，钉钉登录是通的。")
            self.log("向导第 1 步：钉钉登录检查通过。")
        else:
            messagebox.showwarning("还没登录",
                                   "没看到自己的信息，请先在安装目录跑 dws auth login 扫码登录。")

    def wizard_calibrate(self):
        now = capture_screen_info()
        note = screen_mismatch_note(self.recorded_screen, now)
        if not self.recorded_screen:
            msg = "录制时没记下屏幕信息，无法比对。建议重新录一次（录制时会自动记屏幕信息）。"
        elif not note:
            msg = (f"屏幕一致：录制时 {self.recorded_screen.get('width')}×{self.recorded_screen.get('height')}，"
                   f"缩放 {int((self.recorded_screen.get('scale') or 1.0) * 100)}%，现在也一样，不用换算。")
        else:
            msg = note
        messagebox.showinfo("校准结果", msg)
        self.log(f"向导第 4 步校准：{msg}")

    def _today_stats(self) -> dict:
        import datetime as _dt
        today = _dt.datetime.now().strftime("%Y%m%d")
        rows = read_jsonl(RESULTS_PATH)
        fetched = sum(1 for r in rows if str(r.get("run_id", "")).startswith(today))
        sent = sum(1 for r in rows if r.get("sent") and str(r.get("run_id", "")).startswith(today))
        failed = sum(1 for a in self.alerts.list_all()
                     if str(a.get("time", "")).startswith(_dt.datetime.now().strftime("%Y-%m-%d"))
                     and a.get("status") == STATUS_UNRESOLVED)
        pending = sum(1 for r in rows if not r.get("sent"))
        return {"fetched": fetched, "sent": sent, "failed": failed, "pending": pending}

    def _refresh_home(self):
        if not hasattr(self, "home_timer_label"):
            return
        un = self.alerts.unresolved_count()
        if un:
            self.alert_banner.config(text=f"⚠ 有 {un} 条消息没发出去，去看看 →（点这里）")
        else:
            self.alert_banner.config(text="✓ 一切正常，没有发失败的消息。", fg="green")
        nxt = self.scheduler.next_run()
        state = "● 正在运行" if self.scheduler.running else "○ 已停止"
        self.home_timer_label.config(
            text=f"定时器：{state}    下次运行：{format_next_run_text(nxt)}")
        self.home_last_label.config(
            text=f"上一轮：{self.cfg.last_run_summary or '还没跑过'}")
        t = self._today_stats()
        self.home_today_label.config(
            text=f"今天：取到 {t['fetched']} 条 · 发出 {t['sent']} 条 · "
                 f"失败 {t['failed']} 条 · 待发送 {t['pending']} 条")
        mode = "手动发送（取到新内容后等你确认再发）" if self.cfg.send_mode == "manual" \
            else "自动发送（取到新内容后直接发钉钉）"
        dry = "（现在是演练，不真发）" if self.cfg.dry_run else "（现在是真发）"
        self.home_settings_label.config(
            text=f"发送方式：{mode} {dry}\n"
                 f"钉钉群：{self.cfg.dingtalk_group or '还没填'} · "
                 f"@ {', '.join(self.cfg.at_phones) or '没填'}\n"
                 f"多久跑一次：{self.cfg.schedule_interval_minutes} 分钟 · "
                 f"录制：共 {len(self.steps)} 步")
        self.btn_start_timer.config(state="disabled" if self.scheduler.running else "normal")
        self.btn_stop_timer.config(state="normal" if self.scheduler.running else "disabled")

    def start_timer(self):
        if self.cfg.schedule_interval_minutes <= 0:
            messagebox.showwarning("还没设间隔", "多久跑一次填的是 0，就是不自动跑。\n请先到“配置”页填一个间隔（比如 5 分钟）。")
            return
        self._set_timer_running(True)
        messagebox.showinfo("定时器已开始",
                            f"已开始按每 {self.cfg.schedule_interval_minutes} 分钟自动跑，\n"
                            "现在先马上跑一轮。")
        self.run_one_cycle(source="extract", auto=False)

    def stop_timer(self):
        self._set_timer_running(False)

    def run_now_clicked(self):
        if self.scheduler.busy:
            messagebox.showinfo("稍等一下", "上一轮还没跑完，稍等一下再点。")
            return
        self.run_one_cycle(source="extract", auto=False)

    # ---------- 录制页 ----------
    def _build_record_tab(self):
        f = self.tab_record
        tk.Label(f, text="录的是“你操作一遍的步骤”，不是视频。视频只给人看“当时是怎么点的”，不会变成自动化。",
                 fg="gray", wraplength=850, justify="left").pack(anchor="w", padx=8, pady=6)
        target_row = tk.Frame(f)
        target_row.pack(anchor="w", padx=8, pady=4)
        tk.Label(target_row, text="录制目标：").pack(side="left")
        self.record_target = tk.StringVar(value="formal")
        tk.Radiobutton(target_row, text="IM1（正式）", variable=self.record_target,
                       value="formal").pack(side="left")
        tk.Radiobutton(target_row, text="记事本（练习，不用 IM1 也能跑通全流程）",
                       variable=self.record_target, value="practice").pack(side="left")
        self.steps_list = tk.Listbox(f, height=14)
        self.steps_list.pack(fill="both", expand=True, padx=8)
        row = tk.Frame(f)
        row.pack(fill="x", padx=8, pady=4)
        tk.Button(row, text="▶ 开始自动录制", command=self.start_record).pack(side="left", padx=2)
        tk.Button(row, text="■ 停止并保存", command=self.stop_record).pack(side="left", padx=2)
        tk.Button(row, text="＋ 添加步骤", command=self.add_step_dialog).pack(side="left", padx=2)
        tk.Button(row, text="↑ 上移", command=lambda: self._move_step(-1)).pack(side="left", padx=2)
        tk.Button(row, text="↓ 下移", command=lambda: self._move_step(1)).pack(side="left", padx=2)
        tk.Button(row, text="删除选中步骤", command=self.delete_step).pack(side="left", padx=2)
        tk.Button(row, text="清空全部步骤", command=self.clear_all_steps,
                  fg="red").pack(side="left", padx=2)
        tk.Button(row, text="保存录制", command=self.save_steps).pack(side="left", padx=2)
        row2 = tk.Frame(f)
        row2.pack(fill="x", padx=8, pady=4)
        tk.Button(row2, text="上传参考视频", command=self.upload_video).pack(side="left", padx=2)
        tk.Button(row2, text="打开参考视频", command=self.open_video).pack(side="left", padx=2)
        tk.Button(row2, text="▶ 一键生成练习步骤", command=self.generate_practice_steps).pack(side="left", padx=2)
        tk.Button(row2, text="运行练习", command=self.run_practice).pack(side="left", padx=2)
        tk.Button(row2, text="清空练习数据", command=self.clear_practice_data).pack(side="left", padx=2)
        self.screen_label = tk.Label(f, text="", fg="gray", wraplength=850, justify="left")
        self.screen_label.pack(anchor="w", padx=8)
        self.video_label = tk.Label(f, text=f"参考视频：{self.cfg.reference_video_path or '未上传'}",
                                    fg="gray", wraplength=850, justify="left")
        self.video_label.pack(anchor="w", padx=8)
        self._refresh_screen_label()

    def _refresh_screen_label(self):
        s = self.recorded_screen
        if s:
            self.screen_label.config(
                text=f"录制时的屏幕：{s.get('width')}×{s.get('height')}，"
                     f"缩放 {int((s.get('scale') or 1.0) * 100)}%。回放前会自动比对，"
                     "不一样会按比例换算并提示你。")
        else:
            self.screen_label.config(text="录制时的屏幕：未记录（旧录制）。建议重新录一次，录制时会自动记下屏幕信息。")

    def _refresh_steps(self):
        self.steps_list.delete(0, tk.END)
        for i, s in enumerate(self.steps):
            self.steps_list.insert(tk.END, f"{i + 1}. [{STEP_SPECS.get(s.get('type'), {}).get('label', s.get('type'))}] {describe_step(s)}")
        if not self.steps:
            self.steps_list.insert(tk.END, "还没有步骤，点“开始自动录制”录一次，或点“＋ 添加步骤”手动加。")
        if hasattr(self, "screen_label"):
            self._refresh_screen_label()
        if hasattr(self, "home_settings_label"):
            self._refresh_home()

    def start_record(self):
        try:
            self.recorder = StepRecorder()
            self.recorder.start()
            self.log("开始自动录制：请去操作 IM1（点群、点搜索、输条件、复制）…")
            messagebox.showinfo("录制中", "已开始录制。操作完成后回这里点“■ 停止并保存”。\n普通打字不录，打字请用“添加步骤 → 输入文字”。")
        except RuntimeError as e:
            messagebox.showwarning("无法自动录制", str(e))

    def stop_record(self):
        if not self.recorder:
            messagebox.showwarning("提示", "没有正在进行的录制。")
            return
        self.steps = self.recorder.stop()
        if self.recorder.screen:
            self.recorded_screen = self.recorder.screen
        self.recorder = None
        self.save_steps()
        self._refresh_steps()
        self.log(f"录制结束，共 {len(self.steps)} 步，已保存到 {RECORDING_PATH}")

    def upload_video(self):
        path = filedialog.askopenfilename(
            title="选择参考视频（仅作人工参考，不会转成自动化）",
            filetypes=[("视频", "*.mp4 *.mov *.avi *.mkv"), ("全部", "*.*")])
        if not path:
            return
        dest = store_reference_video(path)
        self.cfg.reference_video_path = dest
        save_config(self.cfg)
        self.video_label.config(text=f"参考视频：{dest}")
        self.log(f"已上传参考视频：{dest}（仅人工参考）")

    def open_video(self):
        p = self.cfg.reference_video_path
        if not p or not os.path.exists(p):
            messagebox.showwarning("提示", "还没有参考视频，请先上传。")
            return
        if sys.platform.startswith("win"):
            os.startfile(p)  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.run(["open", p], check=False)
        else:
            subprocess.run(["xdg-open", p], check=False)

    def add_step_dialog(self):
        win = tk.Toplevel(self)
        win.title("添加步骤")
        win.geometry("520x380")
        tk.Label(win, text="类型：").grid(row=0, column=0, sticky="e", padx=6, pady=6)
        type_names = [(k, v["label"]) for k, v in STEP_SPECS.items()]
        typ = ttk.Combobox(win, values=[label for _, label in type_names],
                           state="readonly", width=20)
        typ.set("点击")
        typ.grid(row=0, column=1, sticky="w", padx=6, pady=6)
        purpose = tk.Label(win, text="", wraplength=460, justify="left", fg="gray")
        purpose.grid(row=1, column=0, columnspan=2, sticky="w", padx=6)
        form_frame = tk.Frame(win)
        form_frame.grid(row=2, column=0, columnspan=2, sticky="we", padx=6, pady=6)
        common_label = tk.Label(win, text="", fg="gray", wraplength=460, justify="left")
        common_label.grid(row=3, column=0, columnspan=2, sticky="w", padx=6)
        tk.Label(win, text="生成的步骤（给懂的人核对）：").grid(row=4, column=0, columnspan=2,
                                                             sticky="w", padx=6)
        preview = tk.Label(win, text="", wraplength=460, justify="left",
                           bg="#f0f0f0", anchor="w")
        preview.grid(row=5, column=0, columnspan=2, sticky="we", padx=6)
        # 高级入口：直接贴 JSON（默认收起）
        adv_var = tk.BooleanVar(value=False)
        adv_text = tk.Text(win, height=3, width=58)
        tk.Checkbutton(win, text="高级：直接贴 JSON",
                       variable=adv_var,
                       command=lambda: (adv_text.grid(row=7, column=0, columnspan=2, padx=6)
                                        if adv_var.get() else adv_text.grid_forget())
                       ).grid(row=6, column=0, columnspan=2, sticky="w", padx=6)
        fields: dict[str, tk.Entry] = {}
        current = {"type": "click"}

        def rebuild(*_a):
            for w in form_frame.winfo_children():
                w.destroy()
            fields.clear()
            label = typ.get()
            t = next((k for k, v in type_names if v == label), "click")
            current["type"] = t
            spec = STEP_SPECS[t]
            purpose.config(text=spec["purpose"])
            common_label.config(text=spec.get("common", ""))
            for i, (name, flabel, kind, hint) in enumerate(spec["fields"]):
                tk.Label(form_frame, text=flabel + "：").grid(row=i, column=0, sticky="e")
                ent = tk.Entry(form_frame, width=40)
                ent.grid(row=i, column=1, sticky="w")
                ent.insert(0, hint.split("，例如")[-1].replace("例如 ", "") if "例如" in hint else "")
                ent.bind("<KeyRelease>", update_preview)
                fields[name] = ent
                tk.Label(form_frame, text=hint, fg="gray").grid(row=i, column=2, sticky="w")
            if not spec["fields"]:
                tk.Label(form_frame, text="这一步没有要填的，直接点“添加”就行。",
                         fg="gray").grid(row=0, column=0, columnspan=2, sticky="w")
            update_preview()

        def update_preview(*_a):
            t = current["type"]
            try:
                values = {k: e.get() for k, e in fields.items()}
                step = build_step_from_form(t, values)
                preview.config(text=json.dumps(step, ensure_ascii=False), fg="black")
            except Exception as e:  # noqa: BLE001
                preview.config(text=f"还没填全：{e}", fg="gray")

        def ok():
            t = current["type"]
            try:
                if adv_var.get() and adv_text.get("1.0", tk.END).strip():
                    params = json.loads(adv_text.get("1.0", tk.END))
                    step = new_step(t, **{k: v for k, v in params.items() if k != "type"})
                else:
                    values = {k: e.get() for k, e in fields.items()}
                    step = build_step_from_form(t, values)
            except Exception as e:  # noqa: BLE001
                messagebox.showerror("步骤无效", str(e))
                return
            self.steps.append(step)
            self._refresh_steps()
            win.destroy()

        typ.bind("<<ComboboxSelected>>", rebuild)
        rebuild()
        tk.Button(win, text="添加", command=ok).grid(row=8, column=1, pady=10, sticky="e")

    def _move_step(self, delta: int):
        sel = self.steps_list.curselection()
        if not sel:
            return
        i = sel[0]
        j = i + delta
        if j < 0 or j >= len(self.steps):
            return
        self.steps[i], self.steps[j] = self.steps[j], self.steps[i]
        self._refresh_steps()
        self.steps_list.selection_set(j)

    def delete_step(self):
        sel = self.steps_list.curselection()
        if not sel:
            return
        i = sel[0]
        if i >= len(self.steps):
            return
        if not messagebox.askyesno("删除步骤", f"确定删除第 {i + 1} 步吗？\n{describe_step(self.steps[i])}"):
            return
        del self.steps[i]
        self._refresh_steps()

    def clear_all_steps(self):
        n = len(self.steps)
        if n == 0:
            messagebox.showinfo("提示", "已经没有步骤了，不用清空。")
            return
        if not messagebox.askyesno("清空全部步骤",
                                   f"将删除全部 {n} 步，此操作不可恢复，确定吗？\n"
                                   "（只删步骤清单，不影响配置、结果、历史和已发送记录。）"):
            return
        self.steps = clear_steps()
        self.save_steps()
        self._refresh_steps()
        self.log(f"已清空全部步骤（原 {n} 步）")

    def save_steps(self):
        try:
            save_recording_doc(self.steps, RECORDING_PATH, screen=self.recorded_screen)
            self.log(f"录制已保存：{RECORDING_PATH}，共 {len(self.steps)} 步")
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("保存失败", str(e))

    # ---------- 练习模式 ----------
    def generate_practice_steps(self):
        steps = build_practice_steps()
        try:
            save_recording_doc(steps, PRACTICE_RECORDING_PATH, screen={})
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("生成失败", str(e))
            return
        self.log(f"已生成练习步骤：共 {len(steps)} 步（打开记事本 → 输入 3 条测试消息 → 全选复制）。")
        messagebox.showinfo("练习步骤已生成",
                            "已生成 9 步练习步骤（打开记事本 → 输入 3 条测试消息 → 全选复制）。\n"
                            "点“运行练习”就能在“结果”页看到 3 条练习数据。")

    def run_practice(self):
        if sys.platform == "win32":
            try:
                from replay import RealDriver
                driver = RealDriver(copy_wait_ms=self.cfg.copy_wait_ms)
            except RuntimeError as e:
                messagebox.showerror("驱动不可用", str(e))
                return
            steps = build_practice_steps()
            try:
                engine = ReplayEngine(driver, on_log=self.log)
                engine.run(steps)
                raw = driver.get_clipboard()
            except Exception as e:  # noqa: BLE001
                messagebox.showerror("练习失败", f"回放练习步骤时出错：{e}")
                return
            res = run_practice_extract(self.cfg, None, RESULTS_PATH,
                                       on_log=self.log, clipboard_text=raw)
        else:
            res = run_practice_extract(self.cfg, None, RESULTS_PATH, on_log=self.log)
        self._refresh_results()
        self._refresh_home()
        self._select_tab(3)
        messagebox.showinfo("练习完成",
                            f"练习提取完成：取到 {res['fetched']} 条，新内容 {res['new']} 条。\n"
                            "去“结果”页看看，练习数据都标着“练习”两个字。\n"
                            "想发到钉钉群的话，在结果页勾选后点“发送选中到钉钉”。")

    def clear_practice_data(self):
        rows = read_jsonl(RESULTS_PATH)
        kept = [r for r in rows if r.get("source") != "practice"]
        removed = len(rows) - len(kept)
        if removed == 0:
            messagebox.showinfo("提示", "没有练习数据，不用清空。")
            return
        if not messagebox.askyesno("清空练习数据", f"将删除 {removed} 条练习数据，正式数据不受影响，确定吗？"):
            return
        with open(RESULTS_PATH, "w", encoding="utf-8") as fh:
            for r in kept:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        self._refresh_results()
        self._refresh_home()
        self.log(f"已清空练习数据 {removed} 条")

    # ---------- 配置页 ----------
    def _build_config_tab(self):
        f = self.tab_config
        self.entries: dict[str, tk.Entry] = {}
        self.config_hints: dict[str, str] = {}
        # 通用组在上，IM1 专属组在下；每字段下面一句大白话说明。
        gen = tk.LabelFrame(f, text="通用设置（天天都可能改）", padx=8, pady=6)
        gen.pack(fill="x", padx=8, pady=6)
        im1 = tk.LabelFrame(f, text="IM1 设置（只在正式提取时用，练习时可留空）", padx=8, pady=6)
        im1.pack(fill="x", padx=8, pady=6)
        generic_fields = [
            ("schedule_interval_minutes", "多久跑一次（分钟）：",
             "每隔这么久自动查一次有没有新消息。默认 5 分钟，最短 1 分钟，最长 1440 分钟（一天）。填 0 就是不自动跑。"),
            ("history_retention_days", "历史记录保留（天）：",
             "以前发过的内容记多少天，到期自动删掉。默认 90 天，填 0 表示一直保留。"),
            ("alert_retention_days", "告警保留（天）：",
             "发失败的记录保留多少天，到期自动清理。默认 30 天，填 0 表示一直保留。"),
            ("dingtalk_group", "钉钉群名：", "消息发到哪个钉钉群，填群名。必填。"),
            ("at_phones", "@ 谁（手机号，逗号分隔）：",
             "每条消息都 @ 这些人，填手机号，多个用逗号隔开。短期内固定。"),
            ("dws_extra_args", "@ 参数（核实后填）：",
             "配置时在真机上跑 dws chat +send-to-group --help 核实参数名，核实后填在这里，例如 --at-users {user_ids}。没核实就留空，留空时只发正文，不会假装 @ 到了。"),
            ("dws_path", "dws 路径：",
             "程序启动时会自动找到打包自带的 dws，一般不用改。找不到时点“自动查找”。"),
            ("delay_min_ms", "发送间隔下限（毫秒）：", "两条消息之间至少隔多久再发。"),
            ("delay_max_ms", "发送间隔上限（毫秒）：",
             "两条消息之间隔 2~3 秒再发，别改太小，会被钉钉限流。"),
            ("batch_size", "每批条数：", "每发满这么多条记一次批次日志。"),
            ("copy_wait_ms", "复制后等多久再读（毫秒）：",
             "每次按 Ctrl+C 后等多久再读剪贴板，默认 500 毫秒。读不到内容时可以调大。"),
        ]
        row = 0
        for key, label, hint in generic_fields:
            tk.Label(gen, text=label).grid(row=row, column=0, sticky="e", padx=6, pady=2)
            ent = tk.Entry(gen, width=58)
            ent.grid(row=row, column=1, sticky="w", padx=6, pady=2)
            val = getattr(self.cfg, key)
            if isinstance(val, list):
                val = " ".join(val) if key == "dws_extra_args" else ",".join(val)
            ent.insert(0, str(val))
            self.entries[key] = ent
            row += 1
            tk.Label(gen, text=hint, fg="gray", wraplength=650,
                     justify="left").grid(row=row, column=1, sticky="w", padx=6)
            row += 1
        tk.Button(gen, text="自动查找 dws", command=self._refind_dws).grid(
            row=row, column=1, sticky="w", padx=6, pady=4)
        row += 1
        # 发送方式
        tk.Label(gen, text="发送方式：").grid(row=row, column=0, sticky="e", padx=6, pady=2)
        self.send_mode_var = tk.StringVar(value=self.cfg.send_mode)
        mode_row = tk.Frame(gen)
        mode_row.grid(row=row, column=1, sticky="w", padx=6, pady=2)
        tk.Radiobutton(mode_row, text="手动发送", variable=self.send_mode_var,
                       value="manual").pack(side="left")
        tk.Radiobutton(mode_row, text="自动发送", variable=self.send_mode_var,
                       value="auto").pack(side="left")
        row += 1
        tk.Label(gen, text="手动：取到新内容后停下来，等你在“结果”页确认再发。\n"
                           "自动：取到新内容后直接发钉钉，不再等你确认。（切到“自动”时会再问你一次）",
                 fg="gray", wraplength=650, justify="left").grid(row=row, column=1, sticky="w", padx=6)
        row += 1
        self.dry_var = tk.BooleanVar(value=self.cfg.dry_run)
        tk.Checkbutton(gen, text="只演练，不真发（dry-run）",
                       variable=self.dry_var).grid(row=row, column=1, sticky="w", padx=6)
        row += 1
        tk.Label(gen, text="勾上后只打印要发的命令，不会真的发到钉钉群。勾上时自动发送不生效。",
                 fg="gray", wraplength=650, justify="left").grid(row=row, column=1, sticky="w", padx=6)
        # IM1 组
        im1_fields = [
            ("im1_app_path", "IM1 程序路径：", "IM1 客户端 exe 的完整路径，可留空。"),
            ("im1_group_name", "IM1 置顶群名：", "正式提取时必填；练习模式下留空不报错。"),
            ("search_person", "搜索指定人员：", "只搬这个人发的消息，正式提取时必填。"),
            ("search_type", "搜索筛选-类型：", "消息类型筛选，空 = 不限。"),
            ("search_date_from", "搜索筛选-开始日期：", "格式 2026-01-01，空 = 不限。"),
            ("search_date_to", "搜索筛选-结束日期：", "格式 2026-01-01，空 = 不限。"),
        ]
        for i, (key, label, hint) in enumerate(im1_fields):
            r = i * 2
            tk.Label(im1, text=label).grid(row=r, column=0, sticky="e", padx=6, pady=2)
            ent = tk.Entry(im1, width=58)
            ent.grid(row=r, column=1, sticky="w", padx=6, pady=2)
            ent.insert(0, str(getattr(self.cfg, key)))
            self.entries[key] = ent
            tk.Label(im1, text=hint, fg="gray", wraplength=650,
                     justify="left").grid(row=r + 1, column=1, sticky="w", padx=6)
        btn_row = tk.Frame(f)
        btn_row.pack(fill="x", padx=8, pady=6)
        tk.Button(btn_row, text="保存配置", command=self.save_config_ui).pack(side="left", padx=4)
        tk.Button(btn_row, text="恢复默认", command=self.reset_config_ui).pack(side="left", padx=4)
        self.config_saved_label = tk.Label(btn_row, text="", fg="green")
        self.config_saved_label.pack(side="left", padx=8)
        tk.Label(f, text="保存后立即生效，不用重启；定时器间隔改了，下一轮就按新的跑。",
                 fg="gray").pack(anchor="w", padx=8)
        tk.Label(f, text="@ 提示：" + at_fallback_note(), fg="gray", wraplength=800,
                 justify="left").pack(anchor="w", padx=8, pady=6)

    def _refind_dws(self):
        resolved = resolve_dws_path()
        self.entries["dws_path"].delete(0, tk.END)
        self.entries["dws_path"].insert(0, resolved)
        messagebox.showinfo("自动查找", f"找到的 dws 路径：{resolved}\n点“保存配置”生效。")

    def save_config_ui(self):
        new_mode = self.send_mode_var.get()
        if new_mode == "auto" and self.cfg.send_mode != "auto":
            if not messagebox.askyesno("打开自动发送",
                                       "自动模式下取到新内容后将直接发钉钉，不再等你确认。\n"
                                       "确定打开吗？（随时可以改回手动）"):
                self.send_mode_var.set(self.cfg.send_mode)
                return
        for key, ent in self.entries.items():
            v = ent.get().strip()
            if key == "at_phones":
                setattr(self.cfg, key, [p.strip() for p in v.split(",") if p.strip()])
            elif key == "dws_extra_args":
                setattr(self.cfg, key, v.split() if v else [])
            elif key in ("delay_min_ms", "delay_max_ms", "batch_size",
                         "schedule_interval_minutes", "history_retention_days",
                         "alert_retention_days", "copy_wait_ms"):
                try:
                    setattr(self.cfg, key, int(v))
                except ValueError:
                    messagebox.showerror("配置错误", f"“{key}”应填一个整数，你填的是“{v}”")
                    return
            else:
                setattr(self.cfg, key, v)
        self.cfg.dry_run = self.dry_var.get()
        self.cfg.send_mode = new_mode
        errs = validate(self.cfg)
        if errs:
            messagebox.showerror("配置还没填对", "\n".join(errs))
            return
        save_config(self.cfg)
        self.scheduler.interval_minutes = self.cfg.schedule_interval_minutes
        self.config_saved_label.config(text="已保存 ✓")
        self.log("配置已保存，立即生效，不用重启。")
        self._refresh_home()

    def reset_config_ui(self):
        if not messagebox.askyesno("恢复默认",
                                   "恢复后定时器间隔回到 5 分钟、发送方式回到手动、\n"
                                   "只演练回到勾选，确定吗？"):
            return
        self.cfg = Config()
        save_config(self.cfg)
        for key, ent in self.entries.items():
            ent.delete(0, tk.END)
            val = getattr(self.cfg, key)
            if isinstance(val, list):
                val = " ".join(val) if key == "dws_extra_args" else ",".join(val)
            ent.insert(0, str(val))
        self.send_mode_var.set("manual")
        self.dry_var.set(True)
        self.scheduler.interval_minutes = 5
        self.log("配置已恢复默认。")
        self._refresh_home()

    # ---------- 结果页 ----------
    def _build_results_tab(self):
        f = self.tab_results
        self.summary_label = tk.Label(f, text="还没有跑过。等下一轮定时运行，或点首页的“立即跑一次”。",
                                      anchor="w", justify="left", wraplength=850)
        self.summary_label.pack(fill="x", padx=8, pady=6)
        self.overflow_label = tk.Label(f, text="", fg="#8a6d00", wraplength=850,
                                       justify="left")
        self.overflow_label.pack(fill="x", padx=8)
        filt = tk.Frame(f)
        filt.pack(fill="x", padx=8, pady=4)
        tk.Label(filt, text="筛选：").pack(side="left")
        self.result_filter = tk.StringVar(value="全部")
        tk.OptionMenu(filt, self.result_filter, "全部", "新内容", "已发送", "发送失败",
                      command=lambda _v: self._refresh_results()).pack(side="left")
        self.result_count_label = tk.Label(filt, text="")
        self.result_count_label.pack(side="left", padx=10)
        cols = ("send", "sender", "sent_at", "text", "status", "source")
        self.results_tree = ttk.Treeview(f, columns=cols, show="headings", height=18)
        for c, w, t in (("send", 40, "发?"), ("sender", 80, "发送人"),
                        ("sent_at", 130, "时间"), ("text", 380, "内容"),
                        ("status", 80, "状态"), ("source", 60, "来源")):
            self.results_tree.heading(c, text=t)
            self.results_tree.column(c, width=w)
        self.results_tree.pack(fill="both", expand=True, padx=8)
        self.results_tree.bind("<Double-1>", self._toggle_result_row)
        btn = tk.Frame(f)
        btn.pack(fill="x", padx=8, pady=6)
        tk.Button(btn, text="全选", command=self._select_all_results).pack(side="left", padx=2)
        tk.Button(btn, text="只选新内容", command=self._select_new_results).pack(side="left", padx=2)
        tk.Button(btn, text="删除选中", command=self._delete_selected_results).pack(side="left", padx=2)
        tk.Button(btn, text="导出", command=self._export_results).pack(side="left", padx=2)
        tk.Button(btn, text="▶ 发送选中到钉钉", command=self.send_selected_clicked).pack(side="left", padx=6)
        tk.Button(btn, text="看全文", command=self._show_full_text).pack(side="left", padx=2)
        self.send_hint_label = tk.Label(f, text="", fg="gray", anchor="w", justify="left")
        self.send_hint_label.pack(fill="x", padx=8)

    def _status_text(self, row: dict) -> str:
        if row.get("status") == "failed" or row.get("send_failed"):
            return "发送失败"
        if row.get("sent"):
            return "已发送"
        if row.get("copy_failed"):
            return "复制失败"
        return "新内容"

    def _refresh_results(self):
        if not hasattr(self, "results_tree"):
            return
        rows = read_jsonl(RESULTS_PATH)
        self._results_rows = rows
        filt = self.result_filter.get() if hasattr(self, "result_filter") else "全部"
        for item in self.results_tree.get_children():
            self.results_tree.delete(item)
        shown = 0
        for r in rows:
            st = self._status_text(r)
            if filt == "新内容" and st != "新内容":
                continue
            if filt == "已发送" and st != "已发送":
                continue
            if filt == "发送失败" and st != "发送失败":
                continue
            key = r.get("key", "")
            checked = "☑" if self._selected.get(key, st == "新内容") else "☐"
            src = "练习" if r.get("source") == "practice" else "正式"
            text = (r.get("text") or "")[:30]
            if len(r.get("text") or "") > 30:
                text += "…"
            tag = "failed" if st in ("发送失败", "复制失败") else ""
            self.results_tree.insert("", tk.END, iid=key or None,
                                     values=(checked, r.get("sender") or "（没解析出来）",
                                             r.get("sent_at") or "（没解析出来）",
                                             text, st, src), tags=(tag,))
            shown += 1
        self.results_tree.tag_configure("failed", background="#ffe0e0")
        self.result_count_label.config(text=f"共 {len(rows)} 条 · 已选 "
                                           f"{sum(1 for k, v in self._selected.items() if v)} 条")
        if self._needs_confirm:
            self.overflow_label.config(
                text="⚠ 上一轮取到的新内容远超平时（平时每轮不到 10 条），自动发送已暂停，"
                     "请检查确认后手动点“发送选中到钉钉”。")
        else:
            self.overflow_label.config(text="")
        if self.cfg.send_mode == "auto":
            self.send_hint_label.config(
                text="自动发送已打开：取到新内容后会自动发，不用手动点发送。想改回手动去“配置”页。")
        else:
            self.send_hint_label.config(text="手动模式：先勾选要发的消息，再点“发送选中到钉钉”。")

    def _toggle_result_row(self, event):
        item = self.results_tree.identify_row(event.y)
        if not item:
            return
        cur = self._selected.get(item, False)
        # 默认勾选新内容行；第一次点按当前显示反选。
        self._selected[item] = not cur
        self._refresh_results()

    def _select_all_results(self):
        for r in self._results_rows:
            if r.get("key"):
                self._selected[r["key"]] = True
        self._refresh_results()

    def _select_new_results(self):
        for r in self._results_rows:
            if r.get("key"):
                self._selected[r["key"]] = self._status_text(r) == "新内容"
        self._refresh_results()

    def _selected_rows(self) -> list[dict]:
        return [r for r in self._results_rows
                if r.get("key") and self._selected.get(r["key"], self._status_text(r) == "新内容")]

    def _delete_selected_results(self):
        rows = self._selected_rows()
        if not rows:
            messagebox.showinfo("提示", "先勾选要删除的消息。")
            return
        if not messagebox.askyesno("删除选中",
                                   f"确定删除选中的 {len(rows)} 条吗？\n"
                                   "删了可以从历史记录里找回来，但要重新提取才能看到全文。"):
            return
        keys = {r.get("key") for r in rows}
        kept = [r for r in read_jsonl(RESULTS_PATH) if r.get("key") not in keys]
        with open(RESULTS_PATH, "w", encoding="utf-8") as fh:
            for r in kept:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        for k in keys:
            self._selected.pop(k, None)
        self._refresh_results()
        self._refresh_home()
        self.log(f"已删除 {len(rows)} 条结果（可从历史库恢复指纹，需重新提取看全文）。")

    def _export_results(self):
        path = filedialog.asksaveasfilename(
            title="导出结果", defaultextension=".txt",
            filetypes=[("文本", "*.txt"), ("全部", "*.*")])
        if not path:
            return
        rows = read_jsonl(RESULTS_PATH)
        with open(path, "w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(f"{r.get('sent_at', '')} {r.get('sender', '')} "
                         f"[{self._status_text(r)}]\n{r.get('text', '')}\n\n")
        messagebox.showinfo("已导出", f"已导出 {len(rows)} 条到：{path}")

    def _show_full_text(self):
        sel = self.results_tree.selection()
        if not sel:
            messagebox.showinfo("提示", "先在表格里点一条消息。")
            return
        row = next((r for r in self._results_rows if r.get("key") == sel[0]), None)
        if not row:
            return
        messagebox.showinfo("全文",
                            f"{row.get('sender', '')} {row.get('sent_at', '')}\n\n"
                            f"{row.get('text', '')}")

    def send_selected_clicked(self):
        rows = self._selected_rows()
        if not rows:
            messagebox.showinfo("提示", "先勾选要发的消息。")
            return
        if self.cfg.send_mode == "auto":
            messagebox.showinfo("自动模式", "自动发送已打开，取到新内容后会自动发，不用手动点发送。")
            return
        self._send_items(rows, run_id=new_run_id())

    # ---------- 发送与告警页 ----------
    def _build_send_tab(self):
        f = self.tab_send
        prog = tk.LabelFrame(f, text="发送进度", padx=8, pady=6)
        prog.pack(fill="x", padx=8, pady=6)
        self.send_progress_label = tk.Label(prog, text="还没发送过。", anchor="w", justify="left")
        self.send_progress_label.pack(anchor="w")
        self.send_progress = ttk.Progressbar(prog, length=400, mode="determinate")
        self.send_progress.pack(fill="x", pady=4)
        self.send_mode_label = tk.Label(prog, text="", anchor="w", justify="left", fg="gray")
        self.send_mode_label.pack(anchor="w")
        al = tk.LabelFrame(f, text="告警（发失败的消息都在这里，不会混进日志）", padx=8, pady=6)
        al.pack(fill="both", expand=True, padx=8, pady=6)
        self.alert_count_label = tk.Label(al, text="未处理告警：0 条", anchor="w")
        self.alert_count_label.pack(anchor="w")
        cols = ("time", "sender", "text", "reason", "status")
        self.alerts_tree = ttk.Treeview(al, columns=cols, show="headings", height=10)
        for c, w, t in (("time", 130, "失败时间"), ("sender", 80, "发送人"),
                        ("text", 300, "哪条消息"), ("reason", 220, "失败原因"),
                        ("status", 80, "状态")):
            self.alerts_tree.heading(c, text=t)
            self.alerts_tree.column(c, width=w)
        self.alerts_tree.pack(fill="both", expand=True)
        btn = tk.Frame(al)
        btn.pack(fill="x", pady=6)
        tk.Button(btn, text="重发这条", command=self._retry_alert).pack(side="left", padx=2)
        tk.Button(btn, text="标记已处理", command=self._resolve_alert).pack(side="left", padx=2)
        tk.Button(btn, text="标记全部已处理", command=self._resolve_all_alerts).pack(side="left", padx=2)
        tk.Button(btn, text="清空已处理", command=self._clear_resolved_alerts).pack(side="left", padx=2)

    def _refresh_alerts(self):
        if not hasattr(self, "alerts_tree"):
            return
        rows = self.alerts.list_all()
        rows.sort(key=lambda r: r.get("time", ""), reverse=True)
        self._alert_rows = rows
        for item in self.alerts_tree.get_children():
            self.alerts_tree.delete(item)
        for r in rows:
            status = {"unresolved": "未处理", "resolved": "已处理",
                      "resent": "已重发成功"}.get(r.get("status"), r.get("status"))
            text = (r.get("text") or "")[:30]
            self.alerts_tree.insert("", tk.END, iid=r.get("alert_id"),
                                    values=(r.get("time"), r.get("sender") or "",
                                            text, r.get("reason") or "", status))
        un = self.alerts.unresolved_count()
        self.alert_count_label.config(text=f"未处理告警：{un} 条（保留 {self.cfg.alert_retention_days} 天，到期自动清理）")
        mode = "手动发送" if self.cfg.send_mode == "manual" else "自动发送"
        dry = "演练中，只打印命令，不真发" if self.cfg.dry_run else "正在真发"
        self.send_mode_label.config(
            text=f"发送模式：{mode} · 钉钉群：{self.cfg.dingtalk_group or '还没填'} · "
                 f"@ {', '.join(self.cfg.at_phones) or '没填'} · {dry}")

    def _selected_alert(self):
        sel = self.alerts_tree.selection()
        if not sel:
            return None
        return next((r for r in self._alert_rows if r.get("alert_id") == sel[0]), None)

    def _retry_alert(self):
        row = self._selected_alert()
        if not row:
            messagebox.showinfo("提示", "先在告警列表里点一条。")
            return
        items = [r for r in read_jsonl(RESULTS_PATH) if r.get("key") == row.get("key")]
        if not items:
            messagebox.showwarning("找不到了",
                                   "结果库里已经没有这条消息了（可能已被删除），请重新提取。")
            return
        self._send_items(items, run_id=row.get("run_id") or new_run_id(),
                         retry_alert_id=row.get("alert_id"))

    def _resolve_alert(self):
        row = self._selected_alert()
        if not row:
            messagebox.showinfo("提示", "先在告警列表里点一条。")
            return
        self.alerts.mark_resolved(row["alert_id"])
        self._refresh_alerts()
        self._refresh_home()

    def _resolve_all_alerts(self):
        n = self.alerts.unresolved_count()
        if n == 0:
            return
        if not messagebox.askyesno("标记全部已处理", f"将把 {n} 条未处理告警都标成已处理，确定吗？"):
            return
        self.alerts.mark_all_resolved()
        self._refresh_alerts()
        self._refresh_home()

    def _clear_resolved_alerts(self):
        if not messagebox.askyesno("清空已处理", "将删除全部已处理的告警，确定吗？"):
            return
        n = self.alerts.clear_resolved()
        self._refresh_alerts()
        self.log(f"已清空 {n} 条已处理告警")

    # ---------- 日志页 ----------
    def _build_log_tab(self):
        top = tk.Frame(self.tab_log)
        top.pack(fill="x", padx=8, pady=4)
        tk.Button(top, text="只看今天", command=lambda: self._refresh_log("today")).pack(side="left", padx=2)
        tk.Button(top, text="只看错误", command=lambda: self._refresh_log("errors")).pack(side="left", padx=2)
        tk.Button(top, text="看全部", command=lambda: self._refresh_log("all")).pack(side="left", padx=2)
        tk.Button(top, text="导出日志", command=self._export_log).pack(side="left", padx=2)
        self.log_text = tk.Text(self.tab_log, height=30)
        self.log_text.pack(fill="both", expand=True, padx=8, pady=8)

    def _refresh_log(self, mode: str = "all"):
        if not hasattr(self, "log_text"):
            return
        self.log_text.delete("1.0", tk.END)
        if not os.path.exists(APP_LOG_PATH):
            return
        import datetime as _dt
        today = _dt.datetime.now().strftime("%Y-%m-%d")
        with open(APP_LOG_PATH, "r", encoding="utf-8") as f:
            lines = f.readlines()
        if mode == "today":
            lines = [l for l in lines if today in l]
        elif mode == "errors":
            lines = [l for l in lines if any(k in l for k in ("失败", "错误", "警告", "找不到"))]
        self.log_text.insert(tk.END, "".join(lines))
        self.log_text.see(tk.END)

    def _export_log(self):
        path = filedialog.asksaveasfilename(title="导出日志", defaultextension=".log",
                                            filetypes=[("日志", "*.log"), ("全部", "*.*")])
        if not path:
            return
        if os.path.exists(APP_LOG_PATH):
            shutil.copyfile(APP_LOG_PATH, path)
            messagebox.showinfo("已导出", f"日志已导出到：{path}")

    # ---------- 跑一轮：提取 → 去重 → 按发送模式处理 ----------
    def run_one_cycle(self, source: str = "extract", auto: bool = False):
        """一轮完整流程。source: extract 正式 / practice 练习。
        auto=True 表示由定时器触发（自动模式下才自动发）。"""
        if source == "practice":
            res = run_practice_extract(self.cfg, None, RESULTS_PATH, on_log=self.log)
            self._after_run(res, auto=False)
            return res
        errs = validate_im1(self.cfg)
        if errs:
            messagebox.showerror("正式提取还没准备好", "\n".join(errs))
            return {"error": "config", "fetched": 0, "new": 0, "duplicate": 0}
        if sys.platform != "win32":
            messagebox.showwarning("仅 Windows",
                                   "IM1 GUI 回放只能在 Windows 上运行，当前是 Linux 测试环境。\n"
                                   "想验证全流程请用“录制”页的练习模式（记事本）。")
            return {"error": "not_windows", "fetched": 0, "new": 0, "duplicate": 0}
        if not self.steps:
            messagebox.showwarning("还没有步骤",
                                   "还没有录制步骤。请先到“录制”页录一次 IM1，\n"
                                   "或点“＋ 添加步骤”手动加。")
            return {"error": "no_steps", "fetched": 0, "new": 0, "duplicate": 0}
        # 校准：录制时的屏幕与现在比对，不一致就提示并按比例换算。
        now_screen = capture_screen_info()
        note = screen_mismatch_note(self.recorded_screen, now_screen)
        if note:
            self.log(f"校准提示：{note}")
            messagebox.showinfo("屏幕变了", note)
        steps = scale_steps(self.steps, self.recorded_screen, now_screen)
        try:
            from replay import RealDriver
            driver = RealDriver(copy_wait_ms=self.cfg.copy_wait_ms)
        except RuntimeError as e:
            messagebox.showerror("驱动不可用", str(e))
            return {"error": "driver", "fetched": 0, "new": 0, "duplicate": 0}
        self.scheduler.mark_run_started()
        try:
            res = run_extract_cycle(driver, steps, self.cfg, self.history,
                                    RESULTS_PATH, on_log=self.log, source="extract")
        finally:
            self.scheduler.mark_run_finished()
        self._after_run(res, auto=auto)
        return res

    def _after_run(self, res: dict, auto: bool):
        if res.get("error") == "anchor_not_found":
            messagebox.showwarning("找不到搜索结果列表",
                                   "找不到 IM1 的搜索结果列表，可能是 IM1 界面变了。\n"
                                   "请到“录制”页重新录一下锚点，再跑一次。")
            self._refresh_results()
            self._refresh_home()
            return
        if res.get("error"):
            self.log(f"本轮失败：{res['error']}")
            self._refresh_results()
            self._refresh_home()
            return
        summary = format_summary(res["fetched"], res["new"], res["duplicate"])
        self.cfg.last_run_summary = summary
        save_config(self.cfg)
        self.log(summary)
        if res.get("copy_failures"):
            self.log(f"本轮有 {res['copy_failures']} 条复制出来是空的，已在结果页标红，请检查是否漏拷。")
        self._refresh_results()
        # 单轮 >50 条：警告并暂停自动发，等人工确认（无硬性上限）。
        if should_confirm_before_send(res["new"]):
            self._needs_confirm = True
            self.log(f"本轮新内容 {res['new']} 条，远超平时（平时每轮不到 10 条），"
                     "自动发送已暂停，请在结果页检查确认后手动发送。")
            self._refresh_results()
            self._refresh_home()
            return
        self._needs_confirm = False
        if res["new"] == 0:
            self.log("本次无新内容，未发送。")
            self._refresh_home()
            return
        if self.cfg.send_mode == "auto" and auto:
            if self.cfg.dry_run:
                self.log("自动模式开着，但勾了“只演练”，所以只打印命令，不真发。")
            rows = [r for r in read_jsonl(RESULTS_PATH)
                    if r.get("run_id") == res.get("run_id") and not r.get("sent")]
            self._send_items(rows, run_id=res.get("run_id") or new_run_id())
        else:
            self.log(f"取到 {res['new']} 条新内容，已停下来等你在“结果”页确认再发。")
            self._select_tab(3)
        self._refresh_home()

    # ---------- 发送 ----------
    def _build_extra_args(self) -> list[str] | None:
        if not self.cfg.dws_extra_args:
            return None
        joined = ",".join(self.cfg.at_user_ids or [])
        return [a.replace("{user_ids}", joined).replace(
            "{phones}", ",".join(self.cfg.at_phones)) for a in self.cfg.dws_extra_args]

    def _resolve_at_users(self, sender: DwsSender) -> None:
        """@ 接线：先把手机号解析成 userId，再按核实过的 @ 参数拼进去。
        未核实 @ 参数时明确警告：这次发送将不带 @，只发正文。"""
        if not self.cfg.at_phones:
            return
        user_ids = list(self.cfg.at_user_ids or [])
        if not self.cfg.dry_run:
            for phone in self.cfg.at_phones:
                try:
                    uid = sender.resolve_phone(phone)
                except (OSError, subprocess.TimeoutExpired) as e:
                    self.log(f"解析手机号失败 {phone}：{e}")
                    continue
                if uid and uid not in user_ids:
                    user_ids.append(uid)
            if user_ids and user_ids != list(self.cfg.at_user_ids or []):
                self.cfg.at_user_ids = user_ids
                save_config(self.cfg)
        if self.cfg.dws_extra_args:
            self.log(f"@ 参数已拼入：{self._build_extra_args()}（userIds={','.join(user_ids) or '未解析'}）")
        else:
            self.log("警告：填了 @ 手机号，但未在配置里填核实过的 @ 参数，"
                     "本次发送将不带 @。请先跑 dws chat +send-to-group --help 核实参数名。")
            messagebox.showwarning(
                "@ 未接通",
                "你填了 @ 手机号，但还没填核实过的 @ 参数（配置页“@ 参数”一栏）。\n"
                "这次发送将只发正文，不会真正 @ 到人。\n"
                "请先在命令行跑 dws chat +send-to-group --help 核实参数名，\n"
                "再填进配置页，例如：--at-users {user_ids}")

    def _send_items(self, items: list[dict], run_id: str,
                    retry_alert_id: str | None = None) -> dict:
        """逐条发到钉钉。失败跳过继续发下一条，失败条目记入告警页。
        返回统计 {"ok", "skipped", "failed"}。"""
        errs = validate(self.cfg)
        if errs:
            messagebox.showerror("配置还没填对", "\n".join(errs))
            return {"ok": 0, "skipped": 0, "failed": 0}
        if not items:
            messagebox.showwarning("无数据", "没有要发的消息，请先提取。")
            return {"ok": 0, "skipped": 0, "failed": 0}
        if any(r.get("source") == "practice" for r in items):
            if not messagebox.askyesno("这是练习数据",
                                       "选中的消息里有练习数据（标着“练习”两个字），\n"
                                       "发出去会真的出现在钉钉群里，确定要发吗？"):
                return {"ok": 0, "skipped": len(items), "failed": 0}
        sent_keys = {r["key"] for r in read_jsonl(RESULTS_PATH) if r.get("sent")}
        sender = DwsSender(dws_path=self.cfg.dws_path, dry_run=self.cfg.dry_run,
                           delay_min_ms=self.cfg.delay_min_ms,
                           delay_max_ms=self.cfg.delay_max_ms, on_log=self.log)
        total = len(items)
        self.send_progress.config(maximum=total, value=0)
        self.send_progress_label.config(text=f"正在发送：第 0 / {total} 条")
        try:
            self._resolve_at_users(sender)
            extra_args = self._build_extra_args()
            self.log(f"开始发送：共 {total} 条，已发跳过 {len(sent_keys)} 条，dry_run={self.cfg.dry_run}")
            stat = sender.send_batch(self.cfg.dingtalk_group, items,
                                     extra_args=extra_args, already_sent_keys=sent_keys,
                                     batch_size=self.cfg.batch_size)
        except (FileNotFoundError, OSError, subprocess.TimeoutExpired) as e:
            msg = (f"发送失败：dws 调用出错（{e}）。\n"
                   f"当前 dws 路径：{self.cfg.dws_path}\n"
                   f"请先在安装目录跑 dws auth login 登录，或检查“配置”页的 dws 路径是否正确。")
            self.log(msg)
            for r in items:
                if r.get("key") not in sent_keys:
                    self.alerts.add(r.get("key", ""), sender=r.get("sender", ""),
                                    sent_at=r.get("sent_at", ""), text=r.get("text", ""),
                                    reason=str(e), run_id=run_id)
            self.send_progress_label.config(text="发送失败：dws 调用出错，见告警页。")
            messagebox.showerror("发送失败", msg)
            self._refresh_alerts()
            self._refresh_home()
            return {"ok": 0, "skipped": 0, "failed": len(items)}
        # 逐条结果：成功写回 sent 标记；失败记入告警页（跳过继续发下一条）。
        failed_rows = []
        for entry in stat.get("results", []):
            result = entry.get("result", {})
            if not result.get("success") and not result.get("dry_run"):
                row = next((r for r in items if r.get("key") == entry.get("key")), None)
                if row is not None:
                    failed_rows.append((row, result.get("error", "发送失败")))
        if not self.cfg.dry_run:
            if stat["sent_keys"]:
                rows = read_jsonl(RESULTS_PATH)
                sent_map = {e["key"]: e["result"] for e in stat.get("results", [])
                            if e.get("result", {}).get("success")}
                for r in rows:
                    if r.get("key") in stat["sent_keys"]:
                        r["sent"] = True
                        r["status"] = "sent"
                        tid = sent_map.get(r["key"], {}).get("open_task_id", "")
                        if tid:
                            r["sent_open_task_id"] = tid
                with open(RESULTS_PATH, "w", encoding="utf-8") as fh:
                    for r in rows:
                        fh.write(json.dumps(r, ensure_ascii=False) + "\n")
                append_log(SENT_LOG_PATH, f"本次发送 ok={stat['ok']} failed={stat['failed']}")
            for row, reason in failed_rows:
                self.alerts.add(row.get("key", ""), sender=row.get("sender", ""),
                                sent_at=row.get("sent_at", ""), text=row.get("text", ""),
                                reason=reason, run_id=run_id)
                self.log(f"发送失败已记入告警页：{row.get('sender', '')} {row.get('sent_at', '')} "
                         f"“{(row.get('text') or '')[:20]}…”")
            if retry_alert_id:
                if stat["failed"] == 0:
                    self.alerts.mark_resent(retry_alert_id)
                else:
                    self.log("重发仍有失败，告警保持未处理。")
        self.send_progress.config(value=total)
        self.send_progress_label.config(
            text=f"发完了：成功 {stat['ok']} 条，失败 {stat['failed']} 条，跳过 {stat['skipped']} 条。"
                 + ("失败的条目在下面告警里。" if stat["failed"] else ""))
        self.log(f"发送统计：{stat['ok']} 成功 / {stat['skipped']} 跳过 / {stat['failed']} 失败")
        if stat["failed"]:
            self.log(f"有 {stat['failed']} 条失败，详情见“发送与告警”页。")
        self._refresh_results()
        self._refresh_alerts()
        self._refresh_home()
        return {"ok": stat["ok"], "skipped": stat["skipped"], "failed": stat["failed"]}


def smoke_test() -> int:
    """无界面冒烟测试：供 GitHub Actions Windows runner / 用户在命令行验证。

    只做：加载配置、加载录制步骤、构造 dws 发送命令（dry-run，不真发）、
    检查打包内是否带有 dws.exe。全部通过返回 0，不打开任何 GUI 窗口。
    注意：它不验证 IM1 客户端、钉钉登录、@ 参数——那些只能在真机上验证。
    """
    from dws_sender import build_send_group_command

    print("IM-Mover smoke test")
    cfg, cfg_err = load_config_safe()
    if cfg_err:
        print(f"config warning: {_ascii(cfg_err)}")
    # dws 路径启动时自动解析，解析到真实文件且和配置不同时写回配置。
    resolved_dws = resolve_dws_path()
    if resolved_dws != cfg.dws_path and os.path.exists(resolved_dws):
        cfg.dws_path = resolved_dws
        save_config(cfg)
    print(f"dws resolved: {resolved_dws}")
    print(f"config loaded: im1_group={_ascii(cfg.im1_group_name)!r} "
          f"dingtalk_group={_ascii(cfg.dingtalk_group)!r} dry_run={cfg.dry_run} "
          f"send_mode={cfg.send_mode} interval={cfg.schedule_interval_minutes}min")
    errs = validate(cfg)
    if errs:
        print(f"config validation warnings (expected before first setup): {len(errs)}")
        for e in errs:
            print(f"  - {_ascii(e)}")
    steps, rec_err = load_recording_safe(RECORDING_PATH)
    if rec_err:
        print(f"recording warning: {_ascii(rec_err)}")
    print(f"recording loaded: {len(steps)} step(s) from {RECORDING_PATH}")
    # v0.2 新增模块冒烟：历史库、告警库、定时器、练习步骤都能正常构造。
    hist = HistoryStore(HISTORY_PATH)
    print(f"history loaded: {len(hist)} fingerprint(s)")
    al = AlertsStore(ALERTS_PATH)
    print(f"alerts loaded: {al.unresolved_count()} unresolved")
    sch = Scheduler(interval_minutes=cfg.schedule_interval_minutes)
    print(f"scheduler next run: {sch.next_run()}")
    print(f"practice steps: {len(build_practice_steps())} step(s)")
    cmd = build_send_group_command("smoke-test-group", "smoke-test",
                                   dws_path=cfg.dws_path)
    print(f"dws command (dry-run, not executed): {' '.join(cmd)}")
    sender = DwsSender(dws_path=cfg.dws_path, dry_run=True,
                       delay_min_ms=0, delay_max_ms=0)
    res = sender.send_one("smoke-test-group", "smoke-test")
    assert res.get("dry_run") is True, "dry-run send_one should not execute dws"
    print("dws dry-run send: OK (no real send)")
    # 打包内是否带 dws.exe：直接用启动时的自动解析结果。
    found = resolved_dws if os.path.exists(resolved_dws) else None
    print(f"bundled dws.exe: {found if found else 'NOT FOUND (see vendor/README.txt)'}")
    print("SMOKE-TEST OK")
    return 0


def main(argv: list[str] | None = None):
    import argparse

    parser = argparse.ArgumentParser(prog="IM-Mover", description="IM mover v0.2 (no GUI in smoke test)")
    parser.add_argument("--smoke-test", action="store_true",
                        help="Headless smoke test: load config/recording, build dws command (dry-run), no GUI")
    parser.add_argument("--check-imports", action="store_true",
                        help="Check Windows-only imports (pynput, pyautogui, pyperclip), no GUI")
    args = parser.parse_args(argv)
    if args.smoke_test:
        raise SystemExit(smoke_test())
    if args.check_imports:
        raise SystemExit(check_imports())
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
