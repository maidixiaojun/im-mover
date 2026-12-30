"""练习模式：用系统记事本（notepad.exe）跑通全流程，不用 IM1。

规则（PRD v0.2，已确认）：
  - 一键生成练习步骤：打开记事本 -> 输入 3 条测试消息
    （每行带发送人、时间、正文，格式与 IM1 搜索结果一致）
    -> 全选复制 -> 提取 -> 在结果页看到 3 条练习数据。
  - 练习数据只进练习结果（source=practice），结果页里标“练习”，
    可一键清空，不污染正式结果库与历史库。
  - 练习数据可以发到真实钉钉群（D-07），按测试时配置的 @ 人发送；
    发送前结果页和发送页都会明确标出“这是练习数据”。
  - 不写死记事本路径，用系统记事本 notepad.exe。
只用标准库。Windows 上回放用 win+R 打开记事本；Linux 上不真跑，
只把 3 条样例文本直接喂给提取器（日志里写明是模拟）。
"""
from __future__ import annotations

# 3 条练习消息：格式与 IM1 搜索结果一致（发送人 时间\n正文）。
PRACTICE_LINES = [
    "张三 2026-12-30 15:00\n练习消息一：会议改到下午三点",
    "张三 2026-12-30 15:01\n练习消息二：收到，明天发你",
    "张三 2026-12-30 15:02\n练习消息三：这是一条练习数据，不会混进正式结果",
]

PRACTICE_TEXT = "\n".join(PRACTICE_LINES)


def build_practice_steps() -> list[dict]:
    """一键生成的练习步骤（Windows 回放用）。

    win+R -> 输入 notepad -> 回车 -> 等记事本打开 ->
    输入 3 条测试消息 -> Ctrl+A 全选 -> Ctrl+C 复制。
    注意：练习模式里 Ctrl+A 是对记事本里的测试文字全选，
    与 IM1“不能全选复制”的约束不冲突——IM1 正式提取仍逐条复制。
    """
    return [
        {"type": "hotkey", "keys": ["win", "r"]},
        {"type": "wait", "wait_ms": 500},
        {"type": "type", "text": "notepad"},
        {"type": "hotkey", "keys": ["enter"]},
        {"type": "wait", "wait_ms": 1000},
        {"type": "type", "text": PRACTICE_TEXT},
        {"type": "hotkey", "keys": ["ctrl", "a"]},
        {"type": "hotkey", "keys": ["ctrl", "c"]},
        {"type": "wait", "wait_ms": 500},
    ]


def practice_sample_texts() -> list[str]:
    """练习的 3 条消息文本（Linux 模拟提取 / 单元测试用）。"""
    return list(PRACTICE_LINES)


def split_practice_text(raw: str) -> list[str]:
    """把记事本里全选复制出来的一大段文字，按“发送人 时间”切成逐条。

    每条的开头形如 "张三 2026-12-30 15:00"；找不到这种开头时，
    整段算一条返回（调用方再按单条处理，不丢数据）。
    """
    import re

    text = (raw or "").strip()
    if not text:
        return []
    starts = [m.start() for m in re.finditer(
        r"(?m)^[^\n]{1,30}[ \t]+\d{4}-\d{2}-\d{2}[ \t]+\d{2}:\d{2}", text)]
    if len(starts) <= 1:
        return [text]
    out = []
    for i, s in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else len(text)
        chunk = text[s:end].strip()
        if chunk:
            out.append(chunk)
    return out or [text]
