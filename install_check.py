"""安装检查：版本比较、dws 版本解析、已装 Python 包检查。

只用标准库，所以可以在 Linux 测试环境里跑，也可以在 Windows 上
被 build_windows.bat 调用。

设计原则（不要凭空编造）：
  - dws 的 --version 输出格式没有核实过，所以只做宽松解析：
    在输出里找第一个形如 1.0.74 的版本号；找不到就返回 ''，
    调用方把 '' 当成“版本未知，按不同版本处理（覆盖安装）”，
    绝不把解析失败当成“相同版本，跳过”。
  - Python 包版本用 importlib.metadata 查已安装的版本，
    与 requirements.txt 里钉死的版本做比较。
"""
from __future__ import annotations

import importlib.metadata
import os
import re
import sys

# dws 钉死的版本（与 vendor/dws-VERSION.txt 一致）。
# 改版本时先更新 dws-VERSION.txt，再改这里。
BUNDLED_DWS_VERSION = "1.0.74"

_VERSION_RE = re.compile(r"\d+(?:\.\d+)*")
# 至少带一个点的版本号才算数（如 1.0.74、4.10.0.84），避免把
# "Python 3.12" 里的 3、或 "v1" 这种碎片当成版本号。
# 优先匹配 'v' 开头的版本（如 "release 2.0, dws v1.0.74" 应取 1.0.74
# 而不是 2.0），与 installer.iss 里的 ExtractVersionToken 保持一致。
_V_VERSION_RE = re.compile(r"v(\d+\.\d+(?:\.\d+)*)")
_FULL_VERSION_RE = re.compile(r"v?(\d+\.\d+(?:\.\d+)*)")


def _find_version(s: str) -> str:
    """找版本号：先找 'v' 开头的，没有再找第一个带点的数字串。"""
    m = _V_VERSION_RE.search(str(s))
    if m:
        return m.group(1)
    m = _FULL_VERSION_RE.search(str(s))
    return m.group(1) if m else ""


def parse_version(s: str) -> tuple[int, ...]:
    """从字符串里提取第一个版本号，返回整数元组；没有版本号返回 ()。

    例如 parse_version("dws version 1.0.74") == (1, 0, 74)，
    parse_version("v4.10.0.84") == (4, 10, 0, 84)，
    parse_version("no version here") == ()。
    """
    if not s:
        return ()
    v = _find_version(str(s))
    if not v:
        return ()
    return tuple(int(p) for p in v.split("."))


def is_same_version(a: str, b: str) -> bool:
    """两个版本字符串是否相同。任一解析不出来都返回 False（按不同处理）。"""
    pa, pb = parse_version(a), parse_version(b)
    if not pa or not pb:
        return False
    return pa == pb


def dws_version_from_output(text: str) -> str:
    """从 `dws --version` 的输出里宽松解析版本号。

    只找第一个形如 X.Y[.Z...] 的 token；找不到返回 ''。
    不假设任何输出格式（比如不假设是 "dws version 1.0.74" 还是
    "1.0.74" 还是 JSON），所以不要在这里写死某种格式。
    """
    if not text:
        return ""
    return _find_version(str(text))


def should_skip_dws(installed_version: str, bundled_version: str = BUNDLED_DWS_VERSION) -> bool:
    """已装 dws 是否可以跳过（不重复安装）。

    只有已装版本能解析出来、且与随包版本完全相同，才跳过。
    版本缺失、解析失败、版本不同，一律返回 False（覆盖安装）。
    """
    if not installed_version or not bundled_version:
        return False
    return is_same_version(installed_version, bundled_version)


def check_package_versions(requirements: dict[str, str]) -> list[tuple[str, str, str, str]]:
    """检查已安装的 Python 包版本。

    requirements: {包名: 钉死的版本}，如 {"pyautogui": "0.9.54"}。
    返回 [(包名, 已装版本, 要求版本, 状态)]，状态是：
      'ok'       已装且版本与要求相同；
      'missing'  未安装；
      'mismatch' 已装但版本不同。
    """
    results: list[tuple[str, str, str, str]] = []
    for name, required in requirements.items():
        try:
            installed = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            results.append((name, "", required, "missing"))
            continue
        except Exception:
            results.append((name, "", required, "missing"))
            continue
        status = "ok" if is_same_version(installed, required) else "mismatch"
        results.append((name, installed, required, status))
    return results


def parse_requirements(path: str) -> dict[str, str]:
    """解析 requirements.txt 里 `包名==版本` 的行，返回 {包名: 版本}。

    忽略注释、空行和 `; sys_platform == ...` 这类环境标记。
    """
    reqs: dict[str, str] = {}
    if not os.path.exists(path):
        return reqs
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.split("#", 1)[0].strip()
            if not line or "==" not in line:
                continue
            line = line.split(";", 1)[0].strip()
            name, _, version = line.partition("==")
            name = name.strip()
            version = version.strip()
            if name and version:
                reqs[name] = version
    return reqs


def bundled_dws_version() -> str:
    """从 vendor/dws-VERSION.txt 里读钉死的 dws 版本；读不到就用常量。"""
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, "vendor", "dws-VERSION.txt")
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return BUNDLED_DWS_VERSION
    m = re.search(r"v(\d+\.\d+(?:\.\d+)*)", text)
    return m.group(1) if m else BUNDLED_DWS_VERSION


def _main(argv: list[str]) -> int:
    """命令行入口，供 build_windows.bat 调用。

    python install_check.py --check [requirements.txt]
        逐行打印 包名: 已装版本 / 要求版本 (状态)，有 mismatch 返回 2，
        全部 ok 或 missing 返回 0（missing 由 bat 负责安装）。
    python install_check.py --install-list [requirements.txt]
        只打印需要安装/覆盖的包（missing 或 mismatch），每行 `包名==版本`，
        供 bat 用 pip install -r 安装；没有需要装的就什么也不打印。
    """
    if len(argv) < 2 or argv[1] not in ("--check", "--install-list"):
        print("用法: python install_check.py --check|--install-list [requirements.txt]",
              file=sys.stderr)
        return 1
    req_path = argv[2] if len(argv) > 2 else os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "requirements.txt")
    reqs = parse_requirements(req_path)
    if not reqs:
        print(f"没有从 {req_path} 解析到任何包", file=sys.stderr)
        return 1
    results = check_package_versions(reqs)
    if argv[1] == "--check":
        has_mismatch = False
        for name, installed, required, status in results:
            print(f"{name}: installed={installed or '(未安装)'} required={required} status={status}")
            if status == "mismatch":
                has_mismatch = True
        return 2 if has_mismatch else 0
    for name, _installed, required, status in results:
        if status in ("missing", "mismatch"):
            print(f"{name}=={required}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv))
