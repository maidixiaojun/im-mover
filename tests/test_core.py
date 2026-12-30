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
            self.assertTrue(ex.add_raw("张三 2026-12-30 10:01\n你好"))   # 时间不同=新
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


if __name__ == "__main__":
    unittest.main()
