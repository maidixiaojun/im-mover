"""钉钉发送：调用官方 dws CLI（DingTalk Workspace CLI）。

!!! @ 人参数不要凭空编 !!!
  v0.1 的主命令（已在公开资料里核实过的写法）是：
      dws chat +send-to-group --group "<群名>" --content "<内容>" --yes --format json
  该命令本身是否支持 @、以及 @ 的参数名（例如 --at-users / --at-user-ids），
  必须在用户 Windows 机上实测 `dws chat +send-to-group --help` 后才能确认。
  本模块因此：
    - 主命令默认不带任何 @ 参数；
    - 提供 extra_args 插槽：用户在 GUI/配置里填入实测确认的参数后才拼进去；
    - 提供 fallback 说明：若 CLI 不暴露 @，改用 `dws api` 直接调钉钉
      群发 OpenAPI（传 atUsers），具体接口名/参数以 `dws api --help` 和
      钉钉开放平台文档为准，v0.1 不在这里编造一个未经核实的命令。

  首次使用前必须在 Windows 上跑 `dws auth login`（OAuth 扫码），
  且组织管理员需在 open-dev.dingtalk.com 开通 CLI Access。
"""
from __future__ import annotations

import json
import random
import subprocess
import time


def build_send_group_command(
    group: str,
    content: str,
    dws_path: str = "dws",
    extra_args: list[str] | None = None,
) -> list[str]:
    """主命令。extra_args 仅用于填入实测确认过的 @ 参数，默认不传。"""
    cmd = [dws_path, "chat", "+send-to-group",
           "--group", group, "--content", content, "--yes", "--format", "json"]
    if extra_args:
        cmd.extend(extra_args)
    return cmd


def build_resolve_phone_command(phone: str, dws_path: str = "dws") -> list[str]:
    return [dws_path, "contact", "user", "search-mobile",
            "--mobile", phone, "--format", "json"]


def build_send_status_command(open_task_id: str, dws_path: str = "dws") -> list[str]:
    return [dws_path, "chat", "message", "query-send-status",
            "--open-task-id", open_task_id, "--format", "json"]


def parse_send_result(stdout: str) -> dict:
    """解析 dws 发送的 JSON 输出。返回统一结构。"""
    try:
        data = json.loads(stdout)
    except Exception:
        return {"success": False, "raw": stdout, "error": "输出不是合法 JSON"}
    # dws 的字段名以实测为准；这里做宽松提取
    status = str(data.get("sendStatus") or data.get("status") or "").upper()
    task_id = data.get("openTaskId") or data.get("open_task_id") or ""
    return {
        "success": status in ("SUCCESS", "SUCCEEDED", "OK") or bool(task_id),
        "send_status": status,
        "open_task_id": task_id,
        "open_conversation_id": data.get("openConversationId") or "",
        "open_message_id": data.get("openMessageId") or "",
        "raw": data,
    }


def parse_resolve_phone(stdout: str) -> str:
    """从 search-mobile 的 JSON 输出里取 userId；取不到返回 ''。"""
    try:
        data = json.loads(stdout)
    except Exception:
        return ""
    if isinstance(data, dict):
        for key in ("userId", "userid", "staffId"):
            if data.get(key):
                return str(data[key])
        # 可能是列表包一层
        for v in data.values():
            if isinstance(v, list) and v and isinstance(v[0], dict):
                for key in ("userId", "userid", "staffId"):
                    if v[0].get(key):
                        return str(v[0][key])
    if isinstance(data, list) and data and isinstance(data[0], dict):
        return str(data[0].get("userId") or data[0].get("staffId") or "")
    return ""


def at_fallback_note() -> str:
    return (
        "若 `dws chat +send-to-group --help` 显示无 @ 参数：不要在正文里只写 '@名字' "
        "假装 @ 到了。请改用 `dws api` 直接调钉钉群消息发送 OpenAPI，"
        "在请求体里传 atUsers（userId 列表）。具体命令/接口以 Windows 上 "
        "`dws api --help` 与钉钉开放平台文档为准，v0.1 不编造未经核实的命令。"
    )


