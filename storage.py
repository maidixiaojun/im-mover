"""存储：results.jsonl / 日志 / 录制文件路径。只用标准库。"""
from __future__ import annotations

import json
import os
import shutil
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
RECORDINGS_DIR = os.path.join(DATA_DIR, "recordings")
LOGS_DIR = os.path.join(DATA_DIR, "logs")
RESULTS_PATH = os.path.join(DATA_DIR, "results.jsonl")
RECORDING_PATH = os.path.join(DATA_DIR, "recording.json")
SENT_LOG_PATH = os.path.join(DATA_DIR, "sent.log")
APP_LOG_PATH = os.path.join(LOGS_DIR, "app.log")


def ensure_dirs() -> None:
    for d in (DATA_DIR, RECORDINGS_DIR, LOGS_DIR):
        os.makedirs(d, exist_ok=True)


def append_jsonl(path: str, obj: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def read_jsonl(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    rows: list[dict] = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def append_log(path: str, message: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"[{ts}] {message}\n")


def store_reference_video(src_path: str) -> str:
    """把用户上传的参考视频复制到 data/recordings/，返回新路径。

    注意：视频只是人工参考（给操作员看“当时是怎么点的”），
    v0.1 不会、也不能把视频自动转成自动化步骤。
    """
    ensure_dirs()
    name = os.path.basename(src_path)
    dest = os.path.join(RECORDINGS_DIR, name)
    if os.path.abspath(src_path) != os.path.abspath(dest):
        shutil.copyfile(src_path, dest)
    return dest
