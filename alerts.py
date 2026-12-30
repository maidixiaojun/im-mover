"""告警库：发送失败的条目专用，存在 data/alerts.jsonl。

规则（PRD v0.2）：
  - 失败记录只出现在这里，不混进普通日志页；日志页只写一行
    “有 Y 条失败，见‘发送与告警’页”。
  - 每条告警：失败时间、哪条消息（发送人+时间+正文摘要）、失败原因
    （大白话）、所属轮次、已重试次数、状态（未处理/已处理/已重发成功）。
  - 发送失败跳过继续发下一条，不中断整批、不停定时器。
  - 保留期 alert_retention_days（默认 30 天，可按天配置），到期自动清理。
只用标准库。
"""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timedelta

STATUS_UNRESOLVED = "unresolved"  # 未处理
STATUS_RESOLVED = "resolved"      # 已处理
STATUS_RESENT = "resent"          # 已重发成功


def plain_reason(reason: str) -> str:
    """把 dws/系统报错翻译成大白话；翻不出来的原样留一句。"""
    r = (reason or "").strip()
    if not r:
        return "原因不明，请把这行发给实施方看"
    low = r.lower()
    if "timeout" in low or "timed out" in low or "超时" in r:
        return "钉钉那边没反应，已重试 3 次"
    if "401" in r or "unauthorized" in low or "未登录" in r or "login" in low:
        return "dws 没登录，请先跑 dws auth login 重新登录"
    if "not found" in low or "找不到 dws" in r or "winerror 2" in low:
        return "找不到 dws 程序，请检查配置页的 dws 路径"
    if "json" in low:
        return "钉钉返回的内容看不懂（不是正常结果）"
    return r + "（不懂可以把这行发给实施方看）"


class AlertsStore:
    """alerts.jsonl：每行一条失败记录。"""

    def __init__(self, path: str):
        self.path = path

    def add(self, key: str, sender: str = "", sent_at: str = "",
            text: str = "", reason: str = "", run_id: str = "",
            attempts: int = 3) -> dict:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        row = {
            "alert_id": uuid.uuid4().hex[:12],
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "key": key,
            "sender": sender,
            "sent_at": sent_at,
            "text": (text or "")[:100],
            "reason": plain_reason(reason),
            "run_id": run_id,
            "attempts": attempts,
            "status": STATUS_UNRESOLVED,
        }
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return row

    def list_all(self) -> list[dict]:
        if not os.path.exists(self.path):
            return []
        rows: list[dict] = []
        with open(self.path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except Exception:
                    continue
        return rows

    def unresolved(self) -> list[dict]:
        return [r for r in self.list_all() if r.get("status") == STATUS_UNRESOLVED]

    def unresolved_count(self) -> int:
        return len(self.unresolved())

    def _rewrite(self, rows: list[dict]) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    def mark_resolved(self, alert_id: str) -> bool:
        rows = self.list_all()
        changed = False
        for r in rows:
            if r.get("alert_id") == alert_id and r.get("status") == STATUS_UNRESOLVED:
                r["status"] = STATUS_RESOLVED
                changed = True
        if changed:
            self._rewrite(rows)
        return changed

    def mark_all_resolved(self) -> int:
        rows = self.list_all()
        n = 0
        for r in rows:
            if r.get("status") == STATUS_UNRESOLVED:
                r["status"] = STATUS_RESOLVED
                n += 1
        if n:
            self._rewrite(rows)
        return n

    def mark_resent(self, alert_id: str) -> bool:
        rows = self.list_all()
        changed = False
        for r in rows:
            if r.get("alert_id") == alert_id:
                r["status"] = STATUS_RESENT
                changed = True
        if changed:
            self._rewrite(rows)
        return changed

    def clear_resolved(self) -> int:
        rows = self.list_all()
        kept = [r for r in rows if r.get("status") == STATUS_UNRESOLVED]
        removed = len(rows) - len(kept)
        if removed:
            self._rewrite(kept)
        return removed

    def purge(self, retention_days: int, now: datetime | None = None) -> int:
        """删除 time 早于“现在 - 保留天数”的告警。<=0 表示永久保留。"""
        if retention_days is None or retention_days <= 0:
            return 0
        if not os.path.exists(self.path):
            return 0
        now = now or datetime.now()
        cutoff = now - timedelta(days=retention_days)
        kept: list[dict] = []
        removed = 0
        for row in self.list_all():
            try:
                t = datetime.strptime(row.get("time") or "", "%Y-%m-%d %H:%M:%S")
            except Exception:
                kept.append(row)
                continue
            if t < cutoff:
                removed += 1
            else:
                kept.append(row)
        if removed:
            self._rewrite(kept)
        return removed
