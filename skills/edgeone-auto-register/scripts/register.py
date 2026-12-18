#!/usr/bin/env python3
"""Register a Tencent EdgeOne (https://edgeone.ai/) account end to end.

The flow is reverse-engineered from edgeone.ai's Next.js register bundle
(checked 2026-12-18). It talks directly to the same JSON endpoints the page
uses; no browser is required for the email registration path.

WHAT THIS DOES
  1. Creates a disposable mailbox through the self-hosted Cloudflare Temp
     Email admin API (CFTEMP_BASE_URL / CFTEMP_ADMIN_AUTH in the project
     .env).
  2. Calls CheckAccountExists, then SendEmailVerifyCodeForSaaS.
  3. Polls the mailbox until the 6-digit code arrives.
  4. RSA-encrypts the password with the exact public key embedded in the
     site's JSEncrypt module (PKCS#1 v1.5, base64).
  5. Calls RegisterCloudForSaaSIntl, which returns Uin / Key (SaaS token) /
     Sid / ExpiredTime.
  6. Verifies the token with CheckTokenValid and saves the account to
     accounts/edgeone.json (branch-local credential record).
  7. Logs into console.tencentcloud.com with the SaaS token (jumplogin),
     activates EdgeOne Makers when needed, waits for the workspace zone and
     creates a Makers Models API key (gateway:CreateAigApiKey).
  8. Saves the Makers zone + API key into the same account record.

The whole pipeline is protocol-only: no browser, no CAPTCHA interaction.

OBSERVED DETAILS
  * Email verification codes are sent to the mailbox within a few seconds
    (sender: Tencent Cloud <cloud_noreply@tencent.com>, subject: "Verify Your
    Account", body: "Your verification code is 123456.").
  * The send-code action is called with CaptchaAppId=188965611 (the site's
    global TCaptcha app id). On 2026-12-18 the backend accepted empty
    Ticket/Random values; the CLI still exposes --captcha-ticket and
    --captcha-randstr in case that changes.
  * Registrations return a SaaS login token immediately; the web page then
    redirects through tencentcloud.com/account/login/saas/jumplogin.

USAGE
  python3 scripts/register.py --dry-run
  python3 scripts/register.py
  python3 scripts/register.py --prefix eoauto --label default
  python3 scripts/register.py --no-makers-key      # registration only
  python3 scripts/register.py --list
  python3 scripts/register.py --check

For machine integration (used by scripts/zhuque_auto.py and other skills), pass
--provision-out FILE to receive the new account fields including
MAKERS_API_KEY as 0600 JSON. Accounts default to user config when the skill is
installed outside the repo; override with --accounts-file or
EDGEONE_ACCOUNTS_FILE.

Stdlib only. Credentials load from environment variables or a nearby .env.
"""

from __future__ import annotations

import argparse
import base64
import datetime
import http.cookiejar
import json
import os
import re
import secrets
import string
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# --------------------------------------------------------------------------- #
# Constants (from edgeone.ai's web bundle)
# --------------------------------------------------------------------------- #

DEFAULT_API_BASE = "https://api.edgeone.ai"
REGISTER_PAGE = "https://edgeone.ai/register"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
CAPTCHA_APP_ID = "188965611"
CONSOLE_BASE = "https://console.tencentcloud.com"
MAKERS_PAGE_URL = CONSOLE_BASE + "/edgeone/makers"

# The public key from edgeone.ai's JSEncrypt wrapper (fixed in the bundle).
RSA_PUBLIC_KEY_PEM = (
    "-----BEGIN PUBLIC KEY-----\n"
    "MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQDmRjZFlLX9akll+2dCdtN5ehDxPvmWes3kchShI1FafeorF+LWm5oK2YJFTpzA9WO2Xod1Q1FUrt82bjfYRHDfoerJ6rjMtjgXnDAYsk6nbhefibbQzYzxNA62yc6TbpUvRi+SosLfGQifqwtu/6OBMokagLvbujKFpAfb9cfGewIDAQAB\n"
    "-----END PUBLIC KEY-----\n"
)

# Country options accepted by the international registration form (the live
# country list is fetched from tencentcloud.com and filters restricted
# regions, so only supported entries are listed here).
COUNTRIES = {
    "US": {"code": "1", "iso2": "US", "name": "United States"},
    "CA": {"code": "1", "iso2": "CA", "name": "Canada"},
    "GB": {"code": "44", "iso2": "GB", "name": "United Kingdom"},
    "DE": {"code": "49", "iso2": "DE", "name": "Germany"},
    "FR": {"code": "33", "iso2": "FR", "name": "France"},
    "SG": {"code": "65", "iso2": "SG", "name": "Singapore"},
    "JP": {"code": "81", "iso2": "JP", "name": "Japan"},
    "KR": {"code": "82", "iso2": "KR", "name": "South Korea"},
    "AU": {"code": "61", "iso2": "AU", "name": "Australia"},
    "IN": {"code": "91", "iso2": "IN", "name": "India"},
}

_PLACEHOLDERS = {
    "", "none", "null", "your_api_key", "your_key", "yourkey",
    "placeholder", "changeme", "xxx",
}

_DOTENV_CACHE: dict[str, str] | None = None


# --------------------------------------------------------------------------- #
# Errors
# --------------------------------------------------------------------------- #

class EdgeOneError(RuntimeError):
    """Generic failure in the EdgeOne registration flow."""


class EdgeOneApiError(EdgeOneError):
    """Non-zero `code` returned by an api.edgeone.ai action."""

    def __init__(self, action: str, code, message: str, response: dict | None = None):
        self.action = action
        self.code = code
        self.message = message
        self.response = response or {}
        super().__init__(f"{action}: {code}: {message}")


