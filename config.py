"""配置管理：IM 搬运工具 v0.1

只用标准库。配置持久化到 data/config.json。
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field


from storage import CONFIG_PATH  # noqa: E402


def default_config_path() -> str:
    return CONFIG_PATH


@dataclass
class Config:
    # IM1（只能走 GUI 的企业 IM）
    im1_app_path: str = ""          # 如 C:\\Program Files\\XXX\\XXX.exe
    im1_group_name: str = ""        # 置顶群名（录制时按此群操作）
    search_type: str = ""           # 筛选：消息类型，如 文本/图片/文件，空=不限
    search_date_from: str = ""      # 筛选：开始日期 YYYY-MM-DD，空=不限
    search_date_to: str = ""        # 筛选：结束日期 YYYY-MM-DD，空=不限
    search_person: str = ""         # 搜索框里输入的指定人员
    # IM2（钉钉，经 dws-cli 发送）
    dingtalk_group: str = ""        # 钉钉置顶群名
    at_phones: list = field(default_factory=list)  # 要 @ 的人手机号，可多个
    at_user_ids: list = field(default_factory=list)  # 已解析出的钉钉 userId（可选）
    # @ 参数：必须在真机上跑 `dws chat +send-to-group --help` 核实后才填。
    # 例如核实后是 --at-users，则填 ["--at-users", "{user_ids}"]，
    # {user_ids} 会被替换成逗号分隔的 userId。未核实前留空，发送时不带 @。
    dws_extra_args: list = field(default_factory=list)
    # 运行参数
    delay_min_ms: int = 2000
    delay_max_ms: int = 3000
    batch_size: int = 20
    # 录制 / 参考视频
    recording_path: str = ""        # data/recording.json（相对或绝对路径）
    reference_video_path: str = ""  # data/recordings/ 下的参考视频
    dws_path: str = "dws"           # dws 可执行文件，Windows 打包后为同目录 dws.exe
    dry_run: bool = True            # 默认 dry-run：只打印命令，不真发

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Config":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in (data or {}).items() if k in known})


def load_config(path: str | None = None) -> Config:
    path = path or default_config_path()
    if not os.path.exists(path):
        return Config()
    with open(path, "r", encoding="utf-8") as f:
        return Config.from_dict(json.load(f))


def save_config(cfg: Config, path: str | None = None) -> str:
    path = path or default_config_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg.to_dict(), f, ensure_ascii=False, indent=2)
    return path


def validate(cfg: Config) -> list[str]:
    """返回错误信息列表；空列表 = 通过。"""
    errors: list[str] = []
    if not cfg.im1_group_name.strip():
        errors.append("IM1 置顶群名未填")
    if not cfg.dingtalk_group.strip():
        errors.append("钉钉群名未填")
    for phone in cfg.at_phones:
        if not re.fullmatch(r"\+?\d{7,15}", str(phone).strip()):
            errors.append(f"@ 手机号格式不对：{phone}")
    for label, value in (("开始日期", cfg.search_date_from), ("结束日期", cfg.search_date_to)):
        if value and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
            errors.append(f"{label}应为 YYYY-MM-DD：{value}")
    if cfg.delay_min_ms < 0 or cfg.delay_max_ms < cfg.delay_min_ms:
        errors.append("延迟范围不对：delay_min_ms 应 >=0 且 <= delay_max_ms")
    if cfg.batch_size < 1:
        errors.append("batch_size 应 >= 1")
    return errors
