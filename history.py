"""历史库：所有已处理过的条目指纹，持久化在 data/history.jsonl。

去重规则（PRD v0.2 已确认）：
  - 指纹 = SHA256(发送时间 | 发送人 | 正文前 200 字) 前 16 位（沿用
    extractor.dedup_key，不另发明）；
  - 简化规则：正文相同即算重复，另算正文指纹 SHA256(正文全文) 前 16 位；
  - 任一指纹命中即判重复；
  - 新条目与全部历史比对，不只是本次运行、不是只跟上一轮比。
重复条目直接丢弃：不写入结果库、不发送；只计数。
保留期：history_retention_days（默认 90 天，0 = 永久保留），
启动时和每轮运行开始前各清理一次；只删历史库，不删结果库。
只用标准库。
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timedelta


def text_key(text: str) -> str:
    """正文指纹：SHA256(正文全文) 前 16 位。正文相同即重复的依据。"""
    return hashlib.sha256((text or "").strip().encode("utf-8")).hexdigest()[:16]


class HistoryStore:
    """history.jsonl：每行一条已处理过的条目指纹。"""

    def __init__(self, path: str):
        self.path = path
        self._keys: set[str] = set()
        self._text_keys: set[str] = set()
        self._load()

    def _load(self) -> None:
        if not os.path.exists(self.path):
            return
        with open(self.path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except Exception:
                    continue
                if row.get("key"):
                    self._keys.add(row["key"])
                if row.get("text_key"):
                    self._text_keys.add(row["text_key"])

    def __len__(self) -> int:
        return len(self._keys)

    def contains(self, key: str = "", text_key_value: str = "") -> bool:
        """任一指纹命中即判重复。空指纹不算命中。"""
        if key and key in self._keys:
            return True
        if text_key_value and text_key_value in self._text_keys:
            return True
        return False

    def add(self, key: str, text_key_value: str, sender: str = "",
            sent_at: str = "", text_preview: str = "", run_id: str = "",
            sent_at_dingtalk: str = "") -> None:
        """只在条目第一次被取到并判定为新内容时写一条。
        判定为重复时不写新行，只计数。"""
        if key in self._keys:
            return
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        row = {
            "key": key,
            "text_key": text_key_value,
            "sender": sender,
            "sent_at": sent_at,
            # 历史库只存正文前 200 字摘要，全文不存，以控制体积。
            "text": (text_preview or "")[:200],
            "first_seen_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "sent_at_dingtalk": sent_at_dingtalk,
            "run_id": run_id,
        }
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        self._keys.add(key)
        if text_key_value:
            self._text_keys.add(text_key_value)

    def purge(self, retention_days: int, now: datetime | None = None) -> int:
        """删除 first_seen_at 早于“现在 - 保留天数”的行。
        retention_days <= 0 表示永久保留，不删。返回删除的行数。"""
        if retention_days is None or retention_days <= 0:
            return 0
        if not os.path.exists(self.path):
            return 0
        now = now or datetime.now()
        cutoff = now - timedelta(days=retention_days)
        kept: list[dict] = []
        removed = 0
        with open(self.path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except Exception:
                    removed += 1
                    continue
                seen = row.get("first_seen_at") or ""
                try:
                    seen_dt = datetime.strptime(seen, "%Y-%m-%d %H:%M:%S")
                except Exception:
                    kept.append(row)  # 时间解析不出来时不删，宁可多留
                    continue
                if seen_dt < cutoff:
                    removed += 1
                else:
                    kept.append(row)
        if removed:
            with open(self.path, "w", encoding="utf-8") as f:
                for row in kept:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
            self._keys = {r["key"] for r in kept if r.get("key")}
            self._text_keys = {r["text_key"] for r in kept if r.get("text_key")}
        return removed