# --------------------------------------------------------------------------- #
# .env loading (same convention as the other workspace skills)
# --------------------------------------------------------------------------- #

def _parse_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[key] = value
    return values


def find_env_file() -> Path | None:
    override = os.environ.get("EDGEONE_ENV_FILE")
    if override:
        candidate = Path(override).expanduser()
        if candidate.is_file():
            return candidate
    for start in (Path.cwd().resolve(), Path(__file__).resolve().parent):
        for directory in (start, *start.parents):
            candidate = directory / ".env"
            if candidate.is_file():
                return candidate
    return None


def env(name: str, default: str | None = None) -> str | None:
    """Resolve a setting: real environment first, then the project .env."""
    value = os.environ.get(name)
    if value is not None and value.strip().lower() not in _PLACEHOLDERS:
        return value
    global _DOTENV_CACHE
    if _DOTENV_CACHE is None:
        env_file = find_env_file()
        _DOTENV_CACHE = _parse_dotenv(env_file) if env_file else {}
    value = _DOTENV_CACHE.get(name)
    if value is not None and value.strip().lower() not in _PLACEHOLDERS:
        return value
    return default


def env_required(name: str, hint: str) -> str:
    value = env(name)
    if value is None:
        location = find_env_file() or "<repo-root>/.env"
        raise EdgeOneError(f"{name} is not set. Add it to {location}. {hint}")
    return value


def default_accounts_file() -> Path:
    """Where account records live: repo checkout or the user's config dir."""
    override = env("EDGEONE_ACCOUNTS_FILE")
    if override:
        return Path(override).expanduser()
    script = Path(__file__).resolve()
    if len(script.parents) > 3:
        repo_root = script.parents[3]
        if (repo_root / ".git").exists() and (repo_root / "accounts").is_dir():
            return repo_root / "accounts" / "edgeone.json"
    config_home = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return config_home / "edgeone-auto-register" / "accounts.json"


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #

