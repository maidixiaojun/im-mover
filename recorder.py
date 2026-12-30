"""录制：分步操作录制（step-based），不是视频转代码。

重要说明（必须让用户理解）：
  录制视频 ≠ 自动化。视频只是给人看的参考。
  真正能回放的，是下面这种“步骤清单”：
    click(x, y) / type("文字") / hotkey("ctrl","c") / wait(800) / scroll(-500) ...
  用户操作一次，录制器把每一步记下来；回放时按顺序重做一遍。
  IM1 界面一变，旧步骤的坐标/按钮可能失效，就要重新录制。

录制方式：
  1) 自动录制：Windows 上装了 pynput 才能用，监听鼠标点击和键盘。
     Linux 测试环境没有 pynput 也不装，import 失败时抛错并提示改用手动编辑。
  2) 手动编辑：在 GUI 的“录制”页逐条添加/修改步骤（推荐，稳定可控）。
步骤统一存 data/recording.json，格式见 STEP_TYPES。
"""
from __future__ import annotations

import json
import os
import time

STEP_TYPES = (
    "click",        # {"x": int, "y": int}
    "click_image",  # {"image": "data/templates/search_btn.png", "x": int, "y": int}
                    #   image 是模板图兜底；找不到图时用 x,y。Windows 上需装 pyautogui + opencv 才支持找图。
    "type",         # {"text": "..."}  经剪贴板粘贴中文，避免输入法问题
    "hotkey",       # {"keys": ["ctrl", "c"]}
    "wait",         # {"wait_ms": 800}
    "scroll",       # {"amount": -500}  负数向下滚
    "copy",         # 复制当前选中内容到剪贴板（等价 hotkey ctrl+c），回放后由 extractor 读剪贴板
    "paste",        # hotkey ctrl+v
)

REQUIRED_FIELDS = {
    "click": ("x", "y"),
    "click_image": ("image",),
    "type": ("text",),
    "hotkey": ("keys",),
    "wait": ("wait_ms",),
    "scroll": ("amount",),
    "copy": (),
    "paste": (),
}


STEP_SPECS = {
    # 每种类型一份：中文名、在 IM1 流程里干什么、精确 JSON 格式、例子、
    # 表单字段（字段名、中文标签、输入种类、填写提示）。
    # 添加步骤弹窗只显示当前选中类型的这一份，不显示其他类型的格式。
    "click": {
        "label": "点击",
        "purpose": "点一下屏幕上的某个位置，比如点置顶群、点第一条消息。",
        "format": '{"type": "click", "x": 整数, "y": 整数}',
        "example": {"type": "click", "x": 100, "y": 200},
        "fields": [("x", "横坐标 X", "int", "例如 320"),
                   ("y", "纵坐标 Y", "int", "例如 180")],
    },
    "click_image": {
        "label": "按图片找按钮",
        "purpose": "先在屏幕上找一张模板图，找到就点它；找不到时点备用坐标。不推荐常用，找图可能受缩放影响。",
        "format": '{"type": "click_image", "image": "模板图路径", "x": 整数, "y": 整数}',
        "example": {"type": "click_image", "image": "data/templates/search_btn.png", "x": 100, "y": 200},
        "fields": [("image", "模板图路径", "text", "例如 data/templates/search_btn.png"),
                   ("x", "备用横坐标 X", "int", "找不到图时点的 X，例如 320"),
                   ("y", "备用纵坐标 Y", "int", "找不到图时点的 Y，例如 180")],
    },
    "type": {
        "label": "输入文字",
        "purpose": "输入一段文字，比如在搜索框里输入指定人员的名字。中文走剪贴板粘贴，不怕输入法捣乱。",
        "format": '{"type": "type", "text": "要输入的文字"}',
        "example": {"type": "type", "text": "张三"},
        "fields": [("text", "要输入的文字", "text", "例如 张三")],
    },
    "hotkey": {
        "label": "快捷键",
        "purpose": "按一组快捷键，比如 Ctrl+C 复制当前选中的消息，Ctrl+V 粘贴。",
        "format": '{"type": "hotkey", "keys": ["按键1", "按键2"]}',
        "example": {"type": "hotkey", "keys": ["ctrl", "c"]},
        "fields": [("keys", "按键", "hotkey", "直接打字，多个键用 + 连起来，例如 ctrl+c")],
        "common": "常用：Ctrl+C 复制 · Ctrl+V 粘贴 · Ctrl+A 全选 · Alt+Tab 切换窗口",
    },
    "wait": {
        "label": "等待",
        "purpose": "停一会儿再做下一步，比如等 IM1 把搜索结果加载出来。",
        "format": '{"type": "wait", "wait_ms": 毫秒数}',
        "example": {"type": "wait", "wait_ms": 800},
        "fields": [("wait_ms", "等多少毫秒", "int", "例如 800（不到 1 秒）")],
    },
    "scroll": {
        "label": "滚动",
        "purpose": "在列表里向下或向上滚，翻到更多消息。负数是向下滚。",
        "format": '{"type": "scroll", "amount": 整数}',
        "example": {"type": "scroll", "amount": -500},
        "fields": [("amount", "滚动量", "int", "负数向下滚，例如 -500")],
    },
    "copy": {
        "label": "复制",
        "purpose": "复制当前选中的内容（就是按 Ctrl+C），复制完程序会把内容记下来。",
        "format": '{"type": "copy"}',
        "example": {"type": "copy"},
        "fields": [],
    },
    "paste": {
        "label": "粘贴",
        "purpose": "粘贴剪贴板里的内容（就是按 Ctrl+V）。",
        "format": '{"type": "paste"}',
        "example": {"type": "paste"},
        "fields": [],
    },
}

