#!/usr/bin/env python3
"""Transparent auto-key wrapper for the official zhuque-ai-detect-skill.

The official zhuque-ai-detect-skill stays unmodified and can be updated at any
time. This launcher loads its ``scripts/zhuque.py`` in-process, hooks the
Makers credential lookup and classifier calls, and provisions a fresh EdgeOne
account / Makers API key through ``edgeone-auto-register`` when configuration
is missing or the key fails with authentication / quota errors.

All arguments, output and exit statuses are those of the official script.
"""

from contextlib import suppress
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import subprocess

MAKERS_KEY = "MAKERS_MODELS_KEY"
DEFAULT_MAKERS_ORIGIN = "https://ai-gateway.edgeone.link"
ROTATABLE_ERRORS = {"authentication", "quota"}
CONFIG_ERRORS = {"missing_config", "invalid_config"}
MAX_AUTO_ROTATIONS = 2
REGISTER_TIMEOUT = 300
ZHUQUE_SCRIPT_ENVS = ("ZHUQUE_SCRIPT", "ZHUQUE_SCRIPT_PATH")
ZHUQUE_SKILL_DIR_ENV = "ZHUQUE_SKILL_DIR"
REGISTER_SCRIPT_ENVS = ("ZHUQUE_AUTO_REGISTER_SCRIPT", "EDGEONE_REGISTER_SCRIPT")
READ_ONLY = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)


def auto_register_enabled():
    return os.environ.get("ZHUQUE_AUTO_REGISTER", "").strip().lower() not in {
        "0", "false", "off", "no",
    }


def skill_roots():
    home = Path.home()
    return (
        home / ".claude" / "skills",
        home / ".agents" / "skills",
        home / ".cursor" / "skills",
        home / ".codex" / "skills",
        home / ".config" / "opencode" / "skills",
        home / ".local" / "share" / "opencode" / "skills",
    )


def find_register_script():
    override = next(
        (os.environ[name] for name in REGISTER_SCRIPT_ENVS if os.environ.get(name)),
        None,
    )
    candidates = []
    if override:
        candidates.append(Path(override).expanduser())
    else:
        script_dir = Path(__file__).resolve().parent
        candidates.append(script_dir / "register.py")
        candidates.append(
            script_dir.parent.parent / "edgeone-auto-register" / "scripts" / "register.py"
        )
        for root in skill_roots():
            candidates.append(root / "edgeone-auto-register" / "scripts" / "register.py")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def find_zhuque_script():
    override = next(
        (os.environ[name] for name in ZHUQUE_SCRIPT_ENVS if os.environ.get(name)),
        None,
    )
    candidates = []
    if override:
        candidates.append(Path(override).expanduser())
    else:
        skill_dir = os.environ.get(ZHUQUE_SKILL_DIR_ENV)
        if skill_dir:
            candidates.append(Path(skill_dir).expanduser() / "scripts" / "zhuque.py")
        script_dir = Path(__file__).resolve().parent
        skill_root = script_dir.parent.parent
        candidates.append(skill_root / "zhuque-ai-detect-skill" / "scripts" / "zhuque.py")
        for root in skill_roots():
            candidates.append(root / "zhuque-ai-detect-skill" / "scripts" / "zhuque.py")
        cwd = Path.cwd()
        candidates.extend(
            (
                cwd / "zhuque-ai-detect-skill" / "scripts" / "zhuque.py",
                cwd / "skills" / "zhuque-ai-detect-skill" / "scripts" / "zhuque.py",
                cwd / "scripts" / "zhuque.py",
            )
        )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def official_config_path(module):
    getter = getattr(module, "private_config_path", None)
    if callable(getter):
        try:
            return Path(getter())
        except (OSError, ValueError, TypeError):
            pass
    return Path.home() / ".config" / "zhuque-detect" / "credentials.json"