def http_json(method: str, url: str, headers: dict[str, str] | None = None,
              body: dict | None = None, timeout: int = 45) -> dict:
    request_headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        request_headers.update(headers)
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        request_headers.setdefault("Content-Type", "application/json")
    request = urllib.request.Request(url, data=data, method=method, headers=request_headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        raise EdgeOneError(f"HTTP {exc.code} {method} {url}: {raw[:400]}") from None
    except urllib.error.URLError as exc:
        raise EdgeOneError(f"Network error {method} {url}: {exc.reason}") from None
    if not raw.strip():
        return {}
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        raise EdgeOneError(f"Non-JSON response from {url}: {raw[:300]}") from None


# --------------------------------------------------------------------------- #
# RSA (the site encrypts passwords client-side with JSEncrypt)
# --------------------------------------------------------------------------- #

def _der_next(data: bytes, pos: int) -> tuple[int, bytes, int]:
    tag = data[pos]
    pos += 1
    length = data[pos]
    pos += 1
    if length & 0x80:
        count = length & 0x7F
        length = int.from_bytes(data[pos:pos + count], "big")
        pos += count
    return tag, data[pos:pos + length], pos + length


def parse_public_key(pem: str = RSA_PUBLIC_KEY_PEM) -> tuple[int, int]:
    body = "".join(line for line in pem.splitlines() if not line.startswith("-----"))
    der = base64.b64decode(body)
    tag, content, _ = _der_next(der, 0)
    if tag != 0x30:
        raise EdgeOneError("Unexpected public key encoding")
    _, _, pos = _der_next(content, 0)          # SubjectPublicKeyInfo.algorithm
    tag, bit_string, _ = _der_next(content, pos)
    if tag != 0x03 or not bit_string or bit_string[0] != 0:
        raise EdgeOneError("Unexpected public key BIT STRING")
    tag, sequence, _ = _der_next(bit_string[1:], 0)
    if tag != 0x30:
        raise EdgeOneError("Unexpected RSAPublicKey sequence")
    _, modulus_bytes, pos = _der_next(sequence, 0)
    _, exponent_bytes, _ = _der_next(sequence, pos)
    return int.from_bytes(modulus_bytes, "big"), int.from_bytes(exponent_bytes, "big")


def rsa_encrypt(plaintext: str, pem: str = RSA_PUBLIC_KEY_PEM) -> str:
    """PKCS#1 v1.5 (type 2) RSA encryption, matching JSEncrypt.encrypt()."""
    n, e = parse_public_key(pem)
    key_size = (n.bit_length() + 7) // 8
    message = plaintext.encode("utf-8")
    if len(message) > key_size - 11:
        raise EdgeOneError("Password is too long for the 1024-bit RSA key")
    pad_len = key_size - len(message) - 3
    padding = bytearray()
    while len(padding) < pad_len:
        byte = secrets.randbelow(255) + 1      # 0x01..0xff, never zero
        padding.append(byte)
    block = b"\x00\x02" + bytes(padding) + b"\x00" + message
    encrypted = pow(int.from_bytes(block, "big"), e, n)
    return base64.b64encode(encrypted.to_bytes(key_size, "big")).decode("ascii")


# --------------------------------------------------------------------------- #
# Password / country validation
# --------------------------------------------------------------------------- #

def password_problems(password: str) -> list[str]:
    problems = []
    if not 8 <= len(password) <= 20:
        problems.append("8-20 characters")
    if not re.search(r"\d", password):
        problems.append("at least one number")
    if not re.search(r"[A-Za-z]", password):
        problems.append("at least one letter")
    if not re.search(r"[^0-9A-Za-z\s]", password):
        problems.append("at least one special character")
    if re.search(r"\s", password):
        problems.append("no spaces")
    return problems


def generate_password() -> str:
    """16 characters, guaranteed to satisfy the form's password rules."""
    special = "!@#$%^&*"
    while True:
        chars = [
            secrets.choice(string.ascii_lowercase),
            secrets.choice(string.ascii_uppercase),
            secrets.choice(string.digits),
            secrets.choice(special),
        ]
        chars += [secrets.choice(string.ascii_letters + string.digits) for _ in range(12)]
        secrets.SystemRandom().shuffle(chars)
        candidate = "".join(chars)
        if not password_problems(candidate):
            return candidate


def resolve_country(value: str) -> dict[str, str]:
    key = (value or "").strip().upper()
    if key in COUNTRIES:
        return COUNTRIES[key]
    for country in COUNTRIES.values():
        if key == country["iso2"].upper() or key == country["name"].upper():
            return country
    choices = ", ".join(sorted(COUNTRIES))
    raise EdgeOneError(f"Unsupported country {value!r}. Choose one of: {choices}")


# --------------------------------------------------------------------------- #
# EdgeOne account API
# --------------------------------------------------------------------------- #

class EdgeOneClient:
    def __init__(self, base_url: str | None = None, user_agent: str = USER_AGENT):
        self.base_url = (base_url or env("EDGEONE_API_BASE", DEFAULT_API_BASE) or DEFAULT_API_BASE).rstrip("/")
        self.user_agent = user_agent

    def call(self, action: str, data: dict, *, service: str = "account",
             version: str = "2018-12-25", attest_action: str = "Default",
             timeout: int = 45) -> dict:
        payload = {
            "Action": action,
            "Service": service,
            "Version": version,
            "Region": "ap-singapore",
            "Data": data,
        }
        headers = {
            "Origin": "https://edgeone.ai",
            "Referer": REGISTER_PAGE,
            "EO-X-Attest-Action": attest_action,
            "User-Agent": self.user_agent,
        }
        response = http_json("POST", f"{self.base_url}/common/login",
                             headers=headers, body=payload, timeout=timeout)
        code = response.get("code")
        if code != 0:
            nested = ((response.get("data") or {}).get("Response") or {}).get("Error") or {}
            message = (
                response.get("message")
                or nested.get("Message")
                or response.get("msg")
                or json.dumps(response, ensure_ascii=False)[:300]
            )
            raise EdgeOneApiError(action, code, str(message), response)
        return (response.get("data") or {}).get("Response") or {}

    def account_exists(self, email: str) -> bool:
        response = self.call(
            "CheckAccountExists",
            {"Account": email, "Type": "mail", "Platform": "intlSaaSTrtc"},
        )
        return bool(response.get("Exist"))

    def send_email_code(self, email: str, *, captcha_ticket: str = "",
                        captcha_randstr: str = "",
                        captcha_appid: str = CAPTCHA_APP_ID) -> dict:
        return self.call(
            "SendEmailVerifyCodeForSaaS",
            {
                "Email": email,
                "UserIP": "127.0.0.1",
                "Lang": "en",
                "CaptchaAppId": captcha_appid,
                "Ticket": captcha_ticket,
                "Random": captcha_randstr,
            },
        )

    def register(self, email: str, password: str, verify_code: str, *,
                 country: dict[str, str], full_name: str | None = None) -> dict:
        data = {
            "ClientUA": self.user_agent,
            "Platform": "intlSaaSTrtc",
            "RegisterType": "mail",
            "Lang": "en",
            "Area": 2,
            "ChannelType": "register",
            "ChannelId": "",
            "Time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "UserType": 1,
            "Email": email,
            "Password": rsa_encrypt(password),
            "EmailVerifyCode": verify_code,
            "FullName": full_name or email,
            "CompanyName": "",
            "TradeName": "kghy_09",
            "TradeOne": "kghy_09",
            "TradeTwo": "kghy_0910",
            "CountryCode": country["code"],
            "CountryName": country["iso2"],
            "CountryFullName": country["name"],
            # The page capitalises keys first and sets `token` afterwards, so
            # this field stays lowercase (verified against the live API).
            "token": "",
            "marketingStatus": 0,
            "station": "edgeone",
        }
        return self.call(
            "RegisterCloudForSaaSIntl",
            data,
            attest_action="RegisterCloudForSaaSIntl",
            timeout=60,
        )

    def token_valid(self, token: str, uin: str | int, owner_uin: str | int | None = None) -> bool:
        data = {
            "SaaSToken": token,
            "Platform": "intlSaaSTrtc",
            "TokenUin": int(uin),
            "TokenOwnerUin": int(owner_uin if owner_uin not in (None, "") else uin),
            "ClientUA": self.user_agent,
        }
        try:
            self.call("CheckTokenValid", data, service="cam", version="2019-01-16")
            return True
        except EdgeOneApiError as exc:
            code = str(exc.code)
            if code.startswith("ResourceUnavailable") or code.startswith("AuthFailure"):
                return False
            raise


# --------------------------------------------------------------------------- #
# Tencent Cloud console session (Makers activation + Models API key)
# --------------------------------------------------------------------------- #

def acsrf_token(session_key: str) -> str:
    """Reproduce the console's getACSRFToken() over the `skey` cookie."""
    if not session_key:
        return ""
    value = 5381
    for char in session_key:
        value += (value << 5) + ord(char)
    return str(2147483647 & value)


class ConsoleSession:
    """Cookie session on console.tencentcloud.com built from a SaaS token.

    The console SPA signs each /cgi/capi request with uin, ownerUin, t and
    csrfCode (= getACSRFToken() over the `skey` cookie). Replaying those calls
    lets us activate EdgeOne Makers and create a Models API key without a
    browser.
    """

    def __init__(self, uin: str, saas_token: str, saas_sid: str,
                 owner_uin: str | None = None, *, user_agent: str = USER_AGENT,
                 base_url: str = CONSOLE_BASE):
        self.uin = str(uin)
        self.owner_uin = str(owner_uin or uin)
        self.saas_token = saas_token
        self.saas_sid = saas_sid
        self.user_agent = user_agent
        self.base_url = base_url.rstrip("/")
        self.cookies = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cookies))
        self.csrf = ""

    def cookie(self, name: str) -> str:
        for cookie in self.cookies:
            if cookie.name == name:
                return cookie.value
        return ""

    def login(self) -> None:
        params = {
            "platform": "intlSaaSTrtc",
            "s_url": MAKERS_PAGE_URL,
            "clientUA": self.user_agent,
            "SaaSToken": self.saas_token,
            "uin": self.uin,
            "sid": self.saas_sid,
            "ownerUin": self.owner_uin,
        }
        url = ("https://www.tencentcloud.com/account/login/saas/jumplogin?"
               + urllib.parse.urlencode(params))
        request = urllib.request.Request(url, headers={"User-Agent": self.user_agent})
        try:
            with self.opener.open(request, timeout=45) as response:
                response.read(1024)
        except urllib.error.HTTPError as exc:
            raise EdgeOneError(f"Console login failed: HTTP {exc.code}") from None
        except urllib.error.URLError as exc:
            raise EdgeOneError(f"Console login failed: {exc.reason}") from None
        skey = self.cookie("skey")
        if not skey:
            raise EdgeOneError("Console login did not set the skey cookie (SaaS token rejected?)")
        self.csrf = acsrf_token(skey)
        cookie_uin = re.sub(r"\D", "", self.cookie("uin"))
        if cookie_uin:
            self.uin = cookie_uin
        cookie_owner = re.sub(r"\D", "", self.cookie("ownerUin"))
        if cookie_owner:
            self.owner_uin = cookie_owner

    def _capi(self, cmd: str, data: dict, *, service_type: str = "teo",
              region_id: int = 9) -> dict:
        query = urllib.parse.urlencode({
            "cmd": cmd,
            "action": "delegate",
            "serviceType": service_type,
            "secure": 1,
            "version": 3,
            "dictId": 2841,
            "withLanguage": 1,
            "sts": 1,
            "t": int(time.time() * 1000),
            "uin": self.uin,
            "ownerUin": self.owner_uin,
            "csrfCode": self.csrf,
        })
        body = {"regionId": region_id, "serviceType": service_type, "cmd": cmd, "data": data}
        request = urllib.request.Request(
            f"{self.base_url}/cgi/capi?{query}",
            data=json.dumps(body).encode("utf-8"),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Origin": self.base_url,
                "Referer": MAKERS_PAGE_URL,
                "User-Agent": self.user_agent,
                "x-requested-with": "XMLHttpRequest",
            },
        )
        try:
            with self.opener.open(request, timeout=45) as response:
                raw = response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            raise EdgeOneError(f"Console API {cmd} failed: HTTP {exc.code}: {raw[:300]}") from None
        except urllib.error.URLError as exc:
            raise EdgeOneError(f"Console API {cmd} failed: {exc.reason}") from None
        try:
            outer = json.loads(raw)
        except json.JSONDecodeError:
            raise EdgeOneError(f"Console API {cmd} returned non-JSON: {raw[:300]}") from None
        if outer.get("code") not in (0, "0", None):
            raise EdgeOneError(f"Console API {cmd} error: {outer.get('message') or outer.get('code')}")
        wrapper = outer.get("data") if isinstance(outer.get("data"), dict) else {}
        if wrapper.get("code") not in (0, "0", None) or wrapper.get("cgwerrorCode") not in (0, None):
            raise EdgeOneError(
                f"Console API {cmd} error: "
                f"{wrapper.get('message') or wrapper.get('code') or wrapper.get('cgwerrorCode')}"
            )
        inner = wrapper.get("data") if isinstance(wrapper.get("data"), dict) else {}
        response_obj = inner.get("Response") if isinstance(inner.get("Response"), dict) else {}
        error = response_obj.get("Error")
        if isinstance(error, dict):
            raise EdgeOneError(
                f"Console API {cmd} error: {error.get('Code', '')}: {error.get('Message', '')}"
            )
        return response_obj

    @staticmethod
    def _parse_result(response: dict) -> dict:
        result = response.get("Result")
        if isinstance(result, str) and result.strip():
            try:
                parsed = json.loads(result)
            except json.JSONDecodeError:
                return {"raw": result}
            return parsed if isinstance(parsed, dict) else {"value": parsed}
        return {}

    def _resource_data(self, interface: str, payload: dict | None,
                       zone_id: str | None, region: str) -> dict:
        data = {
            "Version": "2022-09-01",
            "Region": region,
            "Interface": interface,
            "Payload": json.dumps(payload or {}, separators=(",", ":")),
        }
        if zone_id:
            data["ZoneId"] = zone_id
        return data

    def describe_open_edge(self, interface: str, payload: dict | None = None,
                           zone_id: str | None = None, *, region: str = "ap-singapore") -> dict:
        return self._capi("DescribeOpenEdgeResources",
                          self._resource_data(interface, payload, zone_id, region))

    def modify_open_edge(self, interface: str, payload: dict | None = None,
                         zone_id: str | None = None, *, region: str = "ap-singapore") -> dict:
        return self._capi("ModifyOpenEdgeResources",
                          self._resource_data(interface, payload, zone_id, region))

    def describe_pages(self, interface: str, payload: dict | None = None,
                       zone_id: str | None = None, *, region: str = "ap-singapore") -> dict:
        return self._capi("DescribePagesResources",
                          self._resource_data(interface, payload, zone_id, region))

    def create_pages(self, interface: str, payload: dict | None = None,
                     zone_id: str | None = None, *, region: str = "ap-singapore") -> dict:
        return self._capi("CreatePagesResources",
                          self._resource_data(interface, payload, zone_id, region))

    def makers_service(self) -> dict:
        return self._parse_result(self.describe_open_edge("pages:DescribePagesService"))

    def activate_makers(self) -> dict:
        return self.modify_open_edge("pages:OpenPagesService")

    def wait_for_makers(self, timeout: int = 120, interval: int = 3) -> dict:
        deadline = time.time() + timeout
        last: dict = {}
        while time.time() < deadline:
            last = self.makers_service()
            if last.get("ZoneId") and str(last.get("ZoneStatus", "")).lower() in ("success", "normal"):
                return last
            time.sleep(interval)
        raise EdgeOneError(
            f"EdgeOne Makers workspace did not become ready within {timeout}s: {last}"
        )

    def list_api_keys(self, zone_id: str) -> list[dict]:
        response = self.describe_pages(
            "gateway:DescribeAigApiKeys", {"Limit": 50, "Offset": 0}, zone_id
        )
        result = self._parse_result(response)
        keys = result.get("ApiKeys")
        return keys if isinstance(keys, list) else []

    def create_api_key(self, zone_id: str, name: str) -> dict:
        response = self.create_pages(
            "gateway:CreateAigApiKey",
            {"Name": name, "ExpiredAt": None},
            zone_id,
        )
        result = self._parse_result(response)
        if not result.get("ApiKey") or not result.get("Id"):
            raise EdgeOneError(
                f"Unexpected CreateAigApiKey response: {json.dumps(result)[:300]}"
            )
        return result