# 步骤清单里每一步显示成的大白话（不显示原始字典）。
STEP_DESCRIBE = {
    "click": lambda s: f"点击了 ({s.get('x')}, {s.get('y')})",
    "click_image": lambda s: f"按图片找按钮点了（找不到时点 ({s.get('x')}, {s.get('y')})）",
    "type": lambda s: f"输入了“{s.get('text', '')}”",
    "hotkey": lambda s: "按了 " + "+".join(k.capitalize() for k in s.get("keys", [])),
    "wait": lambda s: f"等了 {s.get('wait_ms')} 毫秒",
    "scroll": lambda s: f"向下滚了 {abs(s.get('amount', 0))}" if (s.get("amount") or 0) < 0 else f"向上滚了 {s.get('amount')}",
    "copy": lambda s: "复制（Ctrl+C）",
    "paste": lambda s: "粘贴（Ctrl+V）",
}


def describe_step(step: dict) -> str:
    """把一步显示成一句话，如“点击了 (320, 180)”“按了 Ctrl+C”。"""
    fn = STEP_DESCRIBE.get(step.get("type"))
    if fn is None:
        return str(step)
    try:
        return fn(step)
    except Exception:
        return str(step)


def parse_hotkey_text(text: str) -> list[str]:
    """把用户填的 "ctrl+c" 转成 ["ctrl", "c"]。
    大小写不敏感；control 当 ctrl；空的、只有加号的都算错。"""
    parts = [p.strip().lower() for p in (text or "").split("+")]
    parts = [p for p in parts if p]
    if not parts:
        raise ValueError("快捷键没填：请填像 ctrl+c 这样的按键")
    norm = {"control": "ctrl", "ctrl": "ctrl", "alt": "alt", "shift": "shift",
            "win": "win", "enter": "enter", "tab": "tab", "esc": "esc",
            "space": "space", "backspace": "backspace", "delete": "delete"}
    return [norm.get(p, p) for p in parts]


def build_step_from_form(step_type: str, values: dict) -> dict:
    """按类型表单填的值生成一步。填错时抛 ValueError，大白话说明缺了什么。"""
    spec = STEP_SPECS.get(step_type)
    if spec is None:
        raise ValueError(f"未知的步骤类型：{step_type}")
    kwargs: dict = {}
    for name, label, kind, _hint in spec["fields"]:
        raw = values.get(name, "")
        raw = raw.strip() if isinstance(raw, str) else raw
        if kind == "int":
            try:
                kwargs[name] = int(raw)
            except (TypeError, ValueError):
                raise ValueError(f"这一步没填全：“{label}”应填一个整数，你填的是“{raw}”") from None
        elif kind == "hotkey":
            kwargs[name] = parse_hotkey_text(raw if isinstance(raw, str) else "")
        else:
            if raw in ("", None):
                raise ValueError(f"这一步没填全：“{label}”还没填")
            kwargs[name] = raw
    return new_step(step_type, **kwargs)


