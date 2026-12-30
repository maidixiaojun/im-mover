"""提取：从剪贴板读出复制的文本，去重后写 results.jsonl。

去重键 = sha256(发送时间 + 发送人 + 正文前 200 字)。
翻页结束判断：连续 2 页没有新条目，即认为到底。
v0.2：新增历史库去重——新条目与全部历史比对，正文相同即算重复；
重复的直接丢弃，不写入结果库、不发送，只计数。
"""
from __future__ import annotations

import hashlib
import os
import re
from datetime import datetime

from history import text_key as _text_key
from storage import append_jsonl


def text_key(text: str) -> str:
    """正文指纹：SHA256(正文全文) 前 16 位。正文相同即重复的依据。"""
    return _text_key(text)


def new_run_id(now: datetime | None = None) -> str:
    """运行轮次标识，如 20261230-153000，用于追溯哪一轮取到的。"""
    return (now or datetime.now()).strftime("%Y%m%d-%H%M%S")


def format_summary(fetched: int, new: int, dup: int,
                   sent_ok: int = 0, failed: int = 0, skipped: int = 0) -> str:
    """每轮汇总固定文案。N = M + K 必须成立；M=0 时写明未发送。"""
    base = f"本轮：取到 {fetched} 条，其中新内容 {new} 条，重复 {dup} 条已丢弃"
    if new == 0:
        return base + "，本次无新内容，未发送。"
    return base + f"，发送成功 {sent_ok} 条，失败 {failed} 条，跳过 {skipped} 条。"


def should_confirm_before_send(new_count: int, threshold: int = 50) -> bool:
    """单轮新内容超过阈值时，结果页警告并要求人工确认后才能发送，
    自动模式下本轮也暂停自动发。无硬性条数上限。"""
    return new_count > threshold


def dedup_key(sent_at: str = "", sender: str = "", text: str = "") -> str:
    raw = f"{sent_at.strip()}|{sender.strip()}|{text.strip()[:200]}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def parse_clipboard(raw: str) -> dict:
    """尽力从一段复制文本里拆出时间/发送人/正文。

    IM1 的复制格式因客户端而异，这里只做宽松解析：
    形如 "张三 2026-12-30 10:00\n正文..." 时能拆出 sender/sent_at，
    拆不出来时 sender/sent_at 留空，正文就是整段（去重仍可用）。
    """
    text = (raw or "").strip()
    if not text:
        return {"sender": "", "sent_at": "", "text": ""}
    m = re.match(
        r"^(?P<sender>[^\n]{1,30})[ \t]+(?P<sent_at>\d{4}-\d{2}-\d{2}[ \t]+\d{2}:\d{2}(?::\d{2})?)\s*\n(?P<body>.*)$",
        text,
        re.DOTALL,
    )
    if m:
        return {"sender": m.group("sender").strip(), "sent_at": m.group("sent_at").strip(),
                "text": m.group("body").strip()}
    return {"sender": "", "sent_at": "", "text": text}


class Extractor:
    def __init__(self, results_path: str, history=None, run_id: str = "",
                 source: str = "extract"):
        self.results_path = results_path
        # history 是 HistoryStore（可选）：有它时新条目与全部历史比对。
        # 练习模式（source="practice"）不写历史库、不查历史库。
        self.history = history
        self.run_id = run_id or new_run_id()
        self.source = source
        self.seen: set[str] = set()
        self.seen_text_keys: set[str] = set()
        self._load_seen()
        self.empty_pages_in_row = 0  # 连续空页计数
        self._new_since_page_boundary = 0
        # 本轮计数（结果页汇总条用）：取到 / 新内容 / 重复丢弃。
        self.fetched = 0
        self.new_count = 0
        self.duplicate_count = 0

    def note_page_boundary(self) -> int:
        """翻页时调用：统计自上次翻页以来新增条数，更新连续空页计数。

        运行页回放用的是 add_raw() 而不是 add_page()，所以必须在
        scroll 步骤处显式调这个方法，否则 is_finished() 永远不会变真。
        返回自上次翻页以来的新增数。
        """
        n = self._new_since_page_boundary
        self._new_since_page_boundary = 0
        if n == 0:
            self.empty_pages_in_row += 1
        else:
            self.empty_pages_in_row = 0
        return n

    def _load_seen(self) -> None:
        if not os.path.exists(self.results_path):
            return
        with open(self.results_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    import json
                    row = json.loads(line)
                    if row.get("key"):
                        self.seen.add(row["key"])
                    if row.get("text_key"):
                        self.seen_text_keys.add(row["text_key"])
                except Exception:
                    continue

    def _is_duplicate(self, key: str, tkey: str) -> bool:
        """正文相同即重复：结果库内或历史库内任一指纹命中都算重复。"""
        if key in self.seen or tkey in self.seen_text_keys:
            return True
        if self.history is not None and self.source != "practice":
            return self.history.contains(key, tkey)
        return False

    def add_raw_status(self, raw: str, sender: str = "", sent_at: str = "") -> str:
        """加一条复制结果。返回 "new" / "duplicate" / "blank"。
        重复的直接丢弃：不写入结果库、不发送，只计数。"""
        parsed = parse_clipboard(raw)
        sender = sender or parsed["sender"]
        sent_at = sent_at or parsed["sent_at"]
        text = parsed["text"]
        if not text:
            return "blank"
        self.fetched += 1
        key = dedup_key(sent_at, sender, text)
        tkey = text_key(text)
        if self._is_duplicate(key, tkey):
            self.duplicate_count += 1
            return "duplicate"
        self.seen.add(key)
        self.seen_text_keys.add(tkey)
        self._new_since_page_boundary += 1
        self.new_count += 1
        append_jsonl(self.results_path, {
            "key": key, "text_key": tkey, "sender": sender, "sent_at": sent_at,
            "text": text, "sent": False, "sent_open_task_id": "",
            "source": self.source, "run_id": self.run_id, "status": "new",
        })
        # 新内容写入历史库（练习模式不写，见 __init__）。
        if self.history is not None and self.source != "practice":
            self.history.add(key, tkey, sender=sender, sent_at=sent_at,
                             text_preview=text, run_id=self.run_id)
        return "new"

    def add_raw(self, raw: str, sender: str = "", sent_at: str = "") -> bool:
        """加一条复制结果。返回 True=新条目已写入，False=重复/空白。"""
        return self.add_raw_status(raw, sender, sent_at) == "new"

    def add_page(self, raw_texts: list[str]) -> int:
        """处理一页的若干条复制结果。返回本页新增数；并更新连续空页计数。"""
        new_count = 0
        for raw in raw_texts:
            if self.add_raw(raw):
                new_count += 1
        if new_count == 0:
            self.empty_pages_in_row += 1
        else:
            self.empty_pages_in_row = 0
        return new_count

    def is_finished(self) -> bool:
        """连续 2 页无新条目 => 到底。"""
        return self.empty_pages_in_row >= 2