# --------------------------------------------------------------------------- #
# Cloudflare Temp Email mailbox (admin API, no captcha)
# --------------------------------------------------------------------------- #

class CftempMailbox:
    def __init__(self, base_url: str, admin_auth: str, site_password: str = ""):
        self.base_url = base_url.rstrip("/")
        self.admin_auth = admin_auth
        self.site_password = site_password

    @classmethod
    def from_env(cls) -> "CftempMailbox":
        return cls(
            env_required("CFTEMP_BASE_URL", "e.g. https://mail.example.com"),
            env_required("CFTEMP_ADMIN_AUTH", "Admin password for the cloudflare_temp_email deployment"),
            env("CFTEMP_SITE_PASSWORD", "") or "",
        )

    def _admin_headers(self) -> dict[str, str]:
        headers = {"x-admin-auth": self.admin_auth}
        if self.site_password:
            headers["x-custom-auth"] = self.site_password
        return headers

    def _jwt_headers(self, jwt: str) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {jwt}"}
        if self.site_password:
            headers["x-custom-auth"] = self.site_password
        return headers

    @staticmethod
    def sanitize_name(name: str) -> str:
        return re.sub(r"[^a-z0-9]", "", name.strip().lower())

    def admin_list(self, limit: int = 1, offset: int = 0) -> list[dict]:
        result = http_json(
            "GET",
            f"{self.base_url}/admin/address?limit={limit}&offset={offset}",
            headers=self._admin_headers(),
            timeout=30,
        )
        data = result.get("data") or result
        if isinstance(data, dict):
            return data.get("results") or []
        return data or []

    def create_address(self, prefix: str | None = None) -> dict:
        base = self.sanitize_name(prefix or "") or "eo"
        suffix = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(6))
        name = f"{base}{suffix}"
        result = http_json(
            "POST",
            f"{self.base_url}/admin/new_address",
            headers=self._admin_headers(),
            body={"name": name, "enablePrefix": False},
            timeout=30,
        )
        address = result.get("address")
        jwt = result.get("jwt")
        if not address or not jwt:
            raise EdgeOneError(f"cftemp did not return an address/JWT: {json.dumps(result)[:300]}")
        return {
            "provider": "cftemp",
            "address": address,
            "jwt": jwt,
            "address_id": result.get("address_id"),
            "requested_name": prefix,
            "effective_name": name,
        }

    def list_messages(self, mailbox: dict) -> list[dict]:
        result = http_json(
            "GET",
            f"{self.base_url}/api/parsed_mails?limit=50&offset=0",
            headers=self._jwt_headers(mailbox["jwt"]),
            timeout=30,
        )
        return result.get("results") or []