def new_step(step_type: str, **kwargs) -> dict:
    if step_type not in STEP_TYPES:
        raise ValueError(f"未知步骤类型：{step_type}，可选 {STEP_TYPES}")
    step = {"type": step_type}
    step.update(kwargs)
    validate_step(step)
    return step


def validate_step(step: dict) -> list[str]:
    errors: list[str] = []
    t = step.get("type")
    if t not in STEP_TYPES:
        return [f"未知步骤类型：{t}"]
    for f in REQUIRED_FIELDS[t]:
        if f not in step or step[f] in ("", None):
            errors.append(f"步骤 {t} 缺少字段 {f}")
    if t == "click" and not (isinstance(step.get("x"), int) and isinstance(step.get("y"), int)):
        errors.append("click 的 x/y 应为整数")
    return errors


def parse_steps(raw: list) -> list[dict]:
    """校验一个步骤列表；有错就抛 ValueError，带上是第几步。"""
    steps: list[dict] = []
    for i, s in enumerate(raw or []):
        errs = validate_step(s)
        if errs:
            raise ValueError(f"第 {i + 1} 步无效：{'; '.join(errs)}")
        steps.append(dict(s))
    return steps


def load_recording_doc(path: str) -> dict:
    """读整个录制文件：{"version": 2, "screen": {...}, "steps": [...]}。
    v1 旧文件没有 screen 字段时，screen 返回 {}（视为未记录屏幕信息）。"""
    if not os.path.exists(path):
        return {"version": 2, "screen": {}, "steps": []}
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return {
        "version": data.get("version", 1),
        "screen": data.get("screen") or {},
        "steps": parse_steps(data.get("steps", [])),
    }


def save_recording_doc(steps: list[dict], path: str, screen: dict | None = None) -> str:
    """写整个录制文件。screen 为 None 时沿用文件里已有的屏幕信息。"""
    steps = parse_steps(steps)
    if screen is None and os.path.exists(path):
        try:
            screen = load_recording_doc(path).get("screen") or {}
        except Exception:
            screen = {}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"version": 2, "screen": screen or {},
                   "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                   "steps": steps}, f, ensure_ascii=False, indent=2)
    return path


def save_recording(steps: list[dict], path: str) -> str:
    return save_recording_doc(steps, path)


def load_recording(path: str) -> list[dict]:
    return load_recording_doc(path)["steps"]


def clear_steps() -> list:
    """清空全部步骤：返回空列表。只影响步骤清单，不影响配置/结果/历史。
    GUI 侧清空前必须先弹确认框，写明步数与“不可恢复”。"""
    return []


def capture_screen_info() -> dict:
    """录制时记下屏幕信息：分辨率与系统缩放（能取到的才记，取不到返回 {}）。
    Windows 上用 ctypes 读系统指标；其他系统尽量用 tkinter，失败也不阻塞。"""
    info: dict = {}
    try:
        if os.name == "nt":
            import ctypes
            user32 = ctypes.windll.user32
            info["width"] = user32.GetSystemMetrics(0)
            info["height"] = user32.GetSystemMetrics(1)
            try:
                # 系统缩放：96 DPI = 100%
                dc = user32.GetDC(0)
                dpi = ctypes.windll.gdi32.GetDeviceCaps(dc, 88)  # LOGPIXELSX
                user32.ReleaseDC(0, dc)
                info["scale"] = round(dpi / 96.0, 2) if dpi else 1.0
            except Exception:
                info["scale"] = 1.0
            return info
    except Exception:
        pass
    try:
        import tkinter as tk
        root = tk.Tk()
        root.withdraw()
        info["width"] = root.winfo_screenwidth()
        info["height"] = root.winfo_screenheight()
        info["scale"] = 1.0
        root.destroy()
    except Exception:
        return {}
    return info


def scale_steps(steps: list[dict], from_screen: dict, to_screen: dict) -> list[dict]:
    """回放时按比例换算坐标：回放坐标 = 录制坐标 ×（当前缩放 / 录制缩放），
    再按分辨率比例换算。任一屏幕信息缺失时原样返回，不换算、不报错。"""
    if not from_screen or not to_screen:
        return [dict(s) for s in steps]
    try:
        fx = (to_screen["width"] / from_screen["width"]) * (
            to_screen.get("scale", 1.0) / from_screen.get("scale", 1.0))
        fy = (to_screen["height"] / from_screen["height"]) * (
            to_screen.get("scale", 1.0) / from_screen.get("scale", 1.0))
    except Exception:
        return [dict(s) for s in steps]
    out: list[dict] = []
    for s in steps:
        s2 = dict(s)
        if s2.get("type") in ("click", "click_image"):
            if isinstance(s2.get("x"), int):
                s2["x"] = int(round(s2["x"] * fx))
            if isinstance(s2.get("y"), int):
                s2["y"] = int(round(s2["y"] * fy))
        out.append(s2)
    return out


