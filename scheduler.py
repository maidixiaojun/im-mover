"""定时器：纯逻辑（不依赖 tkinter），供 GUI 与测试共用。

规则（PRD v0.2，已确认）：
  - 间隔 schedule_interval_minutes，默认 5 分钟，可改；0 表示不自动定时。
  - 到点自动执行一轮；上一轮未完成时跳过本轮，不重叠执行。
  - 程序重开后自动恢复：关闭前在运行，重开后自动继续；关闭前已停止，
    重开后保持停止。运行状态存在配置 timer_running 里。
只用标准库。
"""
from __future__ import annotations

from datetime import datetime, timedelta

# 单轮取到超过这么多条时，结果页警告并要求人工确认后才能发送
# （业务预期：5 分钟间隔下每轮不超过 10 条；无硬性上限）。
OVERFLOW_WARN_THRESHOLD = 50


def compute_next_run(last_run: datetime | None,
                     interval_minutes: int) -> datetime | None:
    """下次运行时间 = 上次运行时间 + 间隔。间隔 <=0 时不自动跑，返回 None。"""
    if not interval_minutes or interval_minutes <= 0:
        return None
    base = last_run or datetime.now()
    return base + timedelta(minutes=interval_minutes)


def should_confirm_before_send(new_count: int,
                               threshold: int = OVERFLOW_WARN_THRESHOLD) -> bool:
    """单轮新内容超过阈值时，需要人工确认后才能发送（自动模式下本轮也暂停）。"""
    return new_count > threshold


def format_next_run_text(next_run: datetime | None,
                         now: datetime | None = None) -> str:
    """“下次运行 15:35（4 分钟后）”这种大白话；不自动跑时返回“已停止”。"""
    if next_run is None:
        return "已停止"
    now = now or datetime.now()
    mins = max(0, int((next_run - now).total_seconds() // 60))
    return f"{next_run.strftime('%H:%M')}（{mins} 分钟后）"


class Scheduler:
    """定时器状态机：running/last_run/next_run；不自己开线程。

    GUI 侧用 tkinter 的 after() 每秒检查一次：到点且上一轮未完成时
    调用回调跑一轮；跑完后更新 last_run。"""

    def __init__(self, interval_minutes: int = 5, running: bool = False,
                 last_run: datetime | None = None):
        self.interval_minutes = interval_minutes
        self.running = running
        self.last_run = last_run
        self.busy = False  # 上一轮是否还在跑

    def next_run(self) -> datetime | None:
        if not self.running:
            return None
        return compute_next_run(self.last_run, self.interval_minutes)

    def due(self, now: datetime | None = None) -> bool:
        """是否到点该跑一轮：运行中、间隔有效、已到下次时间、上一轮已跑完。"""
        if not self.running or self.busy:
            return False
        nxt = self.next_run()
        if nxt is None:
            return False
        return (now or datetime.now()) >= nxt

    def start(self) -> None:
        """开始定时：立即先跑一轮（last_run 置空表示立刻到期）。"""
        self.running = True
        self.last_run = None

    def stop(self) -> None:
        self.running = False

    def mark_run_started(self, now: datetime | None = None) -> None:
        self.busy = True
        self.last_run = now or datetime.now()

    def mark_run_finished(self) -> None:
        self.busy = False