# --------------------------------------------------------------------------- #
# Verification-code extraction / polling
# --------------------------------------------------------------------------- #

_CODE_PATTERNS = (
    re.compile(r"verification\s+code\s+is\s*[:：]?\s*(\d{4,8})", re.I),
    re.compile(r"(?:verification\s+code|one[-\s]?time\s+code|验证码|校验码)"
               r"[^0-9]{0,30}(\d{4,8})", re.I),
)


def extract_verification_code(blob: str) -> str | None:
    text = re.sub(r"<(style|script)[^>]*>.*?</\1>", " ", blob, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    for pattern in _CODE_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group(1)
    # Tencent Cloud's mail always uses a standalone 6-digit code.
    match = re.search(r"(?<!\d)(\d{6})(?!\d)", text)
    return match.group(1) if match else None


def wait_for_code(mailbox_api: CftempMailbox, mailbox: dict, *,
                  timeout: int, interval: int) -> tuple[str, dict]:
    deadline = time.time() + timeout
    last_error: str | None = None
    while time.time() < deadline:
        try:
            messages = mailbox_api.list_messages(mailbox)
            last_error = None
        except EdgeOneError as exc:
            messages = []
            last_error = str(exc)
        messages = sorted(messages, key=lambda item: item.get("id") or 0, reverse=True)
        for message in messages:
            blob = "\n".join(str(message.get(key) or "")
                             for key in ("subject", "text", "html", "content"))
            code = extract_verification_code(blob)
            if code:
                return code, message
        time.sleep(interval)
    detail = f" Last mailbox error: {last_error}" if last_error else ""
    raise EdgeOneError(
        f"No verification code arrived within {timeout}s for {mailbox['address']}.{detail}"
    )


# --------------------------------------------------------------------------- #
# Account storage (accounts/edgeone.json, branch-local)
# --------------------------------------------------------------------------- #

def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec="seconds")