def load_config_for_update(module):
    """Read the official credentials file while tolerating broken/unsafe state."""
    loader = getattr(module, "load_private_config", None)
    if callable(loader):
        try:
            config = loader(allow_empty=True)
            if isinstance(config, dict):
                return dict(config)
        except Exception:
            pass
    path = official_config_path(module)
    try:
        fd = os.open(path, READ_ONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as handle:
            raw = handle.read(16 * 1024 + 1)
        if len(raw) > 16 * 1024 or not raw.strip():
            return {}
        config = json.loads(raw.decode("utf-8-sig"))
        return dict(config) if isinstance(config, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def save_private_config(module, config):
    path = official_config_path(module)
    temporary = None
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=".credentials-", delete=False,
        ) as handle:
            temporary = Path(handle.name)
            json.dump(config, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            with suppress(OSError):
                temporary.unlink(missing_ok=True)


def retired_env_path():
    return Path.home() / ".config" / "edgeone-auto-register" / "zhuque-retired-env.json"


def key_hash(key):
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def load_retired_env_hashes():
    path = retired_env_path()
    try:
        fd = os.open(path, READ_ONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as handle:
            raw = handle.read(64 * 1024 + 1)
        if len(raw) > 64 * 1024:
            return set()
        data = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return set()
    if not isinstance(data, dict):
        return set()
    values = data.get("retired_key_hashes", [])
    if not isinstance(values, list):
        return set()
    return {value for value in values if isinstance(value, str)}


def save_retired_env_hashes(hashes):
    path = retired_env_path()
    temporary = None
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=".retired-", delete=False,
        ) as handle:
            temporary = Path(handle.name)
            json.dump(
                {"retired_key_hashes": sorted(hashes)[-50:]},
                handle,
                ensure_ascii=False,
                indent=2,
            )
            handle.write("\n")
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    except OSError:
        pass
    finally:
        if temporary is not None:
            with suppress(OSError):
                temporary.unlink(missing_ok=True)


def drop_retired_env_key():
    """Let the official script read the rotated key after a parent env is stale."""
    if MAKERS_KEY not in os.environ:
        return
    if key_hash(os.environ[MAKERS_KEY]) in load_retired_env_hashes():
        del os.environ[MAKERS_KEY]


class AutoKeyRuntime:
    def __init__(self, module, *, register_script=None, max_rotations=MAX_AUTO_ROTATIONS):
        self.module = module
        self.origin = getattr(module, "MAKERS_ORIGIN", DEFAULT_MAKERS_ORIGIN)
        self.key = None
        self.rotations = 0
        self.max_rotations = max_rotations
        self.register_script = register_script

    def issue(self, code, message):
        issue_class = getattr(self.module, "Issue", None)
        if not isinstance(issue_class, type):
            raise RuntimeError(f"{code}: {message}")
        return issue_class(code, message)

    def provision(self):
        if not auto_register_enabled():
            raise self.issue("auto_register_disabled", "自动补号已通过 ZHUQUE_AUTO_REGISTER 关闭。")
        script = self.register_script or find_register_script()
        if script is None:
            raise self.issue(
                "auto_register_unavailable",
                "未找到 edgeone-auto-register 的 scripts/register.py。请安装完整的 "
                "edgeone-auto-register 技能，或设置 ZHUQUE_AUTO_REGISTER_SCRIPT 指向该脚本。",
            )
        fd, output_name = tempfile.mkstemp(prefix=".zhuque-provision-", suffix=".json")
        os.close(fd)
        output_path = Path(output_name)
        with suppress(OSError):
            os.chmod(output_path, 0o600)
        label = "auto-" + os.urandom(4).hex()
        command = [
            sys.executable,
            str(script),
            "--label", label,
            "--provision-out", str(output_path),
        ]
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=REGISTER_TIMEOUT,
                env=dict(os.environ),
            )
        except (OSError, subprocess.TimeoutExpired):
            with suppress(OSError):
                output_path.unlink(missing_ok=True)
            raise self.issue(
                "auto_register_failed",
                "自动注册 EdgeOne 新号失败：无法执行注册脚本或超时。",
            ) from None
        try:
            if completed.returncode != 0:
                raise self.issue(
                    "auto_register_failed",
                    "自动注册 EdgeOne 新号失败。请检查临时邮箱配置"
                    "（CFTEMP_BASE_URL / CFTEMP_ADMIN_AUTH）及 edgeone-auto-register 技能日志。",
                )
            try:
                data = json.loads(output_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raise self.issue("auto_register_failed", "自动注册脚本未返回有效的账号 JSON。") from None
            if not isinstance(data, dict):
                raise self.issue("auto_register_failed", "自动注册脚本返回的账号信息无效。")
            raw_key = data.get("MAKERS_API_KEY")
            if not isinstance(raw_key, str) or not re.fullmatch(r"[!-~]+", raw_key):
                raise self.issue("auto_register_failed", "自动注册脚本未返回有效的 Makers API Key。")
            key = raw_key
        finally:
            with suppress(OSError):
                output_path.unlink(missing_ok=True)

        old_env_key = os.environ.get(MAKERS_KEY)
        if old_env_key:
            hashes = load_retired_env_hashes()
            hashes.add(key_hash(old_env_key))
            save_retired_env_hashes(hashes)

        config = load_config_for_update(self.module)
        config[MAKERS_KEY] = key
        try:
            save_private_config(self.module, config)
        except OSError:
            raise self.issue(
                "auto_register_failed",
                "新 Makers API Key 已创建，但无法写入本机朱雀凭证配置。",
            ) from None
        if MAKERS_KEY in os.environ:
            os.environ[MAKERS_KEY] = key
        self.key = key
        self.origin = getattr(self.module, "MAKERS_ORIGIN", DEFAULT_MAKERS_ORIGIN)
        return self.origin, self.key


def install_hooks(module, runtime):
    original_credentials = getattr(module, "credentials", None)
    original_classify = getattr(module, "classify", None)
    if (
        not callable(original_credentials)
        or not callable(original_classify)
        or not isinstance(getattr(module, "Issue", None), type)
    ):
        return False

    def credentials(provider):
        try:
            origin, key = original_credentials(provider)
        except Exception as exc:
            code = getattr(exc, "code", None)
            if (
                provider == "makers"
                and runtime.rotations < runtime.max_rotations
                and code in CONFIG_ERRORS
            ):
                runtime.rotations += 1
                return runtime.provision()
            raise
        if provider == "makers":
            runtime.origin = origin
            runtime.key = key
        return origin, key

    def classify(origin, key, kind, payload):
        current_origin = runtime.origin or origin or DEFAULT_MAKERS_ORIGIN
        current_key = runtime.key or key
        while True:
            try:
                return original_classify(current_origin, current_key, kind, payload)
            except Exception as exc:
                code = getattr(exc, "code", None)
                if code not in ROTATABLE_ERRORS or runtime.rotations >= runtime.max_rotations:
                    raise
                runtime.rotations += 1
                current_origin, current_key = runtime.provision()

    module.credentials = credentials
    module.classify = classify
    return True


def load_official_module(path):
    name = f"_zhuque_official_{os.getpid()}_{id(path)}"
    spec = importlib.util.spec_from_file_location(name, str(path))
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def provider_for(argv):
    if argv and argv[0] == "image":
        return "pro"
    provider = "makers"
    for index, argument in enumerate(argv):
        if argument == "--provider" and index + 1 < len(argv):
            provider = argv[index + 1]
        elif argument.startswith("--provider="):
            provider = argument.split("=", 1)[1]
    return provider


def should_enhance(argv):
    if not argv or argv[0] not in {"text", "batch"}:
        return False
    if not auto_register_enabled():
        return False
    return provider_for(argv) == "makers"


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if auto_register_enabled():
        drop_retired_env_key()
    script = find_zhuque_script()
    if script is None:
        explicit = next(
            (os.environ[name] for name in ZHUQUE_SCRIPT_ENVS if os.environ.get(name)),
            None,
        )
        if explicit:
            message = f"ZHUQUE_SCRIPT 指向的官方朱雀脚本不存在：{explicit}"
        else:
            message = (
                "未找到官方 zhuque-ai-detect-skill 的 scripts/zhuque.py。"
                "请先安装官方 zhuque-ai-detect-skill（或更新它），"
                "也可以用 ZHUQUE_SCRIPT 指向该脚本的绝对路径。"
            )
        print(message, file=sys.stderr)
        return 2
    try:
        module = load_official_module(script)
    except (OSError, ImportError, SyntaxError) as error:
        print(f"无法加载官方朱雀脚本：{error}", file=sys.stderr)
        return 2
    if should_enhance(args):
        runtime = AutoKeyRuntime(module, register_script=find_register_script())
        install_hooks(module, runtime)
    official_main = getattr(module, "main", None)
    if not callable(official_main):
        print("官方朱雀脚本缺少 main()，无法运行。", file=sys.stderr)
        return 2
    result = official_main(args)
    return result if isinstance(result, int) else 0


if __name__ == "__main__":
    with suppress(Exception):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
