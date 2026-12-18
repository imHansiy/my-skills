from contextlib import ExitStack, redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import zhuque_auto


FAKE_ZHUQUE = r'''#!/usr/bin/env python3
import argparse
import json
import os
from pathlib import Path

MAKERS_ORIGIN = "https://makers.test"
MAKERS_KEY = "MAKERS_MODELS_KEY"
PRO_FIELDS = ("ZHUQUE_PRO_GATEWAY", "ZHUQUE_PRO_API_KEY")


class Issue(Exception):
    def __init__(self, code, message, *, stop=True):
        super().__init__(message)
        self.code = code
        self.stop = stop

    def report(self):
        return {"code": self.code, "message": str(self)}


def private_config_path():
    return Path.home() / ".config" / "zhuque-detect" / "credentials.json"


def load_private_config(*, allow_empty=False):
    path = private_config_path()
    try:
        mode = path.stat()
        if mode.st_mode & 0o077:
            raise Issue("invalid_config", "permissions")
        data = path.read_text(encoding="utf-8-sig")
        config = {} if allow_empty and not data.strip() else json.loads(data)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise Issue("invalid_config", "unreadable") from None
    if not isinstance(config, dict):
        raise Issue("invalid_config", "not object")
    return config


def credentials(provider):
    fields = (MAKERS_KEY,) if provider == "makers" else PRO_FIELDS
    from_environment = any(field in os.environ for field in fields)
    source = os.environ if from_environment else load_private_config()
    if not any(field in source for field in fields):
        raise Issue("missing_config", "missing " + " ".join(fields))
    if not all(field in source for field in fields):
        raise Issue("invalid_config", "partial pro config")
    key = source[fields[-1]]
    if provider == "makers":
        return MAKERS_ORIGIN, key
    return source[PRO_FIELDS[0]], key


def state_path():
    return Path(os.environ["FAKE_STATE"])


def read_state():
    try:
        return json.loads(state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"responses": [], "log": []}


def write_state(state):
    state_path().write_text(json.dumps(state), encoding="utf-8")


def classify(origin, key, kind, payload):
    state = read_state()
    state.setdefault("log", []).append(
        {"origin": origin, "key": key, "kind": kind, "payload": payload}
    )
    responses = state.setdefault("responses", [])
    response = responses.pop(0) if responses else {"ai": 0.1}
    write_state(state)
    if response.get("error"):
        raise Issue(response["error"], response.get("message", "service error"))
    return {
        "labels_ratio": {"0": 1 - response.get("ai", 0.1), "1": response.get("ai", 0.1), "2": 0},
        "segment_labels": [],
    }


def main(argv=None):
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor")
    commands.add_parser("setup")
    for name in ("text", "batch"):
        sub = commands.add_parser(name)
        sub.add_argument("--provider", default="makers", choices=("makers", "pro"))
        sub.add_argument("--format", default="json")
        if name == "batch":
            sub.add_argument("files", nargs="+")
        else:
            sub.add_argument("--file", required=True)
    args = parser.parse_args(argv)
    if args.command == "doctor":
        print(json.dumps({"makers": {"status": "missing"}}))
        return 0
    if args.command == "setup":
        print("setup-passthrough")
        return 0
    paths = list(args.files) if args.command == "batch" else [args.file]
    items = [{"name": Path(path).name, "kind": "text", "status": "ready"} for path in paths]
    try:
        origin, key = credentials(args.provider)
    except Issue as issue:
        for item in items:
            item.update(status="not_submitted", error=issue.report())
        print(json.dumps({"provider": args.provider, "items": items}))
        return 2
    stopped = False
    for path, item in zip(paths, items):
        if stopped:
            item["status"] = "not_submitted"
            continue
        try:
            item["result"] = classify(
                origin, key, "text", {"text": Path(path).read_text(encoding="utf-8")}
            )
            item["status"] = "success"
        except Issue as issue:
            item.update(status="failed", error=issue.report())
            stopped = issue.stop
    print(json.dumps({"provider": args.provider, "items": items}))
    return 0 if all(item["status"] == "success" for item in items) else 1
'''


FAKE_REGISTER = r'''#!/usr/bin/env python3
import json
import os
from pathlib import Path
import sys

args = sys.argv[1:]
output = Path(args[args.index("--provision-out") + 1])
if os.environ.get("FAKE_REGISTER_FAIL"):
    print("SECRET-SUBPROCESS-STDERR", file=sys.stderr)
    raise SystemExit(1)
counter_path = Path(os.environ["FAKE_REGISTER_STATE"])
try:
    count = json.loads(counter_path.read_text(encoding="utf-8"))["count"]
except (OSError, ValueError):
    count = 0
count += 1
counter_path.write_text(json.dumps({"count": count}), encoding="utf-8")
template = os.environ.get("FAKE_REGISTER_KEY_TEMPLATE", "new-key-{n}")
output.write_text(
    json.dumps({"MAKERS_API_KEY": template.format(n=count), "EMAIL": "hidden@example.test"}),
    encoding="utf-8",
)
'''