def current_branch() -> str:
    try:
        branch = subprocess.check_output(
            ["git", "-C", str(REPO_ROOT), "rev-parse", "--abbrev-ref", "HEAD"],
            stderr=subprocess.DEVNULL, text=True, timeout=5,
        ).strip()
        return branch or "unknown"
    except Exception:
        return "feat/edgeone-auto-register"


def load_accounts(path: Path) -> dict:
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise EdgeOneError(f"{path} is not valid JSON: {exc}") from None
        if not isinstance(data, dict):
            raise EdgeOneError(f"{path} must contain a JSON object")
    else:
        data = {}
    data.setdefault("branch", current_branch())
    data.setdefault("updated_at", now_iso())
    services = data.setdefault("services", {})
    service = services.setdefault("edgeone", {})
    service.setdefault("accounts", [])
    return data


def write_private_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def save_accounts(path: Path, data: dict) -> None:
    data["updated_at"] = now_iso()
    write_private_json(path, data)


def pick_label(accounts: list[dict], requested: str | None) -> str:
    labels = {account.get("label") for account in accounts}
    if requested:
        if requested in labels:
            raise EdgeOneError(f"Account label {requested!r} already exists; pick a new one")
        return requested
    if "default" not in labels:
        return "default"
    index = 2
    while f"_{index}" in labels:
        index += 1
    return f"_{index}"


def upsert_account(data: dict, label: str, fields: dict) -> None:
    accounts = data["services"]["edgeone"]["accounts"]
    for account in accounts:
        if account.get("label") == label:
            account["fields"] = fields
            return
    accounts.append({"label": label, "fields": fields})


def account_fields(result: dict, email: str, password: str, mailbox: dict) -> dict:
    expired_raw = result.get("ExpiredTime")
    expired_at = ""
    if expired_raw:
        try:
            expired_at = datetime.datetime.fromtimestamp(
                int(expired_raw), datetime.timezone.utc
            ).astimezone().isoformat(timespec="seconds")
        except (TypeError, ValueError):
            expired_at = str(expired_raw)
    uin = str(result.get("Uin", ""))
    return {
        "EMAIL": email,
        "PASSWORD": password,
        "UIN": uin,
        "SAAS_OWNER_UIN": uin,
        "SAAS_TOKEN": result.get("Key", ""),
        "SAAS_SID": result.get("Sid", ""),
        "EXPIRED_AT": expired_at,
        "MAIL_PROVIDER": mailbox.get("provider", "cftemp"),
        "STATUS": "unverified",
        "CREATED_AT": now_iso(),
    }


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #

def cmd_dry_run(_args: argparse.Namespace) -> int:
    print("--- EdgeOne registration dry run ---")
    ok = True

    try:
        modulus, exponent = parse_public_key()
        print(f"[OK] RSA key      : {modulus.bit_length()}-bit, e={exponent}")
    except EdgeOneError as exc:
        ok = False
        print(f"[FAIL] RSA key    : {exc}")

    client = EdgeOneClient()
    try:
        probe_email = f"dryrun{secrets.token_hex(4)}@example.invalid"
        exists = client.account_exists(probe_email)
        print(f"[OK] EdgeOne API  : reachable ({client.base_url}, Exist={exists})")
    except EdgeOneError as exc:
        ok = False
        print(f"[FAIL] EdgeOne API: {exc}")

    try:
        mailbox_api = CftempMailbox.from_env()
        mailbox_api.admin_list(limit=1)
        print(f"[OK] Mailbox API  : {mailbox_api.base_url} (admin auth accepted)")
    except EdgeOneError as exc:
        ok = False
        print(f"[FAIL] Mailbox API: {exc}")

    print("Dry run " + ("passed." if ok else "failed."))
    return 0 if ok else 1


