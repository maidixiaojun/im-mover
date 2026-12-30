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


def save_recording(steps: list[dict], path: str) -> str:
    steps = parse_steps(steps)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "steps": steps}, f, ensure_ascii=False, indent=2)
    return path


def load_recording(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return parse_steps(data.get("steps", []))


class StepRecorder:
    """用 pynput 监听鼠标/键盘并生成步骤。仅 Windows 上使用。

    Linux 上 pynput 未安装时，start() 会抛 RuntimeError，
    GUI 应捕获并提示用户改用手动添加步骤。
    """

    def __init__(self) -> None:
        self.steps: list[dict] = []
        self._running = False
        self._listeners = []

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