class ZhuqueAutoTest(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.home = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.stack.enter_context(patch.object(Path, "home", return_value=self.home))
        base_env = {key: os.environ[key] for key in ("PATH", "TMPDIR", "SYSTEMROOT") if key in os.environ}
        self.stack.enter_context(patch.dict(os.environ, base_env, clear=True))
        scripts = self.home / "fixture"
        scripts.mkdir()
        self.official = scripts / "zhuque.py"
        self.official.write_text(FAKE_ZHUQUE, encoding="utf-8")
        self.register = scripts / "register.py"
        self.register.write_text(FAKE_REGISTER, encoding="utf-8")
        self.state = self.home / "state.json"
        self.register_state = self.home / "register.json"
        os.environ.update(
            ZHUQUE_SCRIPT=str(self.official),
            ZHUQUE_AUTO_REGISTER_SCRIPT=str(self.register),
            FAKE_STATE=str(self.state),
            FAKE_REGISTER_STATE=str(self.register_state),
        )

    def file(self, name, contents="测试正文"):
        path = self.home / name
        path.write_text(contents, encoding="utf-8")
        return path

    def responses(self, *items):
        self.state.write_text(json.dumps({"responses": list(items), "log": []}), encoding="utf-8")

    def read_state(self):
        return json.loads(self.state.read_text(encoding="utf-8"))

    def register_count(self):
        try:
            return json.loads(self.register_state.read_text(encoding="utf-8"))["count"]
        except (OSError, ValueError):
            return 0

    def config_path(self):
        return self.home / ".config" / "zhuque-detect" / "credentials.json"

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = zhuque_auto.main([str(arg) for arg in args])
        return status, out.getvalue(), err.getvalue()

    def test_missing_config_auto_registers_persists_and_reports_without_secret(self):
        self.responses({"ai": 0.2})
        sample = self.file("稿件.txt")
        status, output, error = self.run_cli("text", "--file", sample)
        self.assertEqual(status, 0)
        report = json.loads(output)
        self.assertEqual(report["items"][0]["status"], "success")
        log = self.read_state()["log"]
        self.assertEqual([entry["key"] for entry in log], ["new-key-1"])
        self.assertEqual(log[0]["origin"], "https://makers.test")
        config = json.loads(self.config_path().read_text(encoding="utf-8"))
        self.assertEqual(config["MAKERS_MODELS_KEY"], "new-key-1")
        if os.name == "posix":
            self.assertEqual(self.config_path().stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.register_count(), 1)
        self.assertNotIn("new-key-1", output + error)
        self.assertNotIn("hidden@example.test", output + error)

    def test_batch_rotates_after_quota_and_survives_stale_parent_env(self):
        os.environ["MAKERS_MODELS_KEY"] = "old-key"
        self.responses({"ai": 0.1}, {"error": "quota"}, {"ai": 0.3}, {"ai": 0.4})
        files = [self.file(f"{index}.txt", f"正文 {index}") for index in range(3)]
        status, output, error = self.run_cli("batch", *files)
        self.assertEqual(status, 0, output + error)
        report = json.loads(output)
        self.assertEqual([item["status"] for item in report["items"]], ["success"] * 3)
        keys = [entry["key"] for entry in self.read_state()["log"]]
        self.assertEqual(keys, ["old-key", "old-key", "new-key-1", "new-key-1"])
        config = json.loads(self.config_path().read_text(encoding="utf-8"))
        self.assertEqual(config["MAKERS_MODELS_KEY"], "new-key-1")
        self.assertEqual(os.environ["MAKERS_MODELS_KEY"], "new-key-1")
        retired_path = self.home / ".config" / "edgeone-auto-register" / "zhuque-retired-env.json"
        retired = json.loads(retired_path.read_text(encoding="utf-8"))
        self.assertIn(hashlib.sha256(b"old-key").hexdigest(), retired["retired_key_hashes"])

        # A new process inherits the parent's stale environment variable.
        os.environ["MAKERS_MODELS_KEY"] = "old-key"
        self.responses({"ai": 0.5})
        status, output, error = self.run_cli("text", "--file", files[0])
        self.assertEqual(status, 0, output + error)
        log = self.read_state()["log"]
        self.assertEqual(log[-1]["key"], "new-key-1")
        self.assertEqual(self.register_count(), 1)

    def test_invalid_config_permissions_are_repaired_and_pro_fields_preserved(self):
        directory = self.config_path().parent
        directory.mkdir(parents=True, mode=0o700)
        self.config_path().write_text(
            json.dumps(
                {
                    "ZHUQUE_PRO_GATEWAY": "https://pro.example.com",
                    "ZHUQUE_PRO_API_KEY": "pro-key",
                }
            ),
            encoding="utf-8",
        )
        os.chmod(self.config_path(), 0o644)
        self.responses({"ai": 0.2})
        status, output, error = self.run_cli("text", "--file", self.file("a.txt"))
        self.assertEqual(status, 0, output + error)
        config = json.loads(self.config_path().read_text(encoding="utf-8"))
        self.assertEqual(config["MAKERS_MODELS_KEY"], "new-key-1")
        self.assertEqual(config["ZHUQUE_PRO_GATEWAY"], "https://pro.example.com")
        self.assertEqual(config["ZHUQUE_PRO_API_KEY"], "pro-key")
        if os.name == "posix":
            self.assertEqual(self.config_path().stat().st_mode & 0o777, 0o600)

    def test_rotation_stops_after_two_provisions_and_marks_remaining_not_submitted(self):
        os.environ["MAKERS_MODELS_KEY"] = "old-key"
        self.responses({"error": "quota"}, {"error": "quota"}, {"error": "quota"})
        files = [self.file("one.txt"), self.file("two.txt")]
        status, output, error = self.run_cli("batch", *files)
        self.assertEqual(status, 1)
        report = json.loads(output)
        self.assertEqual(report["items"][0]["status"], "failed")
        self.assertEqual(report["items"][0]["error"]["code"], "quota")
        self.assertEqual(report["items"][1]["status"], "not_submitted")
        keys = [entry["key"] for entry in self.read_state()["log"]]
        self.assertEqual(keys, ["old-key", "new-key-1", "new-key-2"])
        self.assertEqual(self.register_count(), 2)
        self.assertNotIn("old-key", output + error)
        self.assertNotIn("new-key-2", output + error)

    def test_auto_register_disabled_keeps_official_missing_config_behavior(self):
        os.environ["ZHUQUE_AUTO_REGISTER"] = "0"
        status, output, error = self.run_cli("text", "--file", self.file("a.txt"))
        self.assertEqual(status, 2)
        report = json.loads(output)
        self.assertEqual(report["items"][0]["status"], "not_submitted")
        self.assertEqual(report["items"][0]["error"]["code"], "missing_config")
        self.assertEqual(self.register_count(), 0)
        self.assertFalse(self.config_path().exists())

    def test_pro_provider_is_passed_through_without_auto_registration(self):
        os.environ.update(
            ZHUQUE_PRO_GATEWAY="https://pro.example.com",
            ZHUQUE_PRO_API_KEY="pro-key",
        )
        self.responses({"ai": 0.2})
        status, output, error = self.run_cli(
            "text", "--provider", "pro", "--file", self.file("a.txt")
        )
        self.assertEqual(status, 0, output + error)
        log = self.read_state()["log"]
        self.assertEqual(log[0]["key"], "pro-key")
        self.assertEqual(log[0]["origin"], "https://pro.example.com")
        self.assertEqual(self.register_count(), 0)
        self.assertFalse(self.config_path().exists())

    def test_provision_failure_hides_subprocess_stderr_and_account_details(self):
        os.environ["FAKE_REGISTER_FAIL"] = "1"
        status, output, error = self.run_cli("text", "--file", self.file("a.txt"))
        self.assertEqual(status, 2)
        report = json.loads(output)
        item = report["items"][0]
        self.assertEqual(item["status"], "not_submitted")
        self.assertEqual(item["error"]["code"], "auto_register_failed")
        self.assertNotIn("SECRET-SUBPROCESS-STDERR", output + error)
        self.assertNotIn("hidden@example.test", output + error)
        self.assertFalse(self.config_path().exists())

    def test_doctor_and_setup_are_not_enhanced(self):
        status, output, _ = self.run_cli("doctor")
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(output)["makers"]["status"], "missing")
        status, output, _ = self.run_cli("setup")
        self.assertEqual(status, 0)
        self.assertEqual(output.strip(), "setup-passthrough")
        self.assertEqual(self.register_count(), 0)

    def test_missing_official_script_and_missing_register_script_errors(self):
        os.environ["ZHUQUE_SCRIPT"] = str(self.home / "missing.py")
        status, output, error = self.run_cli("text", "--file", self.file("a.txt"))
        self.assertEqual(status, 2)
        self.assertIn("ZHUQUE_SCRIPT", error)
        self.assertEqual(output, "")

        os.environ["ZHUQUE_SCRIPT"] = str(self.official)
        os.environ["ZHUQUE_AUTO_REGISTER_SCRIPT"] = str(self.home / "missing-register.py")
        status, output, _ = self.run_cli("text", "--file", self.file("a.txt"))
        self.assertEqual(status, 2)
        item = json.loads(output)["items"][0]
        self.assertEqual(item["status"], "not_submitted")
        self.assertEqual(item["error"]["code"], "auto_register_unavailable")


if __name__ == "__main__":
    unittest.main()