def cmd_register(args: argparse.Namespace) -> int:
    if args.provision_out and args.no_makers_key:
        raise EdgeOneError("--provision-out requires the Makers API key flow (remove --no-makers-key)")
    if args.password:
        problems = password_problems(args.password)
        if problems:
            raise EdgeOneError("Password does not meet EdgeOne rules: " + ", ".join(problems))
        password = args.password
    else:
        password = generate_password()

    country = resolve_country(args.country)
    client = EdgeOneClient()
    mailbox_api = CftempMailbox.from_env()

    print("[1/8] Creating disposable mailbox ...")
    mailbox = mailbox_api.create_address(args.prefix)
    email = mailbox["address"]
    print(f"      mailbox: {email}")

    print("[2/8] Checking email availability + requesting verification code ...")
    if client.account_exists(email):
        raise EdgeOneError(f"{email} is already registered on EdgeOne")
    client.send_email_code(
        email,
        captcha_ticket=args.captcha_ticket,
        captcha_randstr=args.captcha_randstr,
    )

    print(f"[3/8] Waiting up to {args.timeout}s for the email code ...")
    code, _message = wait_for_code(
        mailbox_api, mailbox, timeout=args.timeout, interval=args.poll_interval
    )

    print("[4/8] Submitting registration ...")
    result = client.register(email, password, code, country=country)
    uin = str(result.get("Uin", ""))
    if not result.get("Key") or not uin:
        raise EdgeOneError(f"Unexpected registration response: {json.dumps(result)[:300]}")
    print(f"      account created: uin={uin}, expires={result.get('ExpiredTime')}")

    data = load_accounts(args.accounts_file)
    accounts = data["services"]["edgeone"]["accounts"]
    label = pick_label(accounts, args.label)
    fields = account_fields(result, email, password, mailbox)
    upsert_account(data, label, fields)
    save_accounts(args.accounts_file, data)
    print(f"[5/8] Saved account label={label!r} to {args.accounts_file}")

    print("[6/8] Verifying SaaS token ...")
    try:
        valid = client.token_valid(result["Key"], uin)
        fields["STATUS"] = "active" if valid else "expired"
        upsert_account(data, label, fields)
        save_accounts(args.accounts_file, data)
        print(f"      token is {'valid' if valid else 'expired'}")
    except EdgeOneError as exc:
        print(f"      warning: token check failed ({exc}); credentials are saved as 'unverified'")
        valid = None

    makers_ok = True
    makers_zone = ""
    makers_key_prefix = ""
    if args.no_makers_key:
        print("[7/8] Skipping EdgeOne Makers activation + API key (--no-makers-key)")
    else:
        print("[7/8] Logging in to console and preparing EdgeOne Makers ...")
        try:
            console = ConsoleSession(
                uin=uin,
                saas_token=result["Key"],
                saas_sid=str(result.get("Sid", "")),
                owner_uin=uin,
            )
            console.login()
            service = console.makers_service()
            zone_id = str(service.get("ZoneId") or "")
            zone_name = str(service.get("ZoneName") or "")
            if not zone_id:
                print("      activating EdgeOne Makers (pages:OpenPagesService) ...")
                console.activate_makers()
                service = console.wait_for_makers(
                    timeout=args.makers_timeout, interval=args.poll_interval
                )
                zone_id = str(service.get("ZoneId") or "")
                zone_name = str(service.get("ZoneName") or "")
            if args.makers_zone and args.makers_zone != zone_id:
                raise EdgeOneError(
                    f"Requested Makers zone {args.makers_zone} is not accessible from this "
                    f"account (workspace zone is {zone_id or 'none'})"
                )
            if not zone_id:
                raise EdgeOneError("Makers service is active but no workspace zone was returned")
            makers_zone = zone_id
            print(f"      workspace: {zone_name or '-'} ({zone_id})")

            print(f"[8/8] Creating Makers Models API key name={args.makers_key_name!r} ...")
            key = console.create_api_key(zone_id, args.makers_key_name)
            fields.update({
                "MAKERS_ZONE_ID": zone_id,
                "MAKERS_WORKSPACE_NAME": zone_name,
                "MAKERS_API_KEY": key["ApiKey"],
                "MAKERS_API_KEY_ID": key["Id"],
                "MAKERS_API_KEY_PREFIX": key.get("ApiKeyPrefix", ""),
                "MAKERS_API_KEY_NAME": key.get("Name", args.makers_key_name),
                "MAKERS_API_KEY_CREATED_AT": key.get("CreatedAt", ""),
                "MAKERS_API_KEY_EXPIRES_AT": (
                    "" if key.get("ExpiredAt") is None else str(key.get("ExpiredAt"))
                ),
                "MAKERS_API_KEY_STATUS": "active",
            })
            upsert_account(data, label, fields)
            save_accounts(args.accounts_file, data)
            if args.provision_out:
                write_private_json(args.provision_out, {
                    "LABEL": label,
                    "EMAIL": fields.get("EMAIL", ""),
                    "UIN": fields.get("UIN", ""),
                    "MAKERS_ZONE_ID": fields.get("MAKERS_ZONE_ID", ""),
                    "MAKERS_WORKSPACE_NAME": fields.get("MAKERS_WORKSPACE_NAME", ""),
                    "MAKERS_API_KEY": fields.get("MAKERS_API_KEY", ""),
                    "MAKERS_API_KEY_ID": fields.get("MAKERS_API_KEY_ID", ""),
                    "MAKERS_API_KEY_PREFIX": fields.get("MAKERS_API_KEY_PREFIX", ""),
                    "MAKERS_API_KEY_NAME": fields.get("MAKERS_API_KEY_NAME", ""),
                    "MAKERS_API_KEY_CREATED_AT": fields.get("MAKERS_API_KEY_CREATED_AT", ""),
                    "MAKERS_API_KEY_EXPIRES_AT": fields.get("MAKERS_API_KEY_EXPIRES_AT", ""),
                    "ACCOUNTS_FILE": str(args.accounts_file),
                })
            makers_key_prefix = str(key.get("ApiKeyPrefix", ""))
            print(f"      API key created: id={key['Id']}, prefix={makers_key_prefix or '-'}")

            listed = console.list_api_keys(zone_id)
            present = any(item.get("Id") == key["Id"] for item in listed)
            if not present:
                makers_ok = False
                print("      warning: created key not found in DescribeAigApiKeys list")
            else:
                print(f"      verified in workspace: yes ({len(listed)} key(s) total)")
        except EdgeOneError as exc:
            makers_ok = False
            print(f"      warning: Makers setup failed: {exc}")

    print("Registration complete.")
    print(f"  label      : {label}")
    print(f"  email      : {email}")
    print(f"  uin        : {uin}")
    print(f"  token      : {'valid' if valid else ('expired' if valid is False else 'unverified')}")
    if not args.no_makers_key:
        print(f"  makers zone: {makers_zone or '-'}")
        print(f"  api key    : {makers_key_prefix or '-'} (stored in {args.accounts_file})")
    print(f"  accounts   : {args.accounts_file}")
    return 0 if (valid is not False and makers_ok) else 1


