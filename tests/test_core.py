"""测试：去重、配置校验、dws 命令构造、步骤解析、断点续发。

用标准库 unittest，不依赖 pytest，可在 Linux 上跑：
    python -m unittest discover -s tests -v
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import Config, validate  # noqa: E402
from dws_sender import (build_resolve_phone_command,  # noqa: E402
                        build_send_group_command, parse_resolve_phone,
                        parse_send_result, DwsSender)
from extractor import Extractor, dedup_key, parse_clipboard  # noqa: E402
from recorder import new_step, parse_steps  # noqa: E402
from replay import MockDriver, ReplayEngine  # noqa: E402


class TestDedup(unittest.TestCase):
    def test_same_text_dedups(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "results.jsonl")
            ex = Extractor(p)
            self.assertTrue(ex.add_raw("张三 2026-12-30 10:00\n你好"))
            self.assertFalse(ex.add_raw("张三 2026-12-30 10:00\n你好"))  # 重复
            # v0.2 已确认的简化规则：正文相同即算重复，时间不同也算重复。
            self.assertFalse(ex.add_raw("张三 2026-12-30 10:01\n你好"))
            self.assertTrue(ex.add_raw("张三 2026-12-30 10:01\n换个内容"))
            self.assertEqual(len(ex.seen), 2)

    def test_blank_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            ex = Extractor(os.path.join(d, "r.jsonl"))
            self.assertFalse(ex.add_raw("   "))
            self.assertEqual(len(ex.seen), 0)

    def test_pagination_end_after_two_empty_pages(self):
        with tempfile.TemporaryDirectory() as d:
            ex = Extractor(os.path.join(d, "r.jsonl"))
            ex.add_raw("A 2026-12-30 10:00\n第一条")
            self.assertEqual(ex.add_page(["A 2026-12-30 10:00\n第一条"]), 0)
            self.assertFalse(ex.is_finished())
            self.assertEqual(ex.add_page(["A 2026-12-30 10:00\n第一条"]), 0)
            self.assertTrue(ex.is_finished())

    def test_parse_clipboard(self):
        row = parse_clipboard("李四 2026-12-30 09:30\nhello world")
        self.assertEqual(row["sender"], "李四")
        self.assertEqual(row["text"], "hello world")
        row2 = parse_clipboard("只有正文没有头")
        self.assertEqual(row2["text"], "只有正文没有头")

    def test_dedup_key_stable(self):
        self.assertEqual(dedup_key("t", "s", "x" * 300), dedup_key("t", "s", "x" * 300))


class TestConfig(unittest.TestCase):
    def test_valid(self):
        cfg = Config(im1_group_name="群A", dingtalk_group="群B",
                     at_phones=["13800000000"], delay_min_ms=2000, delay_max_ms=3000)
        self.assertEqual(validate(cfg), [])

    def test_invalid(self):
        cfg = Config(at_phones=["abc"], search_date_from="2026/01/01",
                     delay_min_ms=5000, delay_max_ms=1000, batch_size=0)
        errs = validate(cfg)
        self.assertTrue(any("手机号" in e for e in errs))
        self.assertTrue(any("日期" in e for e in errs))
        self.assertTrue(any("延迟" in e for e in errs))
        self.assertTrue(any("batch_size" in e for e in errs))


class TestDwsCommand(unittest.TestCase):
    def test_primary_command_has_no_invented_at_flag(self):
        cmd = build_send_group_command("钉钉群", "hello")
        self.assertEqual(cmd, ["dws", "chat", "+send-to-group", "--group", "钉钉群",
                               "--content", "hello", "--yes", "--format", "json"])
        # 主命令默认不带任何 @ 参数
        self.assertNotIn("--at-users", cmd)
        self.assertNotIn("--at-user-ids", cmd)

    def test_resolve_phone_command(self):
        cmd = build_resolve_phone_command("13800000000")
        self.assertEqual(cmd, ["dws", "contact", "user", "search-mobile",
                               "--mobile", "13800000000", "--format", "json"])

    def test_parse_send_result(self):
        ok = parse_send_result(json.dumps({"sendStatus": "SUCCESS", "openTaskId": "t1",
                                          "openMessageId": "m1"}))
        self.assertTrue(ok["success"])
        self.assertEqual(ok["open_task_id"], "t1")
        bad = parse_send_result("not json")
        self.assertFalse(bad["success"])

    def test_parse_resolve_phone(self):
        self.assertEqual(parse_resolve_phone(json.dumps({"userId": "manager4220"})), "manager4220")
        self.assertEqual(parse_resolve_phone("[]"), "")


class TestSteps(unittest.TestCase):
    def test_valid_steps(self):
        steps = parse_steps([new_step("click", x=10, y=20), new_step("wait", wait_ms=500)])
        self.assertEqual(len(steps), 2)

    def test_invalid_step_rejected(self):
        with self.assertRaises(ValueError):
            parse_steps([{"type": "click", "x": 10}])  # 缺 y
        with self.assertRaises(ValueError):
            parse_steps([{"type": "teleport"}])

    def test_replay_mock_driver(self):
        driver = MockDriver()
        engine = ReplayEngine(driver)
        n = engine.run([new_step("click", x=1, y=2), new_step("type", text="hi"),
                        new_step("hotkey", keys=["ctrl", "c"]), new_step("wait", wait_ms=100)])
        self.assertEqual(n, 4)
        self.assertEqual(driver.actions[0], ("click", 1, 2))
        self.assertEqual(driver.actions[1], ("type", "hi"))


class TestResume(unittest.TestCase):
    def test_send_batch_skips_already_sent_and_dry_run(self):
        calls = []

        def fake_runner(cmd):
            calls.append(cmd)
            return 0, json.dumps({"sendStatus": "SUCCESS", "openTaskId": "t"}), ""

        sender = DwsSender(dry_run=False, delay_min_ms=0, delay_max_ms=0, runner=fake_runner)
        items = [{"key": "k1", "text": "a"}, {"key": "k2", "text": "b"}, {"key": "k3", "text": "c"}]
        stat = sender.send_batch("群", items, already_sent_keys={"k1"})
        self.assertEqual(stat["skipped"], 1)
        self.assertEqual(stat["ok"], 2)
        self.assertEqual(len(calls), 2)  # 只发了 k2/k3

    def test_dry_run_sends_nothing(self):
        calls = []

        def fake_runner(cmd):
            calls.append(cmd)
            return 0, "{}", ""

        sender = DwsSender(dry_run=True, delay_min_ms=0, delay_max_ms=0, runner=fake_runner)
        stat = sender.send_batch("群", [{"key": "k1", "text": "a"}])
        self.assertEqual(stat["ok"], 1)
        self.assertEqual(calls, [])


from install_check import (check_package_versions,  # noqa: E402
                           dws_version_from_output, is_same_version,
                           parse_requirements, parse_version, should_skip_dws)


class TestInstallCheck(unittest.TestCase):
    def test_parse_version(self):
        self.assertEqual(parse_version("dws version 1.0.74"), (1, 0, 74))
        self.assertEqual(parse_version("v4.10.0.84"), (4, 10, 0, 84))
        self.assertEqual(parse_version("1.0.74"), (1, 0, 74))
        self.assertEqual(parse_version("no version here"), ())
        self.assertEqual(parse_version(""), ())

    def test_is_same_version(self):
        self.assertTrue(is_same_version("1.0.74", "v1.0.74"))
        self.assertFalse(is_same_version("1.0.74", "1.0.73"))
        self.assertFalse(is_same_version("", "1.0.74"))
        self.assertFalse(is_same_version("unknown", "1.0.74"))

    def test_dws_version_from_output(self):
        self.assertEqual(dws_version_from_output("dws version 1.0.74"), "1.0.74")
        self.assertEqual(dws_version_from_output("1.0.74"), "1.0.74")
        self.assertEqual(dws_version_from_output(""), "")
        # 没有版本号就返回 ''，调用方按“不同版本，覆盖安装”处理
        self.assertEqual(dws_version_from_output("dws cli"), "")

    def test_should_skip_dws(self):
        self.assertTrue(should_skip_dws("1.0.74", "1.0.74"))
        self.assertTrue(should_skip_dws("v1.0.74", "1.0.74"))
        self.assertFalse(should_skip_dws("1.0.73", "1.0.74"))  # 不同版本：覆盖
        self.assertFalse(should_skip_dws("", "1.0.74"))        # 缺失：覆盖
        self.assertFalse(should_skip_dws("unknown", "1.0.74"))  # 解析不出：覆盖

    def test_check_package_versions_known_stdlib(self):
        # sys 是标准库模块，不是发行包，importlib.metadata 查不到 -> missing
        rows = check_package_versions({"sys": "3.12"})
        self.assertEqual(rows[0][3], "missing")
        # 一个肯定不存在的包
        rows = check_package_versions({"definitely-not-a-real-package-xyz": "1.0"})
        self.assertEqual(rows[0][3], "missing")
        # pip 本身通常已安装：要求版本就是已装版本时应为 ok
        import importlib.metadata as md
        pip_ver = md.version("pip")
        rows = check_package_versions({"pip": pip_ver})
        self.assertEqual(rows[0][3], "ok")
        self.assertEqual(rows[0][1], pip_ver)
        # 要求一个不存在的版本时应为 mismatch
        rows = check_package_versions({"pip": "0.0.0.0"})
        self.assertEqual(rows[0][3], "mismatch")

    def test_parse_requirements(self):
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
            f.write("# 注释\npyautogui==0.9.54; sys_platform == \"win32\"\n"
                    "pyperclip==1.11.0\n\n")
            path = f.name
        try:
            reqs = parse_requirements(path)
        finally:
            os.unlink(path)
        self.assertEqual(reqs, {"pyautogui": "0.9.54", "pyperclip": "1.11.0"})


class TestSmokeTest(unittest.TestCase):
    def test_page_boundary_counts_empty_pages(self):
        with tempfile.TemporaryDirectory() as d:
            ex = Extractor(os.path.join(d, "r.jsonl"))
            ex.add_raw("A 2026-12-30 10:00\nfirst")
            self.assertEqual(ex.note_page_boundary(), 1)
            self.assertFalse(ex.is_finished())
            ex.add_raw("A 2026-12-30 10:00\nfirst")  # duplicate
            self.assertEqual(ex.note_page_boundary(), 0)
            self.assertFalse(ex.is_finished())
            self.assertEqual(ex.note_page_boundary(), 0)
            self.assertTrue(ex.is_finished())

    def test_extra_args_placeholder(self):
        cmd = build_send_group_command("g", "hi", extra_args=["--at-users", "{user_ids}"])
        self.assertIn("{user_ids}", cmd)

    def test_data_dir_not_meipass(self):
        from storage import DATA_DIR
        self.assertNotIn("_MEIPASS", DATA_DIR)
    def test_smoke_test_exits_zero_without_gui(self):
        import subprocess
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        p = subprocess.run([sys.executable, os.path.join(root, "app.py"),
                            "--smoke-test"],
                           capture_output=True, text=True, timeout=60, cwd=root, env=env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("SMOKE-TEST OK", p.stdout)

    def test_help_exits_zero(self):
        import subprocess
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        p = subprocess.run([sys.executable, os.path.join(root, "app.py"), "--help"],
                           capture_output=True, text=True, timeout=60, cwd=root, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("--smoke-test", p.stdout)


class TestResolveDwsPath(unittest.TestCase):
    def test_first_existing_candidate_wins(self):
        from app import resolve_dws_path
        with tempfile.TemporaryDirectory() as d:
            fake = os.path.join(d, "dws.exe")
            with open(fake, "w") as f:
                f.write("fake")
            missing = os.path.join(d, "nope", "dws.exe")
            self.assertEqual(resolve_dws_path([missing, fake]), fake)

    def test_no_existing_candidate_falls_back_to_dws(self):
        from app import resolve_dws_path
        self.assertEqual(resolve_dws_path(["/nonexistent/a/dws.exe"]), "dws")
        self.assertEqual(resolve_dws_path([]), "dws")

    def test_default_runner_missing_dws_raises_oserror_naming_path(self):
        sender = DwsSender(dws_path="/nonexistent/dws-xyz", dry_run=False,
                           delay_min_ms=0, delay_max_ms=0)
        with self.assertRaises(OSError) as ctx:
            sender._default_runner(["/nonexistent/dws-xyz", "--version"])
        self.assertIn("/nonexistent/dws-xyz", str(ctx.exception))


class TestCorruptStartupFiles(unittest.TestCase):
    def test_corrupt_config_backed_up_and_default_returned(self):
        from app import load_config_safe
        with tempfile.TemporaryDirectory() as d:
            bad = os.path.join(d, "config.json")
            with open(bad, "w", encoding="utf-8") as f:
                f.write("{not valid json!!!")
            cfg, err = load_config_safe(bad)
            self.assertEqual(cfg.im1_group_name, "")
            self.assertTrue(os.path.exists(bad + ".bak"))
            self.assertIn(".bak", err)

    def test_corrupt_recording_backed_up_and_empty_returned(self):
        from app import load_recording_safe
        with tempfile.TemporaryDirectory() as d:
            bad = os.path.join(d, "recording.json")
            with open(bad, "w", encoding="utf-8") as f:
                f.write('{"steps": [{"type": "teleport"}]}')
            steps, err = load_recording_safe(bad)
            self.assertEqual(steps, [])
            self.assertTrue(os.path.exists(bad + ".bak"))
            self.assertIn(".bak", err)

    def test_valid_files_load_normally(self):
        from app import load_config_safe, load_recording_safe
        with tempfile.TemporaryDirectory() as d:
            cfg_path = os.path.join(d, "config.json")
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump({"im1_group_name": "群A", "dingtalk_group": "群B"}, f)
            cfg, err = load_config_safe(cfg_path)
            self.assertEqual(err, "")
            self.assertEqual(cfg.im1_group_name, "群A")


class TestVersionTokenVPreference(unittest.TestCase):
    def test_v_token_preferred_over_earlier_plain_number(self):
        # "release 2.0, dws v1.0.74" 应取 v 后面的 1.0.74，而不是 2.0；
        # 与 installer.iss 的 ExtractVersionToken 保持一致。
        self.assertEqual(dws_version_from_output("release 2.0, dws v1.0.74"), "1.0.74")
        self.assertEqual(parse_version("release 2.0, dws v1.0.74"), (1, 0, 74))

    def test_plain_version_still_works_without_v(self):
        self.assertEqual(dws_version_from_output("dws version 1.0.74"), "1.0.74")
        self.assertEqual(dws_version_from_output("1.0.74.0"), "1.0.74.0")


# ================= v0.2 新增测试 =================
from alerts import AlertsStore, plain_reason  # noqa: E402
from app import run_extract_cycle, run_practice_extract  # noqa: E402
from config import validate_im1  # noqa: E402
from extractor import format_summary, should_confirm_before_send, text_key  # noqa: E402
from history import HistoryStore  # noqa: E402
from practice import build_practice_steps, practice_sample_texts, split_practice_text  # noqa: E402
from recorder import (STEP_SPECS, build_step_from_form, clear_steps,  # noqa: E402
                      describe_step, parse_hotkey_text, scale_steps,
                      screen_mismatch_note)
from scheduler import (OVERFLOW_WARN_THRESHOLD, Scheduler,  # noqa: E402
                       compute_next_run, format_next_run_text,
                       should_confirm_before_send as sched_confirm)
from storage import read_jsonl  # noqa: E402


class TestStepForms(unittest.TestCase):
    def test_all_eight_types_have_format_and_example(self):
        self.assertEqual(len(STEP_SPECS), 8)
        for t in ("click", "click_image", "type", "hotkey", "wait", "scroll", "copy", "paste"):
            spec = STEP_SPECS[t]
            self.assertIn("format", spec)
            self.assertIn("example", spec)
            self.assertEqual(spec["example"]["type"], t)

    def test_hotkey_format_shows_only_hotkey(self):
        spec = STEP_SPECS["hotkey"]
        self.assertIn('"keys"', spec["format"])
        self.assertNotIn('"x"', spec["format"])
        self.assertEqual(spec["example"], {"type": "hotkey", "keys": ["ctrl", "c"]})

    def test_parse_hotkey_text(self):
        self.assertEqual(parse_hotkey_text("ctrl+c"), ["ctrl", "c"])
        self.assertEqual(parse_hotkey_text("Ctrl+V"), ["ctrl", "v"])
        self.assertEqual(parse_hotkey_text("alt+tab"), ["alt", "tab"])
        with self.assertRaises(ValueError):
            parse_hotkey_text("")
        with self.assertRaises(ValueError):
            parse_hotkey_text(" + ")

    def test_build_step_from_form(self):
        self.assertEqual(build_step_from_form("hotkey", {"keys": "ctrl+c"}),
                         {"type": "hotkey", "keys": ["ctrl", "c"]})
        self.assertEqual(build_step_from_form("click", {"x": "100", "y": "200"}),
                         {"type": "click", "x": 100, "y": 200})
        self.assertEqual(build_step_from_form("wait", {"wait_ms": "800"}),
                         {"type": "wait", "wait_ms": 800})
        self.assertEqual(build_step_from_form("copy", {}), {"type": "copy"})
        # 填错不入库：click 缺 y、wait 填的不是数字
        with self.assertRaises(ValueError):
            build_step_from_form("click", {"x": "100"})
        with self.assertRaises(ValueError):
            build_step_from_form("wait", {"wait_ms": "abc"})

    def test_describe_step_plain_language(self):
        self.assertEqual(describe_step({"type": "click", "x": 320, "y": 180}),
                         "点击了 (320, 180)")
        self.assertEqual(describe_step({"type": "hotkey", "keys": ["ctrl", "c"]}),
                         "按了 Ctrl+C")
        self.assertEqual(describe_step({"type": "type", "text": "张三"}),
                         "输入了“张三”")
        self.assertEqual(describe_step({"type": "wait", "wait_ms": 800}),
                         "等了 800 毫秒")
        # 清单里不出现原始字典
        self.assertNotIn("{", describe_step({"type": "click", "x": 1, "y": 2}))

    def test_clear_steps(self):
        self.assertEqual(clear_steps(), [])


class TestHistory(unittest.TestCase):
    def test_add_and_contains_by_key_and_text(self):
        with tempfile.TemporaryDirectory() as d:
            h = HistoryStore(os.path.join(d, "history.jsonl"))
            self.assertFalse(h.contains("k1", text_key("hello")))
            h.add("k1", text_key("hello"), sender="张三", sent_at="2026-12-30 10:00",
                  text_preview="hello")
            self.assertTrue(h.contains("k1", ""))
            # 正文相同即重复：key 不同但正文指纹相同也算命中
            self.assertTrue(h.contains("other-key", text_key("hello")))
            self.assertFalse(h.contains("other-key", text_key("different")))
            self.assertEqual(len(h), 1)

    def test_purge_by_retention_days(self):
        import datetime as dt
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "history.jsonl")
            now = dt.datetime(2026, 12, 30, 12, 0, 0)
            old = {"key": "k-old", "text_key": "t-old", "sender": "A",
                   "sent_at": "", "text": "old",
                   "first_seen_at": "2026-09-01 12:00:00",
                   "sent_at_dingtalk": "", "run_id": "r1"}
            new = dict(old, key="k-new", text_key="t-new", text="new",
                       first_seen_at="2026-12-29 12:00:00")
            with open(p, "w", encoding="utf-8") as f:
                f.write(json.dumps(old) + "\n" + json.dumps(new) + "\n")
            h = HistoryStore(p)
            self.assertEqual(h.purge(90, now=now), 1)  # 只删 90 天前的
            self.assertTrue(h.contains("k-new", ""))
            self.assertFalse(h.contains("k-old", ""))
            # 0 = 永久保留，什么也不删
            self.assertEqual(h.purge(0, now=now), 0)


class TestExtractorHistory(unittest.TestCase):
    def test_duplicate_against_all_history(self):
        with tempfile.TemporaryDirectory() as d:
            h = HistoryStore(os.path.join(d, "history.jsonl"))
            # 上一轮发过的写进历史库
            h.add("k-prev", text_key("你好"), sender="张三",
                  sent_at="2026-12-30 10:00", text_preview="你好")
            ex = Extractor(os.path.join(d, "results.jsonl"), history=h)
            # 本轮又搜到同样正文（时间都不同）：按简化规则判重复，丢弃不保存
            self.assertEqual(ex.add_raw_status("张三 2026-12-30 10:05\n你好"), "duplicate")
            self.assertEqual(ex.duplicate_count, 1)
            self.assertEqual(ex.new_count, 0)
            rp = os.path.join(d, "results.jsonl")
            self.assertFalse(os.path.exists(rp)
                             and open(rp, encoding="utf-8").read().strip())
            # 新正文正常入库并写入历史
            self.assertEqual(ex.add_raw_status("张三 2026-12-30 10:06\n新消息"), "new")
            self.assertTrue(h.contains("", text_key("新消息")))

    def test_practice_does_not_touch_history(self):
        with tempfile.TemporaryDirectory() as d:
            h = HistoryStore(os.path.join(d, "history.jsonl"))
            ex = Extractor(os.path.join(d, "results.jsonl"), history=h, source="practice")
            self.assertEqual(ex.add_raw_status("张三 2026-12-30 15:00\n练习消息一"), "new")
            self.assertEqual(len(h), 0)  # 练习数据不写历史库
            rows = open(os.path.join(d, "results.jsonl"), encoding="utf-8").read()
            self.assertIn('"practice"', rows)

    def test_summary_counts_add_up(self):
        s = format_summary(3, 2, 1, sent_ok=2, failed=0)
        self.assertIn("取到 3 条", s)
        self.assertIn("新内容 2 条", s)
        self.assertIn("重复 1 条已丢弃", s)
        # M=0 时写明未发送，不写“发送成功 0 条”的误导记录
        self.assertIn("未发送", format_summary(0, 0, 0))

    def test_over_50_warns(self):
        self.assertFalse(should_confirm_before_send(10))
        self.assertFalse(should_confirm_before_send(50))
        self.assertTrue(should_confirm_before_send(51))
        self.assertEqual(OVERFLOW_WARN_THRESHOLD, 50)
        self.assertTrue(sched_confirm(60))


class TestAlerts(unittest.TestCase):
    def test_add_resolve_and_purge(self):
        import datetime as dt
        with tempfile.TemporaryDirectory() as d:
            a = AlertsStore(os.path.join(d, "alerts.jsonl"))
            row = a.add("k1", sender="张三", sent_at="2026-12-30 15:28",
                        text="会议改到下午三点", reason="timeout", run_id="r1")
            self.assertEqual(a.unresolved_count(), 1)
            self.assertIn("没反应", row["reason"])  # 大白话翻译
            self.assertTrue(a.mark_resolved(row["alert_id"]))
            self.assertEqual(a.unresolved_count(), 0)
            self.assertEqual(a.mark_all_resolved(), 0)
            # 过期清理：把时间改旧再 purge
            rows = a.list_all()
            rows[0]["time"] = "2026-11-01 10:00:00"
            with open(os.path.join(d, "alerts.jsonl"), "w", encoding="utf-8") as f:
                for r in rows:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
            self.assertEqual(a.purge(30, now=dt.datetime(2026, 12, 30, 12, 0, 0)), 1)

    def test_plain_reason(self):
        self.assertIn("没登录", plain_reason("401 Unauthorized"))
        self.assertIn("找不到 dws", plain_reason("找不到 dws 可执行文件"))
        self.assertTrue(plain_reason(""))


class TestScheduler(unittest.TestCase):
    def test_compute_next_run(self):
        import datetime as dt
        base = dt.datetime(2026, 12, 30, 15, 30)
        self.assertEqual(compute_next_run(base, 5), dt.datetime(2026, 12, 30, 15, 35))
        self.assertIsNone(compute_next_run(base, 0))

    def test_due_and_no_overlap(self):
        import datetime as dt
        s = Scheduler(interval_minutes=5, running=True,
                      last_run=dt.datetime(2026, 12, 30, 15, 30))
        self.assertFalse(s.due(now=dt.datetime(2026, 12, 30, 15, 34)))
        self.assertTrue(s.due(now=dt.datetime(2026, 12, 30, 15, 35)))
        s.mark_run_started(now=dt.datetime(2026, 12, 30, 15, 35))
        self.assertFalse(s.due(now=dt.datetime(2026, 12, 30, 15, 40)))  # 上一轮未完成不重叠
        s.mark_run_finished()
        self.assertTrue(s.due(now=dt.datetime(2026, 12, 30, 15, 40)))

    def test_timer_auto_resume_state_persists_in_config(self):
        from config import Config, load_config, save_config
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "config.json")
            cfg = Config(timer_running=True, schedule_interval_minutes=5)
            save_config(cfg, p)
            loaded = load_config(p)
            self.assertTrue(loaded.timer_running)
            self.assertEqual(loaded.schedule_interval_minutes, 5)

    def test_next_run_text(self):
        import datetime as dt
        self.assertEqual(format_next_run_text(None), "已停止")
        t = format_next_run_text(dt.datetime(2026, 12, 30, 15, 35),
                                 now=dt.datetime(2026, 12, 30, 15, 31))
        self.assertIn("15:35", t)
        self.assertIn("4 分钟后", t)

    def test_config_validation_new_fields(self):
        cfg = Config(send_mode="auto", schedule_interval_minutes=5,
                     history_retention_days=90, alert_retention_days=30,
                     dingtalk_group="群B")
        self.assertEqual(validate(cfg), [])
        bad = Config(send_mode="sometimes", schedule_interval_minutes=2000,
                     history_retention_days=-1, dingtalk_group="群B")
        errs = validate(bad)
        self.assertTrue(any("发送方式" in e for e in errs))
        self.assertTrue(any("跑一次" in e for e in errs))
        self.assertTrue(any("历史记录" in e for e in errs))
        # IM1 字段留空不阻塞通用校验，正式提取前才校验
        self.assertEqual(len(validate_im1(Config())), 2)
        self.assertEqual(validate_im1(Config(im1_group_name="群A", search_person="张三")), [])


class TestPractice(unittest.TestCase):
    def test_practice_steps_and_split(self):
        steps = build_practice_steps()
        self.assertEqual(len(steps), 9)
        self.assertEqual(steps[0], {"type": "hotkey", "keys": ["win", "r"]})
        texts = practice_sample_texts()
        self.assertEqual(len(texts), 3)
        joined = "\n".join(texts)
        self.assertEqual(len(split_practice_text(joined)), 3)
        self.assertEqual(split_practice_text("只有一段没有头"), ["只有一段没有头"])
        self.assertEqual(split_practice_text(""), [])

    def test_practice_extract_end_to_end(self):
        with tempfile.TemporaryDirectory() as d:
            res = run_practice_extract(Config(), None, os.path.join(d, "results.jsonl"))
            self.assertEqual(res["fetched"], 3)
            self.assertEqual(res["new"], 3)
            rows = read_jsonl(os.path.join(d, "results.jsonl"))
            self.assertTrue(all(r.get("source") == "practice" for r in rows))


class TestRunCycle(unittest.TestCase):
    def test_extract_cycle_copies_each_item_and_dedups(self):
        from config import Config
        with tempfile.TemporaryDirectory() as d:
            driver = MockDriver()
            driver.clipboard_queue = [
                "张三 2026-12-30 10:00\n第一条",
                "张三 2026-12-30 10:01\n第二条",
                "张三 2026-12-30 10:01\n第二条",  # 重复
            ]
            steps = [{"type": "click", "x": 100, "y": 200},
                     {"type": "copy"},
                     {"type": "click", "x": 100, "y": 240},
                     {"type": "copy"},
                     {"type": "click", "x": 100, "y": 280},
                     {"type": "copy"}]
            res = run_extract_cycle(driver, steps, Config(), None,
                                    os.path.join(d, "results.jsonl"))
            self.assertIsNone(res["error"])
            self.assertEqual(res["fetched"], 3)
            self.assertEqual(res["new"], 2)
            self.assertEqual(res["duplicate"], 1)

    def test_anchor_not_found_stops_without_blind_click(self):
        from config import Config
        with tempfile.TemporaryDirectory() as d:
            driver = MockDriver()
            driver.anchor_pos = {}  # 锚点找不到
            steps = [{"type": "click_image", "image": "data/templates/list.png",
                      "x": 100, "y": 200},
                     {"type": "copy"}]
            res = run_extract_cycle(driver, steps, Config(), None,
                                    os.path.join(d, "results.jsonl"))
            self.assertEqual(res["error"], "anchor_not_found")
            # 没按旧坐标盲点：没有任何 click 动作
            self.assertEqual([a for a in driver.actions if a[0] == "click"], [])

    def test_anchor_found_relocates_each_run(self):
        from config import Config
        with tempfile.TemporaryDirectory() as d:
            driver = MockDriver()
            driver.anchor_pos = {"data/templates/list.png": (500, 300)}
            driver.clipboard_queue = ["张三 2026-12-30 10:00\n第一条"]
            steps = [{"type": "click_image", "image": "data/templates/list.png",
                      "x": 100, "y": 200},
                     {"type": "copy"}]
            res = run_extract_cycle(driver, steps, Config(), None,
                                    os.path.join(d, "results.jsonl"))
            self.assertIsNone(res["error"])
            self.assertEqual(res["new"], 1)

    def test_send_batch_failure_skips_and_continues(self):
        # 中间一条发送失败：跳过继续发下一条，不中断整批。
        from dws_sender import DwsSender
        calls = []

        def fake_runner(cmd):
            calls.append(cmd)
            content = cmd[cmd.index("--content") + 1]
            if content == "bad":
                return 1, "", "timeout"
            return 0, json.dumps({"sendStatus": "SUCCESS", "openTaskId": "t"}), ""

        sender = DwsSender(dry_run=False, delay_min_ms=0, delay_max_ms=0,
                           runner=fake_runner)
        items = [{"key": "k1", "text": "good1"}, {"key": "k2", "text": "bad"},
                 {"key": "k3", "text": "good2"}]
        stat = sender.send_batch("群", items)
        self.assertEqual(stat["ok"], 2)
        self.assertEqual(stat["failed"], 1)
        # 失败那条按 v0.1 规则重试 3 次，剩下两条各发 1 次，共 5 次调用
        self.assertEqual(len(calls), 5)
        bad_calls = [c for c in calls if c[c.index("--content") + 1] == "bad"]
        self.assertEqual(len(bad_calls), 3)
        failed = [e for e in stat["results"] if not e["result"].get("success")]
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]["key"], "k2")

    def test_screen_scale_and_mismatch_note(self):
        steps = [{"type": "click", "x": 100, "y": 200}]
        scaled = scale_steps(steps, {"width": 1920, "height": 1080, "scale": 1.0},
                             {"width": 1920, "height": 1080, "scale": 1.25})
        self.assertEqual(scaled[0]["x"], 125)
        self.assertEqual(scaled[0]["y"], 250)
        self.assertEqual(scale_steps(steps, {}, {"width": 1920, "height": 1080}), steps)
        note = screen_mismatch_note({"width": 1920, "height": 1080, "scale": 1.0},
                                    {"width": 1920, "height": 1080, "scale": 1.25})
        self.assertIn("125%", note)
        self.assertEqual(screen_mismatch_note({"width": 1920, "height": 1080, "scale": 1.0},
                                              {"width": 1920, "height": 1080, "scale": 1.0}), "")


if __name__ == "__main__":
    unittest.main()