class DwsSender:
    """逐条发送，带 dry-run、重试、延迟抖动、断点续发。

    runner: 可注入的函数 cmd(list[str]) -> (returncode, stdout, stderr)，
    默认用 subprocess。测试时注入假 runner，不真调 dws。
    """

    def __init__(self, dws_path: str = "dws", dry_run: bool = True,
                 delay_min_ms: int = 2000, delay_max_ms: int = 3000,
                 runner=None, on_log=None):
        self.dws_path = dws_path
        self.dry_run = dry_run
        self.delay_min_ms = delay_min_ms
        self.delay_max_ms = delay_max_ms
        self.runner = runner or self._default_runner
        self.on_log = on_log

    def _log(self, msg: str) -> None:
        if self.on_log:
            self.on_log(msg)

    @staticmethod
    def _default_runner(cmd: list[str]):
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        except FileNotFoundError as exc:
            # dws 可执行文件不存在：不要让调用方只看到裸的 [WinError 2]。
            # 把实际用的 dws 路径写进错误里，GUI 才能告诉用户去哪改路径 / 先登录。
            raise OSError(
                f"找不到 dws 可执行文件：{cmd[0]!r}。"
                f"请检查配置里的 dws 路径，或先在安装目录跑 dws auth login。"
            ) from exc
        return p.returncode, p.stdout, p.stderr

    def _sleep_with_jitter(self) -> None:
        ms = random.randint(self.delay_min_ms, self.delay_max_ms)
        time.sleep(ms / 1000.0)

    def resolve_phone(self, phone: str) -> str:
        cmd = build_resolve_phone_command(phone, self.dws_path)
        if self.dry_run:
            self._log(f"[dry-run] 解析手机号命令：{' '.join(cmd)}")
            return ""
        rc, out, err = self.runner(cmd)
        if rc != 0:
            self._log(f"解析手机号失败 {phone}: {err.strip()}")
            return ""
        return parse_resolve_phone(out)

    def send_one(self, group: str, content: str, extra_args=None) -> dict:
        cmd = build_send_group_command(group, content, self.dws_path, extra_args)
        if self.dry_run:
            self._log(f"[dry-run] {' '.join(cmd)}")
            return {"success": True, "dry_run": True, "open_task_id": ""}
        last: dict = {"success": False, "error": "未执行"}
        for attempt in range(1, 4):  # 最多 3 次
            rc, out, err = self.runner(cmd)
            if rc == 0:
                last = parse_send_result(out)
                if last["success"]:
                    return last
            else:
                last = {"success": False, "error": err.strip() or out.strip()}
            self._log(f"发送失败，第 {attempt}/3 次重试：{last}")
            self._sleep_with_jitter()
        return last

    def send_batch(self, group: str, items: list[dict], extra_args=None,
                   already_sent_keys: set | None = None, batch_size: int = 20) -> dict:
        """items 是 results.jsonl 的行，每行含 key/text。返回统计。

        already_sent_keys：已发过的 key（从 sent.log / results.jsonl 的 sent 字段恢复），
        跳过这些，实现断点续发。batch_size：每发满这么多条记一次批次日志。
        """
        sent_keys = set(already_sent_keys or set())
        ok = skipped = failed = 0
        results: list[dict] = []
        for idx, item in enumerate(items):
            key = item.get("key", "")
            if key and key in sent_keys:
                skipped += 1
                continue
            res = self.send_one(group, item.get("text", ""), extra_args)
            results.append({"key": key, "result": res})
            if res.get("success"):
                ok += 1
                if key:
                    sent_keys.add(key)
            else:
                failed += 1
            if batch_size and batch_size > 0 and (ok + failed) % batch_size == 0:
                self._log(f"已处理一批（{batch_size} 条）：成功 {ok} / 失败 {failed}")
            self._sleep_with_jitter()
        return {"ok": ok, "skipped": skipped, "failed": failed,
                "sent_keys": sent_keys, "results": results}
