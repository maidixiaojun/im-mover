"""回放：按步骤清单执行操作。

Windows 专属依赖（pyautogui / pyperclip / uiautomation）全部放在
RealDriver 内部 try/except 导入，Linux 上 import 本模块不会崩，
测试用 MockDriver。
"""
from __future__ import annotations

import time


class MockDriver:
    """测试用驱动：只记录动作，不碰真实鼠标键盘。"""

    def __init__(self) -> None:
        self.actions: list[tuple] = []
        self.clipboard = ""
        # 测试用锚点位置：{模板图路径: (x, y)}；缺省表示锚点找不到。
        self.anchor_pos: dict = {}
        # 测试用剪贴板队列：copy() 时按顺序弹出，供逐条复制测试用。
        self.clipboard_queue: list[str] = []

    def click(self, x, y):
        self.actions.append(("click", x, y))

    def click_image(self, image, x=None, y=None):
        self.actions.append(("click_image", image, x, y))

    def locate_image(self, image):
        """只找图不点：找到返回 (x, y)，找不到返回 None。
        锚点定位失败时调用方必须停下并提示重录锚点，绝不能按旧坐标盲点。"""
        pos = self.anchor_pos.get(image) if hasattr(self, "anchor_pos") else None
        self.actions.append(("locate_image", image, pos))
        return pos

    def type_text(self, text):
        self.actions.append(("type", text))
        self.clipboard = text

    def hotkey(self, *keys):
        self.actions.append(("hotkey", keys))

    def wait(self, ms):
        self.actions.append(("wait", ms))

    def scroll(self, amount):
        self.actions.append(("scroll", amount))

    def copy(self):
        self.actions.append(("copy",))
        if self.clipboard_queue:
            self.clipboard = self.clipboard_queue.pop(0)
        return self.clipboard

    def paste(self):
        self.actions.append(("paste",))

    def get_clipboard(self):
        return self.clipboard


class RealDriver:
    """Windows 真实驱动。Linux 上实例化/调用时会明确报错。"""

    def __init__(self, copy_wait_ms: int = 500) -> None:
        try:
            import pyautogui  # type: ignore
            import pyperclip  # type: ignore
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(
                "RealDriver 只能在 Windows 上用，且需 pip install pyautogui pyperclip。"
                f"原始错误：{exc}"
            ) from exc
        self._gui = pyautogui
        self._clip = pyperclip
        self._gui.FAILSAFE = True  # 鼠标甩到左上角可紧急停止
        self.copy_wait_ms = copy_wait_ms

    def click(self, x, y):
        self._gui.click(x, y)

    def click_image(self, image, x=None, y=None):
        pos = self.locate_image(image)
        if pos is not None:
            self._gui.click(pos)
        elif x is not None and y is not None:
            self._gui.click(x, y)
        else:
            raise RuntimeError(f"找不到模板图且无备用坐标：{image}")

    def locate_image(self, image):
        """只找图不点：找到返回 (x, y)，找不到返回 None。
        锚点定位失败时调用方必须停下并提示重录锚点，绝不能按旧坐标盲点。"""
        try:
            pos = self._gui.locateCenterOnScreen(image, confidence=0.8)
        except Exception:
            return None
        if pos is None:
            return None
        return (pos.x, pos.y)

    def type_text(self, text):
        # 中文走剪贴板粘贴，避免输入法切换问题
        self._clip.copy(text)
        self._gui.hotkey("ctrl", "v")

    def hotkey(self, *keys):
        self._gui.hotkey(*keys)

    def wait(self, ms):
        time.sleep(ms / 1000.0)

    def scroll(self, amount):
        self._gui.scroll(amount)

    def copy(self):
        self._gui.hotkey("ctrl", "c")
        time.sleep(max(self.copy_wait_ms, 0) / 1000.0)
        return self._clip.paste()

    def paste(self):
        self._gui.hotkey("ctrl", "v")

    def get_clipboard(self):
        return self._clip.paste()


def find_anchor(driver, steps: list[dict]):
    """每轮提取开始前重新定位搜索结果列表：取步骤里第一个 click_image
    步骤的模板图作为锚点，现找现定位。找到返回 (x, y)；
    没有锚点步骤时返回 None（表示无需锚定，直接按步骤跑）；
    有锚点但找不到时返回 False（调用方必须停下并提示重录锚点，
    绝不能按录制时的旧坐标盲点）。"""
    for step in steps:
        if step.get("type") == "click_image" and step.get("image"):
            pos = driver.locate_image(step["image"])
            return pos if pos is not None else False
    return None


class ReplayEngine:
    """按顺序执行步骤；on_step 回调用于 GUI 显示进度/日志。"""

    def __init__(self, driver, on_step=None, on_log=None):
        self.driver = driver
        self.on_step = on_step
        self.on_log = on_log

    def _log(self, msg: str) -> None:
        if self.on_log:
            self.on_log(msg)

    def run(self, steps: list[dict], stop_after: int | None = None) -> int:
        """返回执行了多少步。某步抛错时直接抛出，调用方负责记录断点。"""
        done = 0
        for i, step in enumerate(steps):
            if stop_after is not None and i >= stop_after:
                break
            t = step["type"]
            self._log(f"步骤 {i + 1}/{len(steps)}: {t} {step}")
            if self.on_step:
                self.on_step(i, step)
            if t == "click":
                self.driver.click(step["x"], step["y"])
            elif t == "click_image":
                self.driver.click_image(step["image"], step.get("x"), step.get("y"))
            elif t == "type":
                self.driver.type_text(step["text"])
            elif t == "hotkey":
                self.driver.hotkey(*step["keys"])
            elif t == "wait":
                self.driver.wait(step["wait_ms"])
            elif t == "scroll":
                self.driver.scroll(step["amount"])
            elif t == "copy":
                self.driver.copy()
            elif t == "paste":
                self.driver.paste()
            else:
                raise ValueError(f"未知步骤类型：{t}")
            done += 1
        return done
