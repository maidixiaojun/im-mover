"""提取：从剪贴板读出复制的文本，去重后写 results.jsonl。

去重键 = sha256(发送时间 + 发送人 + 正文前 200 字)。
翻页结束判断：连续 2 页没有新条目，即认为到底。
"""
from __future__ import annotations

import hashlib
import os
import re

from storage import append_jsonl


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
    def __init__(self, results_path: str):
        self.results_path = results_path
        self.seen: set[str] = set()
        self._load_seen()
        self.empty_pages_in_row = 0  # 连续空页计数
        self._new_since_page_boundary = 0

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
                except Exception:
                    continue

    def add_raw(self, raw: str, sender: str = "", sent_at: str = "") -> bool:
        """加一条复制结果。返回 True=新条目已写入，False=重复/空白。"""
        parsed = parse_clipboard(raw)
        sender = sender or parsed["sender"]
        sent_at = sent_at or parsed["sent_at"]
        text = parsed["text"]
        if not text:
            return False
        key = dedup_key(sent_at, sender, text)
        if key in self.seen:
            return False
        self.seen.add(key)
        self._new_since_page_boundary += 1
        append_jsonl(self.results_path, {
            "key": key, "sender": sender, "sent_at": sent_at,
            "text": text, "sent": False, "sent_open_task_id": "",
        })
        return True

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