def cmd_list(args: argparse.Namespace) -> int:
    data = load_accounts(args.accounts_file)
    accounts = data["services"]["edgeone"]["accounts"]
    if not accounts:
        print(f"(no accounts in {args.accounts_file})")
        return 0
    print(
        f"{'LABEL':<12} {'EMAIL':<40} {'UIN':<14} {'STATUS':<11} "
        f"{'MAKERS_ZONE':<20} {'KEY_PREFIX':<18} EXPIRES"
    )
    for account in accounts:
        fields = account.get("fields", {})
        print(
            f"{str(account.get('label', '')):<12} "
            f"{str(fields.get('EMAIL', '')):<40} "
            f"{str(fields.get('UIN', '')):<14} "
            f"{str(fields.get('STATUS', '')):<11} "
            f"{str(fields.get('MAKERS_ZONE_ID') or '-'):<20} "
            f"{str(fields.get('MAKERS_API_KEY_PREFIX') or '-'):<18} "
            f"{fields.get('EXPIRED_AT', '')}"
        )
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    data = load_accounts(args.accounts_file)
    accounts = data["services"]["edgeone"]["accounts"]
    if not accounts:
        print(f"(no accounts in {args.accounts_file})")
        return 0
    client = EdgeOneClient()
    all_ok = True
    for account in accounts:
        fields = account.get("fields", {})
        email = fields.get("EMAIL", "")
        label = account.get("label", "")
        try:
            valid = client.token_valid(
                fields.get("SAAS_TOKEN", ""),
                fields.get("UIN", "0"),
                fields.get("SAAS_OWNER_UIN") or fields.get("UIN", "0"),
            )
            status = "active" if valid else "expired"
            print(f"[{'OK' if valid else 'EXPIRED'}] {label}: {email} (uin={fields.get('UIN', '')})")
        except EdgeOneError as exc:
            status = "error"
            valid = False
            print(f"[ERROR] {label}: {email}: {exc}")
        fields["STATUS"] = status
        account_ok = valid

        if valid and fields.get("MAKERS_ZONE_ID") and fields.get("MAKERS_API_KEY_ID"):
            try:
                console = ConsoleSession(
                    uin=fields.get("UIN", ""),
                    saas_token=fields.get("SAAS_TOKEN", ""),
                    saas_sid=fields.get("SAAS_SID", ""),
                    owner_uin=fields.get("SAAS_OWNER_UIN") or fields.get("UIN", ""),
                )
                console.login()
                keys = console.list_api_keys(fields["MAKERS_ZONE_ID"])
                present = any(item.get("Id") == fields["MAKERS_API_KEY_ID"] for item in keys)
                print(
                    f"  [{'OK' if present else 'MISSING'}] {label}: Makers key "
                    f"{fields['MAKERS_API_KEY_ID']} in {fields['MAKERS_ZONE_ID']}"
                )
                fields["MAKERS_API_KEY_STATUS"] = "active" if present else "missing"
                account_ok = account_ok and present
            except EdgeOneError as exc:
                print(f"  [WARN] {label}: Makers check failed: {exc}")
                account_ok = False
        all_ok = all_ok and account_ok
    save_accounts(args.accounts_file, data)
    return 0 if all_ok else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Register a Tencent EdgeOne (edgeone.ai) account via the site's JSON API.",
    )
    parser.add_argument("--dry-run", action="store_true",
                        help="verify EdgeOne API and mailbox credentials without registering")
    parser.add_argument("--list", action="store_true",
                        help="list locally stored EdgeOne accounts (no secrets printed)")
    parser.add_argument("--check", action="store_true",
                        help="verify stored SaaS tokens and Makers API keys")
    parser.add_argument("--prefix", default=None,
                        help="mailbox prefix (lowercase alnum; a random suffix is appended)")
    parser.add_argument("--password", default=None,
                        help="account password (auto-generated when omitted)")
    parser.add_argument("--country", default="US",
                        help="country code: " + ", ".join(sorted(COUNTRIES)) + " (default: US)")
    parser.add_argument("--label", default=None,
                        help="label for the stored account (default: default, _2, _3 ...)")
    default_accounts = default_accounts_file()
    parser.add_argument("--accounts-file", type=Path, default=default_accounts,
                        help=f"account storage path (default: {default_accounts})")
    parser.add_argument("--provision-out", type=Path, default=None,
                        help="write the created account fields (including Makers API key) as 0600 JSON")
    parser.add_argument("--timeout", type=int, default=120,
                        help="seconds to wait for the email verification code (default: 120)")
    parser.add_argument("--poll-interval", type=int, default=3,
                        help="polling interval in seconds (default: 3)")
    parser.add_argument("--no-makers-key", action="store_true",
                        help="skip EdgeOne Makers activation and Models API key creation")
    parser.add_argument("--makers-key-name", default="default",
                        help="name for the Makers Models API key (default: default)")
    parser.add_argument("--makers-zone", default=None,
                        help="require this Makers workspace zone id (must belong to the account)")
    parser.add_argument("--makers-timeout", type=int, default=120,
                        help="seconds to wait for the Makers workspace to initialize (default: 120)")
    parser.add_argument("--captcha-ticket", default="",
                        help="optional TCaptcha ticket (server currently accepts empty)")
    parser.add_argument("--captcha-randstr", default="",
                        help="optional TCaptcha randstr (server currently accepts empty)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.dry_run:
            return cmd_dry_run(args)
        if args.list:
            return cmd_list(args)
        if args.check:
            return cmd_check(args)
        return cmd_register(args)
    except EdgeOneError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
