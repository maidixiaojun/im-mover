"""GUI：tkinter（只用标准库），Windows 上运行。

启动流程（按用户要求）：
  1. 启动先弹确认框：使用当前录制 / 重新录制 / 上传参考视频
  2. 主界面四个页签：录制 / 配置 / 运行 / 日志
     配置页可改 IM1/钉钉群、筛选条件、@ 手机号、延迟、批量；
     录制页可上传参考视频（仅作人工参考，不转自动化）、手动增删步骤、
     开始/停止自动录制（需 pynput）、保存录制；
     运行页分两步：先提取（IM1 GUI 回放+复制）再发送（dws-cli），
     中间停下来等用户检查 results.jsonl 再发。

Windows 专属操作（回放/真实录制）只在用户点“运行/录制”时才触发，
Linux 上点这些按钮会弹明确报错，不会静默失败。
"""
from __future__ import annotations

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

from config import Config, default_config_path, load_config, save_config, validate  # noqa: E402
from dws_sender import DwsSender, at_fallback_note  # noqa: E402
from extractor import Extractor  # noqa: E402
from recorder import StepRecorder, load_recording, new_step, save_recording, validate_step  # noqa: E402
from replay import MockDriver, ReplayEngine  # noqa: E402
from storage import (APP_LOG_PATH, RECORDING_PATH, RESULTS_PATH, SENT_LOG_PATH,  # noqa: E402
                     append_log, bundled_path, ensure_dirs, read_jsonl, store_reference_video)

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
    """启动确认：使用当前录制 / 重新录制 / 上传参考视频。返回选择。"""
    win = tk.Toplevel(root)
    win.title("启动确认")
    win.geometry("420x220")
    win.grab_set()
    choice = {"value": "使用当前录制"}
    tk.Label(win, text="IM 搬运工具 v0.1\n请选择本次使用的录制：", justify="left").pack(pady=12)
    for label in ("使用当前录制", "重新录制", "上传参考视频"):
        tk.Button(win, text=label, width=22,
                  command=lambda v=label: (choice.update(value=v), win.destroy())
                  ).pack(pady=4)
    root.wait_window(win)
    return choice["value"]


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("IM 搬运工具 v0.1")
        self.geometry("860x620")
        self.cfg, cfg_err = load_config_safe()
        self.steps, rec_err = load_recording_safe(RECORDING_PATH)
        # dws 路径启动时自动解析：打包内自带 > 安装目录 > PATH。
        # 解析到真实文件且和配置里不同时，写回配置并保存（不要写死路径）。
        resolved_dws = resolve_dws_path()
        if resolved_dws != self.cfg.dws_path and os.path.exists(resolved_dws):
            self.cfg.dws_path = resolved_dws
            save_config(self.cfg)
        self._startup_warnings = [m for m in (cfg_err, rec_err) if m]
        self._resolved_dws = resolved_dws
        self.recorder: StepRecorder | None = None
        self._build_ui()
        self._refresh_steps()
        self._refresh_log()
        self.log(f"dws 路径：{resolved_dws}")
        if self._startup_warnings:
            for w in self._startup_warnings:
                self.log(f"启动警告：{w}")
            messagebox.showwarning("启动警告", "\n".join(self._startup_warnings))
        choice = ask_startup_choice(self)
        self.log(f"启动选择：{choice}")
        if choice == "上传参考视频":
            self.after(100, self.upload_video)
        elif choice == "重新录制":
            self.after(100, lambda: messagebox.showinfo(
                "重新录制", "请到“录制”页：点“开始自动录制”，操作一遍 IM1，\n"
                "再点“停止并保存”。没有 pynput 时请手动添加步骤。"))

    # ---------- 通用 ----------
    def log(self, msg: str) -> None:
        append_log(APP_LOG_PATH, msg)
        if hasattr(self, "log_text"):
            self.log_text.insert(tk.END, msg + "\n")
            self.log_text.see(tk.END)

    # ---------- 界面 ----------
    def _build_ui(self):
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True)
        self.tab_record = ttk.Frame(nb)
        self.tab_config = ttk.Frame(nb)
        self.tab_run = ttk.Frame(nb)
        self.tab_log = ttk.Frame(nb)
        nb.add(self.tab_record, text="录制")
        nb.add(self.tab_config, text="配置")
        nb.add(self.tab_run, text="运行")
        nb.add(self.tab_log, text="日志")
        self._build_record_tab()
        self._build_config_tab()
        self._build_run_tab()
        self._build_log_tab()

    # ---------- 录制页 ----------
    def _build_record_tab(self):
        f = self.tab_record
        tk.Label(f, text="步骤清单（分步录制，不是视频转代码）。视频只作人工参考。",
                 fg="gray").pack(anchor="w", padx=8, pady=6)
        self.steps_list = tk.Listbox(f, height=18)
        self.steps_list.pack(fill="both", expand=True, padx=8)
        row = tk.Frame(f)
        row.pack(fill="x", padx=8, pady=6)
        tk.Button(row, text="开始自动录制", command=self.start_record).pack(side="left", padx=2)
        tk.Button(row, text="停止并保存", command=self.stop_record).pack(side="left", padx=2)
        tk.Button(row, text="上传参考视频", command=self.upload_video).pack(side="left", padx=2)
        tk.Button(row, text="打开参考视频", command=self.open_video).pack(side="left", padx=2)
        tk.Button(row, text="添加步骤", command=self.add_step_dialog).pack(side="left", padx=2)
        tk.Button(row, text="删除选中步骤", command=self.delete_step).pack(side="left", padx=2)
        tk.Button(row, text="保存录制", command=self.save_steps).pack(side="left", padx=2)
        self.video_label = tk.Label(f, text=f"参考视频：{self.cfg.reference_video_path or '未上传'}",
                                    fg="gray", wraplength=800, justify="left")
        self.video_label.pack(anchor="w", padx=8)

    def _refresh_steps(self):
        self.steps_list.delete(0, tk.END)
        for i, s in enumerate(self.steps):
            self.steps_list.insert(tk.END, f"{i + 1}. {s}")

    def start_record(self):
        try:
            self.recorder = StepRecorder()
            self.recorder.start()
            self.log("开始自动录制：请去操作 IM1（点群、点搜索、输条件、复制）…")
            messagebox.showinfo("录制中", "已开始录制。操作完成后回这里点“停止并保存”。")
        except RuntimeError as e:
            messagebox.showwarning("无法自动录制", str(e))

    def stop_record(self):
        if not self.recorder:
            messagebox.showwarning("提示", "没有正在进行的录制。")
            return
        self.steps = self.recorder.stop()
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
        tk.Label(win, text="类型：").grid(row=0, column=0, sticky="e")
        typ = ttk.Combobox(win, values=["click", "type", "hotkey", "wait", "scroll", "copy", "paste"])
        typ.set("click")
        typ.grid(row=0, column=1)
        tk.Label(win, text="参数（JSON，如 {\"x\": 100, \"y\": 200}）：").grid(row=1, column=0, sticky="e")
        ent = tk.Entry(win, width=40)
        ent.grid(row=1, column=1)
        ent.insert(0, '{"x": 100, "y": 200}')

        def ok():
            import json
            try:
                params = json.loads(ent.get() or "{}")
                step = new_step(typ.get(), **params)
            except Exception as e:  # noqa: BLE001
                messagebox.showerror("步骤无效", str(e))
                return
            self.steps.append(step)
            self._refresh_steps()
            win.destroy()

        tk.Button(win, text="添加", command=ok).grid(row=2, column=1, pady=8)

    def delete_step(self):
        sel = self.steps_list.curselection()
        if not sel:
            return
        del self.steps[sel[0]]
        self._refresh_steps()

    def save_steps(self):
        try:
            save_recording(self.steps, RECORDING_PATH)
            self.log(f"录制已保存：{RECORDING_PATH}，共 {len(self.steps)} 步")
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("保存失败", str(e))

    # ---------- 配置页 ----------
    def _build_config_tab(self):
        f = self.tab_config
        self.entries: dict[str, tk.Entry] = {}
        fields = [
            ("im1_app_path", "IM1 程序路径："),
            ("im1_group_name", "IM1 置顶群名："),
            ("search_type", "搜索筛选-类型："),
            ("search_date_from", "搜索筛选-开始日期："),
            ("search_date_to", "搜索筛选-结束日期："),
            ("search_person", "搜索指定人员："),
            ("dingtalk_group", "钉钉群名："),
            ("at_phones", "@ 手机号（逗号分隔）："),
            ("dws_extra_args", "@ 参数（核实后填，如 --at-users {user_ids}）："),
            ("delay_min_ms", "发送间隔下限 ms："),
            ("delay_max_ms", "发送间隔上限 ms："),
            ("batch_size", "每批条数："),
            ("dws_path", "dws 路径（默认 dws，打包后为 dws.exe）："),
        ]
        for i, (key, label) in enumerate(fields):
            tk.Label(f, text=label).grid(row=i, column=0, sticky="e", padx=6, pady=3)
            ent = tk.Entry(f, width=60)
            ent.grid(row=i, column=1, sticky="w", padx=6, pady=3)
            val = getattr(self.cfg, key)
            if isinstance(val, list):
                val = " ".join(val) if key == "dws_extra_args" else ",".join(val)
            ent.insert(0, str(val))
            self.entries[key] = ent
        self.dry_var = tk.BooleanVar(value=self.cfg.dry_run)
        tk.Checkbutton(f, text="dry-run（只打印命令，不真发钉钉）",
                       variable=self.dry_var).grid(row=len(fields), column=1, sticky="w")
        tk.Button(f, text="保存配置", command=self.save_config_ui).grid(
            row=len(fields) + 1, column=1, sticky="w", pady=8)
        tk.Label(f, text="改完配置请重启程序生效；钉钉群/@ 人变了随时在这里改，不用重录。",
                 fg="gray").grid(row=len(fields) + 2, column=1, sticky="w")
        tk.Label(f, text="@ 提示：" + at_fallback_note(), fg="gray", wraplength=700,
                 justify="left").grid(row=len(fields) + 3, column=0, columnspan=2,
                                      sticky="w", padx=6, pady=6)

    def save_config_ui(self):
        for key, ent in self.entries.items():
            v = ent.get().strip()
            if key == "at_phones":
                setattr(self.cfg, key, [p.strip() for p in v.split(",") if p.strip()])
            elif key == "dws_extra_args":
                setattr(self.cfg, key, v.split() if v else [])
            elif key in ("delay_min_ms", "delay_max_ms", "batch_size"):
                try:
                    setattr(self.cfg, key, int(v))
                except ValueError:
                    messagebox.showerror("配置错误", f"{key} 应为整数")
                    return
            else:
                setattr(self.cfg, key, v)
        self.cfg.dry_run = self.dry_var.get()
        errs = validate(self.cfg)
        if errs:
            messagebox.showerror("配置校验失败", "\n".join(errs))
            return
        save_config(self.cfg)
        self.log("配置已保存到 data/config.json")
        messagebox.showinfo("已保存", "配置已保存。")

    # ---------- 运行页 ----------
    def _build_run_tab(self):
        f = self.tab_run
        tk.Label(f, text="两步走，中间人工检查 results.jsonl 再发：\n"
                         "1) 提取：回放录制步骤，在 IM1 里复制搜索结果 → data/results.jsonl\n"
                         "2) 发送：dws-cli 逐条发到钉钉群（可 dry-run）",
                 justify="left").pack(anchor="w", padx=8, pady=8)
        row = tk.Frame(f)
        row.pack(anchor="w", padx=8)
        tk.Button(row, text="1. 回放录制并提取", command=self.run_extract).pack(side="left", padx=4)
        tk.Button(row, text="2. 发送到钉钉（按配置）", command=self.run_send).pack(side="left", padx=4)
        tk.Button(row, text="打开 results.jsonl", command=self.open_results).pack(side="left", padx=4)
        self.run_status = tk.Label(f, text="未运行", fg="gray")
        self.run_status.pack(anchor="w", padx=8, pady=8)

    def run_extract(self):
        if sys.platform != "win32":
            messagebox.showwarning("仅 Windows", "IM1 GUI 回放只能在 Windows 上运行，当前是 Linux 测试环境。")
            return
        try:
            from replay import RealDriver
            driver = RealDriver()
        except RuntimeError as e:
            messagebox.showerror("驱动不可用", str(e))
            return
        self.log("开始回放录制并提取…（Windows 真机）")
        ext = Extractor(RESULTS_PATH)
        # 逐条执行录制步骤；每执行到 copy 步骤，立即读剪贴板并入库去重。
        # 录制里应包含“翻页/滚动”步骤；连续 2 页无新条目时提前停。
        try:
            from replay import ReplayEngine as _RE  # noqa: F401  (保留：回放引擎在测试/他处使用)
            driver_wait = 0
            for i, step in enumerate(self.steps):
                t = step["type"]
                self.log(f"步骤 {i + 1}/{len(self.steps)}: {t} {step}")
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
                    self.log(f"  翻页：自上次翻页新增 {new_in_page} 条")
                    if ext.is_finished():
                        self.log("连续 2 页无新条目，判定已到底，提前停止。")
                        break
                elif t == "copy":
                    driver.copy()
                    raw = driver.get_clipboard()
                    is_new = ext.add_raw(raw)
                    self.log(f"  复制入库：{'新条目' if is_new else '重复/空白，已跳过'}")
                elif t == "paste":
                    driver.paste()
                else:
                    raise ValueError(f"未知步骤类型：{t}")
            self.run_status.config(text=f"提取完成：库内共 {len(ext.seen)} 条。请检查 results.jsonl 再点发送。")
            self.log(f"提取完成，库内共 {len(ext.seen)} 条。")
        except Exception as e:  # noqa: BLE001
            self.log(f"回放失败：{e}")
            messagebox.showerror("回放失败", str(e))

    def run_send(self):
        errs = validate(self.cfg)
        if errs:
            messagebox.showerror("配置校验失败", "\n".join(errs))
            return
        items = read_jsonl(RESULTS_PATH)
        if not items:
            messagebox.showwarning("无数据", "data/results.jsonl 为空，请先提取。")
            return
        sent_keys = {r["key"] for r in items if r.get("sent")}
        sender = DwsSender(dws_path=self.cfg.dws_path, dry_run=self.cfg.dry_run,
                           delay_min_ms=self.cfg.delay_min_ms,
                           delay_max_ms=self.cfg.delay_max_ms, on_log=self.log)
        # @ 接线：先把手机号解析成 userId，再按配置里核实过的 @ 参数拼进去。
        # 未核实 @ 参数时明确警告：这次发送将不带 @，只发正文。
        # dws 找不到 / 超时 / 登录失败时不要让异常在 tkinter 回调里静默崩掉，
        # 要把实际用的 dws 路径告诉用户。
        extra_args = None
        try:
            if self.cfg.at_phones:
                user_ids = list(self.cfg.at_user_ids or [])
                if not self.cfg.dry_run:
                    for phone in self.cfg.at_phones:
                        uid = sender.resolve_phone(phone)
                        if uid and uid not in user_ids:
                            user_ids.append(uid)
                    if user_ids and user_ids != list(self.cfg.at_user_ids or []):
                        self.cfg.at_user_ids = user_ids
                        save_config(self.cfg)
                if self.cfg.dws_extra_args:
                    joined = ",".join(user_ids)
                    extra_args = [a.replace("{user_ids}", joined).replace(
                        "{phones}", ",".join(self.cfg.at_phones)) for a in self.cfg.dws_extra_args]
                    self.log(f"@ 参数已拼入：{extra_args}（userIds={joined or '未解析'}）")
                else:
                    self.log("警告：填了 @ 手机号，但未在配置里填核实过的 @ 参数，"
                             "本次发送将不带 @。请先跑 dws chat +send-to-group --help 核实参数名。")
                    messagebox.showwarning(
                        "@ 未接通",
                        "你填了 @ 手机号，但还没填核实过的 @ 参数（配置页“@ 参数”一栏）。\n"
                        "这次发送将只发正文，不会真正 @ 到人。\n"
                        "请先在命令行跑 dws chat +send-to-group --help 核实参数名，\n"
                        "再填进配置页，例如：--at-users {user_ids}")
            self.log(f"开始发送：共 {len(items)} 条，已发跳过 {len(sent_keys)} 条，dry_run={self.cfg.dry_run}")
            stat = sender.send_batch(self.cfg.dingtalk_group, items,
                                     extra_args=extra_args, already_sent_keys=sent_keys,
                                     batch_size=self.cfg.batch_size)
        except (FileNotFoundError, OSError, subprocess.TimeoutExpired) as e:
            msg = (f"发送失败：dws 调用出错（{e}）。\n"
                   f"当前 dws 路径：{self.cfg.dws_path}\n"
                   f"请先在安装目录跑 dws auth login 登录，或检查“配置”页的 dws 路径是否正确。")
            self.log(msg)
            self.run_status.config(text="发送失败：dws 调用出错，见日志。")
            messagebox.showerror("发送失败", msg)
            return
        # 把本次成功的结果写回 results.jsonl 的 sent 标记（仅非 dry-run）
        if not self.cfg.dry_run and stat["sent_keys"]:
            import json as _json
            rows = read_jsonl(RESULTS_PATH)
            for r in rows:
                if r.get("key") in stat["sent_keys"]:
                    r["sent"] = True
            with open(RESULTS_PATH, "w", encoding="utf-8") as fh:
                for r in rows:
                    fh.write(_json.dumps(r, ensure_ascii=False) + "\n")
            append_log(SENT_LOG_PATH, f"本次发送 ok={stat['ok']} failed={stat['failed']}")
        self.run_status.config(
            text=f"发送完成：成功 {stat['ok']}，跳过 {stat['skipped']}，失败 {stat['failed']}")
        self.log(f"发送统计：{stat['ok']} 成功 / {stat['skipped']} 跳过 / {stat['failed']} 失败")

    def open_results(self):
        if not os.path.exists(RESULTS_PATH):
            messagebox.showwarning("提示", "还没有 results.jsonl，请先提取。")
            return
        if sys.platform.startswith("win"):
            os.startfile(RESULTS_PATH)  # noqa: S606
        else:
            subprocess.run(["xdg-open", RESULTS_PATH], check=False)

    # ---------- 日志页 ----------
    def _build_log_tab(self):
        self.log_text = tk.Text(self.tab_log, height=30)
        self.log_text.pack(fill="both", expand=True, padx=8, pady=8)

    def _refresh_log(self):
        if os.path.exists(APP_LOG_PATH):
            with open(APP_LOG_PATH, "r", encoding="utf-8") as f:
                self.log_text.insert(tk.END, f.read())
                self.log_text.see(tk.END)


def smoke_test() -> int:
    """无界面冒烟测试：供 GitHub Actions Windows runner / 用户在命令行验证。

    只做：加载配置、加载录制步骤、构造 dws 发送命令（dry-run，不真发）、
    检查打包内是否带有 dws.exe。全部通过返回 0，不打开任何 GUI 窗口。
    注意：它不验证 IM1 客户端、钉钉登录、@ 参数——那些只能在真机上验证。
    """
    import argparse  # noqa: F401  (保留：命令行入口用 argparse 解析 --smoke-test)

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
          f"dingtalk_group={_ascii(cfg.dingtalk_group)!r} dry_run={cfg.dry_run}")
    errs = validate(cfg)
    if errs:
        print(f"config validation warnings (expected before first setup): {len(errs)}")
        for e in errs:
            print(f"  - {_ascii(e)}")
    steps, rec_err = load_recording_safe(RECORDING_PATH)
    if rec_err:
        print(f"recording warning: {_ascii(rec_err)}")
    print(f"recording loaded: {len(steps)} step(s) from {RECORDING_PATH}")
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

    parser = argparse.ArgumentParser(prog="IM-Mover", description="IM mover v0.1 (no GUI in smoke test)")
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