def screen_mismatch_note(from_screen: dict, to_screen: dict) -> str:
    """校准检查：录制时与现在的屏幕信息不一致时，返回一句大白话提示；
    一致或信息缺失时返回 ''。"""
    if not from_screen or not to_screen:
        return ""
    bits = []
    if from_screen.get("width") != to_screen.get("width") or \
            from_screen.get("height") != to_screen.get("height"):
        bits.append(f"分辨率从 {from_screen.get('width')}×{from_screen.get('height')} "
                    f"变成 {to_screen.get('width')}×{to_screen.get('height')}")
    if from_screen.get("scale") != to_screen.get("scale"):
        bits.append(f"缩放从 {int((from_screen.get('scale') or 1.0) * 100)}% "
                    f"变成 {int((to_screen.get('scale') or 1.0) * 100)}%")
    if not bits:
        return ""
    return "屏幕变了（" + "，".join(bits) + "），坐标已按比例换算；建议先跑一次练习模式验证。"


class StepRecorder:
    """用 pynput 监听鼠标/键盘并生成步骤。仅 Windows 上使用。

    Linux 上 pynput 未安装时，start() 会抛 RuntimeError，
    GUI 应捕获并提示用户改用手动添加步骤。
    """

    def __init__(self) -> None:
        self.steps: list[dict] = []
        self._running = False
        self._listeners = []
        self.screen: dict = {}

    def start(self) -> None:
        try:
            from pynput import keyboard, mouse  # type: ignore
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(
                "未安装 pynput，无法自动录制。请先 pip install pynput，"
                "或在 GUI 里手动添加步骤。"
            ) from exc
        self.steps = []
        self._running = True
        # 录制开始时记下屏幕信息，供回放校准用。
        self.screen = capture_screen_info()

        def on_click(x, y, button, pressed):
            if pressed and self._running:
                self.steps.append(new_step("click", x=int(x), y=int(y)))

        def on_press(key):
            # 记录 Ctrl/Alt 组合键（如 Ctrl+C 复制、Ctrl+V 粘贴）为 hotkey 步骤。
            # 普通打字不录（键盘监听拿到的是单个按键，拼不出完整文本），
            # 打字请在 GUI 里手动添加 type 步骤。
            try:
                from pynput.keyboard import Key
            except Exception:
                return None
            name = getattr(key, "char", None) or str(key).replace("Key.", "")
            mods = []
            if self._ctrl:
                mods.append("ctrl")
            if self._alt:
                mods.append("alt")
            if name in ("ctrl_l", "ctrl_r", "alt_l", "alt_r", "shift"):
                if "ctrl" in name:
                    self._ctrl = True
                if "alt" in name:
                    self._alt = True
                return None
            if mods and self._running:
                self.steps.append(new_step("hotkey", keys=mods + [name.lower()]))
            return None

        def on_release(key):
            try:
                from pynput.keyboard import Key  # noqa: F401
            except Exception:
                return None
            name = str(key).replace("Key.", "")
            if "ctrl" in name:
                self._ctrl = False
            if "alt" in name:
                self._alt = False
            return None

        self._ctrl = False
        self._alt = False
        ml = mouse.Listener(on_click=on_click)
        kl = keyboard.Listener(on_press=on_press, on_release=on_release)
        ml.start()
        kl.start()
        self._listeners = [ml, kl]

    def stop(self) -> list[dict]:
        self._running = False
        for li in self._listeners:
            try:
                li.stop()
            except Exception:
                pass
        self._listeners = []
        # 点击之间自动补一个 500ms 等待，避免回放太快点不上
        out: list[dict] = []
        for s in self.steps:
            out.append(s)
            out.append(new_step("wait", wait_ms=500))
        self.steps = out
        return list(out)


def record_for_seconds(seconds: float = 5.0) -> list[dict]:
    """测试/演示用：尝试录制若干秒（无 pynput 时直接抛错）。"""
    rec = StepRecorder()
    rec.start()
    time.sleep(seconds)
    return rec.stop()
