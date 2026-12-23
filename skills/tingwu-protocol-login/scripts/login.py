#!/usr/bin/env python3
"""通义听悟（https://tingwu.aliyun.com/home）纯协议登录。

支持三种登录方式：
  - password: 阿里云账号 + 登录密码（havanaone 协议，RSA 加密密码）
  - qr:       阿里云 App / 支付宝 / 钉钉扫码（ST 申请 + 轮询 + st_login）
  - sms:      手机号 + 短信验证码（可能触发风控验证码）

登录成功后会把阿里云登录态 cookie 保存到 accounts/tingwu.json（0600），
并调用 https://tingwu.aliyun.com/api/account/v2/user/info 验证登录态。

只依赖 Python 标准库。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import getpass
import http.cookiejar
import json
import os
import random
import re
import secrets
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

# 本脚本所在目录加入 sys.path，便于直接执行时导入同目录的 qr 模块
_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import qr as qr_codec  # noqa: E402

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
ACCOUNT_BASE = "https://account.aliyun.com"
PASSPORT_BASE = "https://passport.aliyun.com"
TINGWU_BASE = "https://tingwu.aliyun.com"
TINGWU_HOME = TINGWU_BASE + "/home"
TINGWU_TICKET_COOKIE = "login_aliyunid_ticket"
DEFAULT_TICKET_FILE = Path.home() / ".tingwu" / "ticket.json"

TENANT_NAME = "tingwu"
APP_NAME = "gpt"
APP_ENTRANCE_PASSWORD = "tingwu"
APP_ENTRANCE_SMS = "tingwu_sms"

FAST_LOGIN_VERSION_FALLBACK = "0.0.51"
CSS_URL = (
    "https://g.alicdn.com/idst-fe/mind-meeting-assistant2/0.0.191/"
    "loginIframe/tongyiLogin.css"
)
YUNPAN_LOGIN_URL = (
    "https://www.alipan.com/o/oauth/authorize?"
    "client_id=cb8bc19a26654cc091d0629b5edbb811"
    "&redirect_uri=https://tingwu.aliyun.com/api/account/v2/user/login/aliyundrive"
    "?type=html&relogin=true&response_type=code&scope=user:base,user:phone&state="
)


class LoginError(Exception):
    """登录协议或业务错误。"""


class ProtocolError(LoginError):
    """服务端返回了预期之外的结构。"""


@dataclass
class HttpResponse:
    status: int
    url: str
    headers: List[Tuple[str, str]]
    body: bytes

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", "replace")

    def header(self, name: str) -> Optional[str]:
        target = name.lower()
        for key, value in self.headers:
            if key.lower() == target:
                return value
        return None

    def json(self) -> Any:
        try:
            return json.loads(self.text)
        except json.JSONDecodeError as exc:
            raise ProtocolError(f"响应不是合法 JSON: {self.text[:200]!r}") from exc


class _RedirectRecorder(urllib.request.HTTPRedirectHandler):
    def __init__(self, client: "HttpClient") -> None:
        super().__init__()
        self._client = client

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        self._client.history.append((code, newurl))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class HttpClient:
    """带 cookie jar 的最小 HTTP 客户端。"""

    def __init__(self, cookie_jar: Optional[http.cookiejar.CookieJar] = None,
                 timeout: float = 30.0, debug: bool = False) -> None:
        self.cookie_jar = cookie_jar if cookie_jar is not None else http.cookiejar.CookieJar()
        self.timeout = timeout
        self.debug = debug
        self.history: List[Tuple[int, str]] = []
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.cookie_jar),
            _RedirectRecorder(self),
        )

    def request(
        self,
        method: str,
        url: str,
        *,
        form: Optional[Dict[str, Any]] = None,
        json_body: Optional[Any] = None,
        headers: Optional[Dict[str, str]] = None,
        referer: Optional[str] = None,
        origin: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> HttpResponse:
        hdrs: Dict[str, str] = {
            "User-Agent": USER_AGENT,
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }
        data: Optional[bytes] = None
        if form is not None and json_body is not None:
            raise ValueError("form 与 json_body 只能传一个")
        if form is not None:
            data = urllib.parse.urlencode(
                {k: _js_value(v) for k, v in form.items() if v is not None}
            ).encode("utf-8")
            hdrs["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
        elif json_body is not None:
            data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        if referer:
            hdrs["Referer"] = referer
        if origin:
            hdrs["Origin"] = origin
        if method.upper() == "POST":
            xsrf = get_cookie(self.cookie_jar, "XSRF-TOKEN")
            if xsrf:
                hdrs.setdefault("X-XSRF-TOKEN", xsrf)
            if json_body is None:
                hdrs.setdefault("X-Requested-With", "XMLHttpRequest")
        if headers:
            hdrs.update(headers)

        if self.debug:
            print(f"[debug] {method} {url}", file=sys.stderr)
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method.upper())
        try:
            resp = self._opener.open(req, timeout=timeout or self.timeout)
            body = resp.read()
            return HttpResponse(resp.status, resp.geturl(), list(resp.headers.items()), body)
        except urllib.error.HTTPError as exc:
            body = exc.read() if exc.fp else b""
            return HttpResponse(exc.code, exc.geturl(), list(exc.headers.items()), body)
        except urllib.error.URLError as exc:
            raise LoginError(f"网络请求失败: {exc.reason}") from exc

    def get(self, url: str, **kwargs: Any) -> HttpResponse:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> HttpResponse:
        return self.request("POST", url, **kwargs)


def _js_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return ""
    return str(value)


def get_cookie(jar: http.cookiejar.CookieJar, name: str) -> Optional[str]:
    for cookie in jar:
        if cookie.name == name:
            return cookie.value
    return None


def cookie_to_dict(cookie: http.cookiejar.Cookie) -> Dict[str, Any]:
    return {
        "name": cookie.name,
        "value": cookie.value,
        "domain": cookie.domain,
        "path": cookie.path,
        "secure": bool(cookie.secure),
        "expires": cookie.expires,
        "rest": dict(getattr(cookie, "_rest", {}) or {}),
    }


def add_cookie(
    jar: http.cookiejar.CookieJar,
    name: str,
    value: str,
    domain: str,
    path: str = "/",
    secure: bool = False,
    expires: Optional[int] = None,
    rest: Optional[Dict[str, Any]] = None,
) -> None:
    domain_specified = bool(domain)
    initial_dot = domain.startswith(".")
    cookie = http.cookiejar.Cookie(
        version=0,
        name=name,
        value=value,
        port=None,
        port_specified=False,
        domain=domain,
        domain_specified=domain_specified,
        domain_initial_dot=initial_dot,
        path=path or "/",
        path_specified=True,
        secure=secure,
        expires=expires,
        discard=expires is None,
        comment=None,
        comment_url=None,
        rest=rest or {},
        rfc2109=False,
    )
    jar.set_cookie(cookie)


def dump_cookie_jar(jar: http.cookiejar.CookieJar) -> List[Dict[str, Any]]:
    return [cookie_to_dict(c) for c in jar]


def load_cookie_jar(cookies: Iterable[Dict[str, Any]]) -> http.cookiejar.CookieJar:
    jar = http.cookiejar.CookieJar()
    for item in cookies:
        try:
            add_cookie(
                jar,
                str(item["name"]),
                str(item["value"]),
                str(item.get("domain") or ""),
                str(item.get("path") or "/"),
                bool(item.get("secure")),
                item.get("expires"),
                item.get("rest") or {},
            )
        except (KeyError, TypeError, ValueError):
            continue
    return jar


def parse_json_assignment(html: str, variable: str) -> Optional[Any]:
    """解析 window.<variable> = {...}; 形式的 JSON 对象。"""
    match = re.search(r"window\." + re.escape(variable) + r"\s*=\s*", html)
    if not match:
        return None
    start = html.find("{", match.end())
    if start < 0:
        return None
    try:
        obj, _ = json.JSONDecoder().raw_decode(html[start:])
    except json.JSONDecodeError:
        return None
    return obj


def parse_meta_content(html: str, name: str) -> str:
    match = re.search(
        r"<meta[^>]+name=[\"']" + re.escape(name) + r"[\"'][^>]*content=[\"']([^\"']*)",
        html,
        re.I,
    )
    if match:
        return match.group(1)
    match = re.search(
        r"<meta[^>]+content=[\"']([^\"']*)[\"'][^>]*name=[\"']" + re.escape(name) + r"[\"']",
        html,
        re.I,
    )
    return match.group(1) if match else ""


@dataclass
class LoginPageState:
    page_url: str
    view_config: Dict[str, Any]
    view_data: Dict[str, Any]
    trace_id: str
    csrf: str

    @property
    def api(self) -> Dict[str, str]:
        return dict(self.view_config.get("api") or {})

    @property
    def rsa_modulus(self) -> str:
        return str(self.view_config.get("rsaModulus") or "")

    @property
    def rsa_exponent(self) -> str:
        return str(self.view_config.get("rsaExponent") or "10001")

    @property
    def login_form_data(self) -> Dict[str, Any]:
        return dict(self.view_data.get("loginFormData") or {})


def build_return_url(
    app_name: str = APP_NAME,
    app_entrance: str = APP_ENTRANCE_PASSWORD,
    login_method: str = "pwd_login",
    register_method: Optional[str] = None,
    log_biz: str = TENANT_NAME,
    oauth_callback: Optional[str] = None,
) -> str:
    biz_pass = json.dumps(
        {"isDialogReg": True, "action": "login", "tenantName": TENANT_NAME},
        separators=(",", ":"),
        ensure_ascii=False,
    )
    params: List[Tuple[str, str]] = [
        ("resType", "html"),
        ("boxEntrance", "mini"),
        ("loginScene", "fastLogin"),
    ]
    if oauth_callback:
        params.append(("oauth_callback", oauth_callback))
    params.extend([
        ("log_channel", "dialog"),
        ("log_platform", "pc"),
        ("login_log_entrance", "official"),
        ("login_method", login_method),
    ])
    if register_method:
        params.append(("register_method", register_method))
    params.append(("log_biz", log_biz))
    if login_method == "sms_login":
        params.append(("log_entrance", "official"))
    params.append(("bizPassParams", biz_pass))
    return ACCOUNT_BASE + "/login/login_aliyun?" + urllib.parse.urlencode(params)


def build_havana_login_url(
    app_name: str = APP_NAME,
    app_entrance: str = APP_ENTRANCE_PASSWORD,
    login_method: str = "pwd_login",
    register_method: Optional[str] = None,
    log_biz: str = TENANT_NAME,
    oauth_callback: Optional[str] = None,
) -> str:
    biz_pass = json.dumps(
        {"isDialogReg": True, "action": "login", "tenantName": TENANT_NAME},
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return_url = build_return_url(
        app_name=app_name,
        app_entrance=app_entrance,
        login_method=login_method,
        register_method=register_method,
        log_biz=log_biz,
        oauth_callback=oauth_callback,
    )
    params = [
        ("lang", "zh_CN"),
        ("appName", app_name),
        ("appEntrance", app_entrance),
        ("styleType", "vertical"),
        ("bizParams", ""),
        ("notLoadSsoView", "true"),
        ("notKeepLogin", "true"),
        ("isMobile", "false"),
        ("returnUrl", return_url),
        ("cssUrl", ""),
        ("bizPassParams", biz_pass),
        ("redirectType", "iframeRedirect"),
        ("rnd", f"{random.random():.16f}"),
    ]
    return PASSPORT_BASE + "/havanaone/login/login.htm?" + urllib.parse.urlencode(params)


def fetch_login_page(
    client: HttpClient,
    *,
    app_entrance: str = APP_ENTRANCE_PASSWORD,
    login_method: str = "pwd_login",
    register_method: Optional[str] = None,
) -> LoginPageState:
    url = build_havana_login_url(
        app_entrance=app_entrance,
        login_method=login_method,
        register_method=register_method,
    )
    resp = client.get(url, referer=ACCOUNT_BASE + "/login/mini_login_embedder.htm")
    if resp.status != 200:
        raise LoginError(f"登录页加载失败: HTTP {resp.status}")
    html = resp.text
    view_config = parse_json_assignment(html, "viewConfig")
    view_data = parse_json_assignment(html, "viewData")
    if not isinstance(view_config, dict) or not isinstance(view_data, dict):
        raise ProtocolError("登录页缺少 viewConfig/viewData")
    trace_id = parse_meta_content(html, "eagleeye-trace")
    form_data = view_data.get("loginFormData") or {}
    csrf = str(form_data.get("_csrf") or "")
    if not view_config.get("rsaModulus"):
        raise ProtocolError("登录页缺少 RSA 公钥")
    if not csrf:
        raise ProtocolError("登录页缺少 _csrf")
    return LoginPageState(
        page_url=resp.url,
        view_config=view_config,
        view_data=view_data,
        trace_id=trace_id,
        csrf=csrf,
    )


def rsa_encrypt_pkcs1_v15(message: str, modulus_hex: str, exponent_hex: str) -> str:
    """按 JSEncrypt 的方式做 RSA PKCS#1 v1.5 加密，返回十六进制字符串。"""
    n = int(modulus_hex, 16)
    e = int(exponent_hex, 16)
    data = message.encode("utf-8")
    k = (n.bit_length() + 7) // 8
    if len(data) > k - 11:
        raise LoginError("密码过长，无法用 RSA 公钥加密")
    ps_len = k - len(data) - 3
    padding = bytearray()
    while len(padding) < ps_len:
        chunk = secrets.token_bytes(ps_len - len(padding))
        padding.extend(b for b in chunk if b != 0)
    em = b"\x00\x02" + bytes(padding[:ps_len]) + b"\x00" + data
    cipher = pow(int.from_bytes(em, "big"), e, n)
    hex_str = format(cipher, "x")
    return hex_str if len(hex_str) % 2 == 0 else "0" + hex_str


def _common_form_data(
    state: LoginPageState,
    *,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    form: Dict[str, Any] = {}
    if extra:
        form.update(extra)
    form.update({
        "isIframe": "true",
        "banThirdPartyCookie": "false",
        "documentReferer": "",
        "ua": "",
        "umidGetStatusVal": "",
        "screenPixel": "1920x1080",
        "navlanguage": "zh-CN",
        "navUserAgent": USER_AGENT,
        "navPlatform": "Win32",
    })
    form.update(state.login_form_data)
    form.update({
        "umidToken": str(state.view_data.get("umidToken") or ""),
        "umidTag": "NOT_INIT",
        "weiBoMpBridge": "",
        "ssoParams": "",
        "deviceId": "",
        "pageTraceId": state.trace_id,
    })
    return form


def password_login(
    client: HttpClient,
    login_id: str,
    password: str,
    *,
    keep_login: bool = False,
) -> Tuple[LoginPageState, Dict[str, Any]]:
    state = fetch_login_page(client)
    encrypted = rsa_encrypt_pkcs1_v15(password, state.rsa_modulus, state.rsa_exponent)
    form = _common_form_data(state, extra={
        "loginId": login_id,
        "password2": encrypted,
        "keepLogin": "true" if keep_login else "false",
    })
    api_path = state.api.get("loginApi") or "/havanaone/loginLegacy/password/login.do"
    url = PASSPORT_BASE + api_path
    resp = client.post(
        url,
        form=form,
        referer=state.page_url,
        origin=PASSPORT_BASE,
    )
    if resp.status != 200:
        raise LoginError(f"密码登录请求失败: HTTP {resp.status}")
    payload = resp.json()
    data = _extract_login_data(payload)
    if not _looks_like_login_success(data):
        message = str(data.get("titleMsg") or data.get("message") or data.get("msg") or "")
        if not message:
            message = f"密码登录未成功: {json.dumps(data, ensure_ascii=False)[:300]}"
        raise LoginError(message)
    return state, data


def sms_send(client: HttpClient, state: LoginPageState, phone: str,
             phone_code: str = "86", country_code: str = "CN") -> Dict[str, Any]:
    form = _common_form_data(state, extra={
        "phoneCode": phone_code,
        "loginId": phone,
        "countryCode": country_code,
        "codeLength": "6",
    })
    api_path = state.api.get("sendSmsApi") or "/havanaone/loginLegacy/sms/sendSms.do"
    resp = client.post(
        PASSPORT_BASE + api_path,
        form=form,
        referer=state.page_url,
        origin=PASSPORT_BASE,
    )
    payload = resp.json()
    data = _extract_login_data(payload)
    if not _looks_like_login_success(data):
        message = str(data.get("titleMsg") or data.get("message") or data.get("msg") or "")
        if message:
            raise LoginError(message)
    return data


def sms_login(
    client: HttpClient,
    state: LoginPageState,
    phone: str,
    sms_code: str,
    *,
    phone_code: str = "86",
    country_code: str = "CN",
) -> Dict[str, Any]:
    form = _common_form_data(state, extra={
        "loginId": phone,
        "phoneCode": phone_code,
        "countryCode": country_code,
        "smsCode": sms_code,
        "smsToken": "",
        "codeLength": "6",
    })
    api_path = state.api.get("smsLoginApi") or "/havanaone/loginLegacy/sms/login.do"
    resp = client.post(
        PASSPORT_BASE + api_path,
        form=form,
        referer=state.page_url,
        origin=PASSPORT_BASE,
    )
    payload = resp.json()
    data = _extract_login_data(payload)
    if not _looks_like_login_success(data):
        message = str(data.get("titleMsg") or data.get("message") or data.get("msg") or "")
        if not message:
            message = f"短信登录未成功: {json.dumps(data, ensure_ascii=False)[:300]}"
        raise LoginError(message)
    return data


def _extract_login_data(payload: Any) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        raise ProtocolError("登录响应不是 JSON 对象")
    content = payload.get("content")
    if isinstance(content, dict):
        data = content.get("data")
        if isinstance(data, dict):
            return data
    data = payload.get("data")
    if isinstance(data, dict):
        return data
    return payload


def _looks_like_login_success(data: Dict[str, Any]) -> bool:
    if not isinstance(data, dict):
        return False
    if data.get("titleMsg"):
        return False
    markers = (
        "st", "iframeRedirectUrl", "redirectUrl", "parentRedirectUrl",
        "replaceUrl", "asyncUrls", "miniLogouts", "miniVsts",
        "conToken", "smsRegToken",
    )
    return any(data.get(key) for key in markers)


def build_login_aliyun_url(data: Dict[str, Any], *, base: str = ACCOUNT_BASE) -> str:
    """复刻 fe-fast-login 的 pp()：用登录结果里的 st 构造 login_aliyun.htm 地址。"""
    st = str(data.get("st") or "")
    action = str(data.get("action") or "login")
    st_encrypt = str(data.get("stEncrypt") or "")
    rest = {k: v for k, v in data.items() if k not in ("st", "action", "stEncrypt")}
    # 从 returnUrl 的 params.redirectURL 中提取日志字段（若有）
    log_fields: Dict[str, Any] = {}
    return_url = str(data.get("returnUrl") or "")
    try:
        params_raw = urllib.parse.parse_qs(urllib.parse.urlsplit(return_url).query).get("params", [""])[0]
        redirect_url = json.loads(params_raw or "{}").get("redirectURL", "")
        if redirect_url:
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(redirect_url).query)
            for key in (
                "log_biz", "log_channel", "log_entrance", "log_platform",
                "login_method", "register_method", "login_log_entrance",
            ):
                if q.get(key):
                    log_fields[key] = q[key][0]
    except Exception:
        log_fields = {}

    params: List[Tuple[str, str]] = [
        ("bizPassParams", json.dumps({"isDialogReg": True}, separators=(",", ":"))),
        ("action", action),
        ("st", st),
        ("stEncrypt", st_encrypt),
        ("havanaSt", st),
        ("havanaStEncrypt", st_encrypt),
    ]
    for key, value in log_fields.items():
        if value is not None:
            params.append((key, _js_value(value)))
    for key, value in rest.items():
        if value is None:
            continue
        if isinstance(value, (dict, list)):
            value = json.dumps(value, separators=(",", ":"), ensure_ascii=False)
        params.append((key, _js_value(value)))
    return base + "/login/login_aliyun.htm?" + urllib.parse.urlencode(params)


def _decode_js_string(raw: str) -> str:
    def repl(match: re.Match[str]) -> str:
        esc = match.group(1)
        if esc.startswith("x"):
            return chr(int(esc[1:], 16))
        if esc.startswith("u"):
            return chr(int(esc[1:], 16))
        return {"n": "\n", "r": "\r", "t": "\t", "\\": "\\", "'": "'", '"': '"', "/": "/"}.get(esc, esc)

    return re.sub(r"\\(x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|.)", repl, raw)


def extract_js_cookies(html: str, base_url: str) -> List[Dict[str, Any]]:
    cookies: List[Dict[str, Any]] = []
    pattern = re.compile(r"document\.cookie\s*=\s*(['\"])((?:\\.|(?!\1).)*)\1", re.S)
    for match in pattern.finditer(html):
        cookie_str = _decode_js_string(match.group(2))
        parts = [p.strip() for p in cookie_str.split(";") if p.strip()]
        if not parts or "=" not in parts[0]:
            continue
        name, value = parts[0].split("=", 1)
        attrs: Dict[str, str] = {}
        for part in parts[1:]:
            if "=" in part:
                k, v = part.split("=", 1)
                attrs[k.strip().lower()] = v.strip()
            else:
                attrs[part.lower()] = "true"
        domain = attrs.get("domain")
        if not domain:
            host = urllib.parse.urlsplit(base_url).hostname or ""
            domain = host
        path = attrs.get("path") or "/"
        expires: Optional[int] = None
        if "max-age" in attrs:
            try:
                expires = int(time.time()) + int(attrs["max-age"])
            except ValueError:
                expires = None
        cookies.append({
            "name": name.strip(),
            "value": value.strip(),
            "domain": domain,
            "path": path,
            "secure": "secure" in attrs,
            "expires": expires,
            "rest": {},
        })
    return cookies


def extract_js_redirect(html: str, base_url: str) -> Optional[str]:
    candidates: List[str] = []

    # var _url = "..."; ... location.replace(_url)
    var_pattern = re.compile(r"(?:var|let|const)\s+([A-Za-z_$][\w$]*)\s*=\s*(['\"])((?:\\.|(?!\2).)*)\2", re.S)
    for match in var_pattern.finditer(html):
        name = match.group(1)
        value = _decode_js_string(match.group(3))
        if re.search(r"location\s*\.\s*(?:replace|assign)\s*\(\s*" + re.escape(name) + r"\s*\)", html) or \
           re.search(r"location\s*\.\s*href\s*=\s*" + re.escape(name) + r"\b", html):
            candidates.append(value)

    direct_patterns = [
        r"(?:window\.|top\.|parent\.)?location\s*\.\s*replace\s*\(\s*(['\"])((?:\\.|(?!\1).)*)\1\s*\)",
        r"(?:window\.|top\.|parent\.)?location\s*\.\s*href\s*=\s*(['\"])((?:\\.|(?!\1).)*)\1",
        r"(?:window\.|top\.|parent\.)?location\s*=\s*(['\"])((?:\\.|(?!\1).)*)\1",
    ]
    for pat in direct_patterns:
        for match in re.finditer(pat, html, re.S):
            candidates.append(_decode_js_string(match.group(2)))

    meta = re.search(
        r"<meta[^>]+http-equiv=[\"']refresh[\"'][^>]+content=[\"'][^\"']*url=([^\"';>]+)",
        html,
        re.I,
    )
    if meta:
        candidates.append(meta.group(1))

    for candidate in candidates:
        candidate = candidate.strip()
        if not candidate or candidate.startswith("javascript:") or candidate.startswith("#"):
            continue
        absolute = urllib.parse.urljoin(base_url, candidate)
        if absolute != base_url:
            return absolute
    return None


def follow_url(
    client: HttpClient,
    url: str,
    *,
    referer: Optional[str] = None,
    max_hops: int = 8,
) -> HttpResponse:
    """跟随 HTTP 重定向、JS location 跳转与 JS document.cookie。"""
    current = url
    last: Optional[HttpResponse] = None
    for _ in range(max_hops):
        resp = client.get(current, referer=referer)
        last = resp
        for item in extract_js_cookies(resp.text, resp.url):
            add_cookie(
                client.cookie_jar,
                item["name"], item["value"], item["domain"], item["path"],
                item["secure"], item["expires"], item.get("rest"),
            )
        next_url = extract_js_redirect(resp.text, resp.url)
        if next_url:
            referer = resp.url
            current = next_url
            continue
        break
    if last is None:
        raise ProtocolError("没有收到响应")
    return last


def complete_login(client: HttpClient, state: LoginPageState, data: Dict[str, Any]) -> HttpResponse:
    # 异步打点 URL 先访问
    for key in ("asyncUrls", "miniLogouts", "miniVsts"):
        values = data.get(key)
        if isinstance(values, list):
            for item in values:
                if isinstance(item, str) and item.startswith("http"):
                    try:
                        client.get(item, referer=state.page_url)
                    except Exception:
                        pass

    target: Optional[str] = None
    if data.get("iframeRedirect") and data.get("iframeRedirectUrl"):
        target = str(data["iframeRedirectUrl"])
    elif data.get("redirect") and data.get("redirectUrl"):
        target = str(data["redirectUrl"])
    elif data.get("parentRedirect") and data.get("parentRedirectUrl"):
        target = str(data["parentRedirectUrl"])
    elif data.get("replace") and data.get("replaceUrl"):
        target = str(data["replaceUrl"])
    elif data.get("st"):
        target = build_login_aliyun_url(data)
    elif data.get("conToken") and data.get("scene") == "changeBind":
        raise LoginError("需要先在浏览器完成账号绑定")

    if not target:
        raise ProtocolError(
            "登录响应中没有找到跳转地址或 st: "
            + json.dumps(data, ensure_ascii=False)[:300]
        )
    if not target.startswith("http"):
        target = urllib.parse.urljoin(state.page_url, target)
    return follow_url(client, target, referer=state.page_url)


def parse_home_user(html: str) -> Dict[str, str]:
    result: Dict[str, str] = {}
    match = re.search(r"window\._USER_\s*=\s*\{(.*?)\}", html, re.S)
    if not match:
        return result
    block = match.group(1)
    try:
        obj, _ = json.JSONDecoder().raw_decode("{" + block + "}")
        if isinstance(obj, dict):
            return {
                str(key): str(value)
                for key, value in obj.items()
                if isinstance(value, (str, int, float))
            }
    except json.JSONDecodeError:
        pass
    for key, value in re.findall(r"(\w+)\s*:\s*\"((?:\\.|[^\"])*)\"", block):
        result[key] = value
    return result


def _flatten_user_info(value: Any, prefix: str = "") -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if isinstance(value, dict):
        for key, item in value.items():
            full = f"{prefix}.{key}" if prefix else str(key)
            if isinstance(item, (dict, list)):
                out.update(_flatten_user_info(item, full))
            else:
                out[full] = item
    elif isinstance(value, list):
        for idx, item in enumerate(value[:5]):
            out.update(_flatten_user_info(item, f"{prefix}[{idx}]"))
    return out


def _get_tingwu_json(client: HttpClient, path: str) -> Optional[Dict[str, Any]]:
    resp = client.get(
        TINGWU_BASE + path,
        headers={"Accept": "application/json"},
        referer=TINGWU_HOME,
    )
    try:
        payload = resp.json()
    except ProtocolError:
        return None
    if isinstance(payload, dict) and payload.get("success") and isinstance(payload.get("data"), dict):
        return payload["data"]
    return None


def verify_login(client: HttpClient) -> Dict[str, Any]:
    # 听悟前端实际使用 /api/tingwu/account/info 的 userId 与 /home 的 window._USER_；
    # /api/account/v2/user/info 提供阿里云账号信息（aliyunUserId / aliyunUserName）。
    account_data = _get_tingwu_json(client, "/api/account/v2/user/info")
    tingwu_data = _get_tingwu_json(client, "/api/tingwu/account/info?isLogin")
    home = client.get(TINGWU_HOME)
    home_user = parse_home_user(home.text)
    if not account_data and not tingwu_data and not (home_user.get("userId") or home_user.get("aliyunUid")):
        code = None
        if not account_data:
            resp = client.get(
                TINGWU_BASE + "/api/account/v2/user/info",
                headers={"Accept": "application/json"},
                referer=TINGWU_HOME,
            )
            try:
                payload = resp.json()
                if isinstance(payload, dict):
                    code = payload.get("code")
            except ProtocolError:
                pass
        raise LoginError(f"登录态校验失败（code={code or 'unknown'}）")

    merged: Dict[str, Any] = {}
    if isinstance(account_data, dict):
        merged.update(account_data)
    if isinstance(tingwu_data, dict):
        merged.update(tingwu_data)
    if isinstance(account_data, dict):
        merged["accountUserId"] = account_data.get("userId")
        merged["aliyunUserId"] = account_data.get("aliyunUserId")
        merged["aliyunUserName"] = account_data.get("aliyunUserName")
        merged["aliyundriverAvatar"] = account_data.get("aliyundriverAvatar")
        merged["aliyundriverName"] = account_data.get("aliyundriverName")
    if home_user.get("userId"):
        merged["userId"] = home_user["userId"]
    if home_user.get("aliyunUid"):
        merged["aliyunUid"] = home_user["aliyunUid"]
    if home_user.get("avatarUrl"):
        merged["userAvatarUrl"] = home_user["avatarUrl"]
    if home_user.get("showName"):
        merged["showName"] = home_user["showName"]
    return {
        "source": "account+tingwu",
        "data": merged,
        "account": account_data,
        "tingwu": tingwu_data,
        "home": home_user,
    }


def extract_user_fields(verified: Dict[str, Any]) -> Dict[str, str]:
    data = verified.get("data") or {}
    flat = _flatten_user_info(data)
    aliases = {
        "ALIYUN_UID": [
            "aliyunUserId", "aliyunUid", "aliyun_uid", "aliUid", "uid",
        ],
        "USER_ID": ["userId", "user_id", "id"],
        "ACCOUNT_USER_ID": ["accountUserId"],
        "ACCOUNT_ID": ["accountId"],
        "ACCOUNT_TYPE": ["accountType"],
        "SHOW_NAME": [
            "aliyunUserName", "showName", "nickName", "nick_name",
            "userName", "userNick", "aliyundriverName", "name",
        ],
        "AVATAR_URL": [
            "userAvatarUrl", "avatarUrl", "aliyundriverAvatar",
            "avatar_url", "avatar",
        ],
    }
    fields: Dict[str, str] = {}
    for target, keys in aliases.items():
        for key in keys:
            for flat_key, value in flat.items():
                leaf = flat_key.split(".")[-1]
                if leaf == key and value not in (None, ""):
                    fields[target] = str(value)
                    break
            if target in fields:
                break
    # 顶层直接匹配
    if isinstance(data, dict):
        for target, key in (("ALIYUN_UID", "aliyunUid"), ("USER_ID", "userId"),
                            ("SHOW_NAME", "showName"), ("AVATAR_URL", "avatarUrl")):
            if target not in fields and data.get(key):
                fields[target] = str(data[key])
    return fields


def client_from_ticket_file(
    path: Optional[Path] = None,
    *,
    timeout: float = 30.0,
    debug: bool = False,
) -> Optional[HttpClient]:
    target = path if path is not None else DEFAULT_TICKET_FILE
    if not target.is_file():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    value = data.get("value") if isinstance(data, dict) else None
    if not isinstance(value, str) or not value:
        return None
    jar = http.cookiejar.CookieJar()
    add_cookie(jar, TINGWU_TICKET_COOKIE, value, ".aliyun.com", "/", False, None)
    return HttpClient(cookie_jar=jar, timeout=timeout, debug=debug)


def gain_daily(client: HttpClient) -> Dict[str, Any]:
    """每日签到（幂等）：调用 /subscription/equity/gainEquity。"""
    resp = client.request(
        "POST",
        TINGWU_BASE + "/api/subscription/equity/gainEquity?c=web",
        json_body={"equityType": "daily_sign_in", "equityCode": "every_day"},
        headers={
            "Accept": "application/json",
            "Referer": TINGWU_HOME,
            "Origin": TINGWU_BASE,
        },
    )
    if resp.status != 200:
        raise LoginError(f"签到请求失败: HTTP {resp.status}")
    payload = resp.json()
    if not isinstance(payload, dict):
        raise ProtocolError("签到响应格式异常")
    if not payload.get("success"):
        code = payload.get("code")
        if code == "CMN.NotLogin":
            raise LoginError("登录态已失效，请先运行 login.py login 或 qr")
        raise LoginError(str(payload.get("message") or code or "签到失败"))
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ProtocolError("签到响应缺少 data")
    return data


# ---------------------------------------------------------------------------
# 扫码登录
# ---------------------------------------------------------------------------

def fetch_fast_login_version(client: HttpClient) -> str:
    try:
        resp = client.post(
            ACCOUNT_BASE + "/login/fast_login_config?from=null",
            referer=ACCOUNT_BASE + "/",
        )
        payload = resp.json()
        version = str(payload.get("jsVersion") or "")
        if re.fullmatch(r"\d+\.\d+\.\d+", version):
            return version
    except Exception:
        pass
    return FAST_LOGIN_VERSION_FALLBACK


def build_embedder_url(version: str, uuid_value: str) -> Tuple[str, List[Tuple[str, str]]]:
    params: List[Tuple[str, str]] = [
        ("version", version),
        ("tenantName", TENANT_NAME),
        ("type", "one_login"),
        ("uuid", uuid_value),
        ("cssUrl", CSS_URL),
        ("footerComs", "yunpan"),
        ("forceInitTab", "mobile_login"),
        ("yunpanLoginUrl", YUNPAN_LOGIN_URL),
        ("oauth_callback", TINGWU_HOME),
    ]
    url = ACCOUNT_BASE + "/login/mini_login_embedder.htm?" + urllib.parse.urlencode(params)
    return url, params


def get_csrf_token(client: HttpClient, embedder_url: str) -> str:
    resp = client.get(embedder_url, referer=TINGWU_HOME)
    if resp.status != 200:
        raise LoginError(f"登录组件加载失败: HTTP {resp.status}")
    html = resp.text
    token = get_cookie(client.cookie_jar, "login_aliyunid_csrf")
    if not token:
        match = re.search(r"CSRF_TOKEN\s*:\s*['\"]([^'\"]+)['\"]", html)
        token = match.group(1) if match else ""
    if not token:
        raise ProtocolError("未能获取登录 CSRF token")
    return token


def qr_apply(client: HttpClient, csrf: str, embedder_url: str) -> Dict[str, Any]:
    resp = client.post(
        ACCOUNT_BASE + "/st/apply.htm",
        form={"_csrf_token_": csrf},
        referer=embedder_url,
        origin=ACCOUNT_BASE,
    )
    payload = resp.json()
    if not payload.get("success"):
        raise LoginError(str(payload.get("message") or "二维码申请失败"))
    data = payload.get("data") or {}
    if not data.get("st"):
        raise ProtocolError("二维码申请响应缺少 st")
    return data


def qr_validate(client: HttpClient, csrf: str, st: str, embedder_url: str) -> Dict[str, Any]:
    resp = client.post(
        ACCOUNT_BASE + "/st/validate.htm",
        form={"_csrf_token_": csrf, "yst": st, "needLoginTicket": 1},
        referer=embedder_url,
        origin=ACCOUNT_BASE,
    )
    payload = resp.json()
    if not payload.get("success"):
        raise LoginError(str(payload.get("message") or "二维码状态查询失败"))
    return payload.get("data") or {}


def build_qr_url(st: str, embedder_params: List[Tuple[str, str]], *, short_link: bool) -> str:
    excluded = {"check_ua", "oauth_token", "tenantName", "oauth_callback", "spm", "havanaParams"}
    extra = [(k, v) for k, v in embedder_params if k not in excluded]
    base_params: List[Tuple[str, str]] = [
        ("check_ua", ""),
        ("yst", st),
        ("isTracing", "true"),
    ]
    if short_link:
        params = base_params + [("ft", "m_alipay_qr")] + extra + [("ignoreRam", "true")]
    else:
        params = base_params + extra + [
            ("useOneStepVersion", "true"),
            ("ft", "m_alipay_qr"),
            ("log_channel", "dialog"),
            ("log_platform", "pc"),
            ("log_biz", TENANT_NAME),
            ("register_method", "mobile_reg"),
            ("login_log_entrance", "official"),
            ("ignoreRam", "true"),
        ]
    return ACCOUNT_BASE + "/login/uni_qr_login.htm?" + urllib.parse.urlencode(params)


def build_minimal_qr_url(st: str) -> str:
    params = [
        ("check_ua", ""),
        ("yst", st),
        ("isTracing", "true"),
        ("ft", "m_alipay_qr"),
        ("ignoreRam", "true"),
    ]
    return ACCOUNT_BASE + "/login/uni_qr_login.htm?" + urllib.parse.urlencode(params)


def render_qr(qr_url: str, out_path: Optional[str] = None) -> Tuple[Path, Path]:
    code = qr_codec.encode(qr_url)
    if out_path:
        png_path = Path(out_path)
    else:
        cache_dir = Path.home() / ".cache" / "tingwu-protocol-login"
        png_path = cache_dir / f"qr-{datetime_stamp()}.png"
    qr_codec.write_png(png_path, code)
    svg_path = png_path.with_suffix(".svg")
    qr_codec.write_svg(svg_path, code)
    return png_path, svg_path


def datetime_stamp() -> str:
    return _dt.datetime.now().strftime("%Y%m%d-%H%M%S")


def qr_login(
    client: HttpClient,
    *,
    timeout: float = 180.0,
    interval: float = 1.5,
    qr_out: Optional[str] = None,
    on_qr: Optional[Any] = None,
    log: Optional[Any] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """扫码登录，返回 (qr_info, verified)。"""
    version = fetch_fast_login_version(client)
    uuid_value = uuid.uuid4().hex
    embedder_url, embedder_params = build_embedder_url(version, uuid_value)
    csrf = get_csrf_token(client, embedder_url)
    apply_data = qr_apply(client, csrf, embedder_url)
    st = str(apply_data["st"])
    short_link = bool(apply_data.get("qrShortLink"))
    qr_url = build_qr_url(st, embedder_params, short_link=short_link)
    try:
        png_path, svg_path = render_qr(qr_url, qr_out)
    except ValueError:
        # 链接过长时退回最小参数集
        qr_url = build_minimal_qr_url(st)
        png_path, svg_path = render_qr(qr_url, qr_out)

    if on_qr:
        on_qr({
            "url": qr_url,
            "png": str(png_path),
            "svg": str(svg_path),
            "st": st,
        })
    if log:
        log(f"请使用阿里云 App / 支付宝 / 钉钉扫描二维码: {png_path}")
        log("二维码有效期约 3 分钟，等待扫码确认...")

    deadline = time.monotonic() + timeout
    last_status = None
    success_statuses = {"SUCCESS", "AUTHORIZED"}
    pending_statuses = {"UNAUTHORIZED", "AUTHORIZING"}
    failed_statuses = {"FAILED", "INVALID", "ILLEGAL_ST", "CONCURRENT_CONTROL", "USER_IP_CHECK_FAILED"}
    validate_data: Dict[str, Any] = {}
    while time.monotonic() < deadline:
        data = qr_validate(client, csrf, st, embedder_url)
        validate_data = data
        status = str(data.get("status") or "").upper()
        if status != last_status:
            if log:
                if status in pending_statuses:
                    log("等待扫码..." if status == "UNAUTHORIZED" else "已扫码，请在手机上确认...")
                else:
                    log(f"二维码状态: {status or 'UNKNOWN'}")
            last_status = status
        if status in success_statuses:
            break
        if status in failed_statuses:
            raise LoginError(f"二维码登录失败: {status}")
        time.sleep(interval)
    else:
        raise LoginError("二维码登录超时")

    # 用 st 完成登录，拿到 .aliyun.com 登录 cookie
    st_login_url = ACCOUNT_BASE + "/login/st_login.htm?" + urllib.parse.urlencode({
        "yst": st,
        "oauth_callback": TINGWU_HOME,
    })
    follow_url(client, st_login_url, referer=embedder_url)
    verified = verify_login(client)
    qr_info = {
        "url": qr_url,
        "png": str(png_path),
        "svg": str(svg_path),
        "st": st,
        "status": last_status or "",
        "validate": validate_data,
    }
    return qr_info, verified


# ---------------------------------------------------------------------------
# 账号存储
# ---------------------------------------------------------------------------

def repo_root() -> Optional[Path]:
    root = _SCRIPT_DIR.parent.parent
    if (root / ".git").exists() or (root / "accounts").is_dir():
        return root
    return None


def default_accounts_path() -> Path:
    root = repo_root()
    if root and (root / "accounts").is_dir():
        return root / "accounts" / "tingwu.json"
    return Path.home() / ".config" / "tingwu-protocol-login" / "accounts.json"


def resolve_accounts_path(args: argparse.Namespace) -> Path:
    if getattr(args, "accounts_file", None):
        return Path(args.accounts_file).expanduser()
    env_path = os.environ.get("TINGWU_ACCOUNTS_FILE")
    if env_path:
        return Path(env_path).expanduser()
    return default_accounts_path()


def now_iso() -> str:
    tz = _dt.timezone(_dt.timedelta(hours=8))
    return _dt.datetime.now(tz).isoformat(timespec="seconds")


def load_accounts_file(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {"branch": "", "updated_at": "", "services": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise LoginError(f"账号文件格式错误: {path}") from exc
    if not isinstance(data, dict):
        raise LoginError(f"账号文件格式错误: {path}")
    data.setdefault("services", {})
    return data


def save_accounts_file(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(path.name + f".{secrets.token_hex(4)}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def current_branch() -> str:
    try:
        import subprocess
        out = subprocess.check_output(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=str(_SCRIPT_DIR),
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        return out
    except Exception:
        return ""


def build_account_fields(
    *,
    login_method: str,
    verified: Dict[str, Any],
    client: HttpClient,
    login_id: str = "",
) -> Dict[str, Any]:
    fields = extract_user_fields(verified)
    fields.update({
        "LOGIN_METHOD": login_method,
        "STATUS": "active",
        "UPDATED_AT": now_iso(),
        "COOKIES": dump_cookie_jar(client.cookie_jar),
    })
    if login_id:
        fields["LOGIN_ID"] = login_id
    cookie_header = "; ".join(
        f"{c.name}={c.value}" for c in client.cookie_jar
        if c.domain.endswith("aliyun.com") and c.value
    )
    if cookie_header:
        fields["COOKIE_HEADER"] = cookie_header
    return fields


def write_provision_out(path: Path, fields: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(path.name + f".{secrets.token_hex(4)}.tmp")
    tmp.write_text(json.dumps(fields, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def store_account(
    path: Path,
    *,
    label: str,
    login_method: str,
    verified: Dict[str, Any],
    client: HttpClient,
    login_id: str = "",
) -> Dict[str, Any]:
    fields = build_account_fields(
        login_method=login_method, verified=verified, client=client, login_id=login_id,
    )

    data = load_accounts_file(path)
    if not data.get("branch"):
        data["branch"] = current_branch()
    data["updated_at"] = now_iso()
    services = data.setdefault("services", {})
    service = services.setdefault(TENANT_NAME, {"accounts": []})
    accounts = service.setdefault("accounts", [])
    # 同名 label 覆盖；否则追加
    replaced = False
    for account in accounts:
        if account.get("label") == label:
            account["fields"] = fields
            replaced = True
            break
    if not replaced:
        accounts.append({"label": label, "fields": fields})
    save_accounts_file(path, data)
    return fields


def find_account(path: Path, label: Optional[str] = None) -> Tuple[Dict[str, Any], str]:
    data = load_accounts_file(path)
    service = (data.get("services") or {}).get(TENANT_NAME) or {}
    accounts = service.get("accounts") or []
    if not accounts:
        raise LoginError(f"没有找到 {TENANT_NAME} 账号记录: {path}")
    if label:
        for account in accounts:
            if account.get("label") == label:
                return account.get("fields") or {}, str(account.get("label"))
        raise LoginError(f"没有找到标签为 {label} 的账号")
    account = accounts[0]
    return account.get("fields") or {}, str(account.get("label") or "default")


def mask_login_id(value: str) -> str:
    if not value:
        return ""
    if "@" in value:
        local, _, domain = value.partition("@")
        return (local[:2] + "***@" + domain) if len(local) > 2 else ("***@" + domain)
    if len(value) <= 4:
        return value[:1] + "***"
    return value[:2] + "***" + value[-2:]


def save_session_cookie_jar(client: HttpClient, path: Path) -> None:
    """写出 curl 可读的 Netscape cookie jar；会话 cookie 的过期时间写 0。"""
    lines = [
        "# Netscape HTTP Cookie File",
        "# Generated by tingwu login.py",
        "",
    ]
    for cookie in client.cookie_jar:
        domain = cookie.domain
        include_subdomains = "TRUE" if domain.startswith(".") else "FALSE"
        secure = "TRUE" if cookie.secure else "FALSE"
        expires = int(cookie.expires) if cookie.expires else 0
        lines.append("\t".join([
            domain,
            include_subdomains,
            cookie.path or "/",
            secure,
            str(expires),
            cookie.name,
            cookie.value,
        ]))
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(path.name + f".{secrets.token_hex(4)}.tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def print_login_result(verified: Dict[str, Any], fields: Dict[str, str], accounts_path: Path,
                       label: str) -> None:
    uid = fields.get("USER_ID") or fields.get("ALIYUN_UID") or "-"
    aliyun_uid = fields.get("ALIYUN_UID") or "-"
    show_name = fields.get("SHOW_NAME") or "-"
    print("登录成功")
    print(f"  标签: {label}")
    print(f"  USER_ID: {uid}")
    print(f"  ALIYUN_UID: {aliyun_uid}")
    print(f"  SHOW_NAME: {show_name}")
    print(f"  账号文件: {accounts_path}")


def try_reuse_saved_session(
    accounts_path: Path,
    label: Optional[str],
    *,
    timeout: float = 30.0,
    debug: bool = False,
) -> Optional[Tuple[HttpClient, Dict[str, Any], Dict[str, Any], str]]:
    """尝试复用账号文件里保存的 cookie；有效时返回 (client, verified, fields, label)。"""
    if not accounts_path.exists():
        return None
    try:
        fields, found_label = find_account(accounts_path, label)
    except LoginError:
        return None
    cookies = fields.get("COOKIES") or []
    if not cookies:
        return None
    client = HttpClient(
        cookie_jar=load_cookie_jar(cookies),
        timeout=timeout,
        debug=debug,
    )
    try:
        verified = verify_login(client)
    except LoginError:
        return None
    return client, verified, fields, found_label


def maybe_provision_out(
    args: argparse.Namespace,
    *,
    login_method: str,
    verified: Dict[str, Any],
    client: HttpClient,
    login_id: str = "",
) -> None:
    target = getattr(args, "provision_out", None)
    if not target:
        return
    fields = build_account_fields(
        login_method=login_method, verified=verified, client=client, login_id=login_id,
    )
    write_provision_out(Path(target).expanduser(), fields)
    print(f"  provision-out: {target}")


def save_tingwu_ticket(
    client: HttpClient,
    path: Optional[Path] = None,
    *,
    source: str = "protocol-login",
) -> Path:
    """把 login_aliyunid_ticket 写入 tingwu-python SDK 的 Ticket 缓存格式。"""
    value = get_cookie(client.cookie_jar, TINGWU_TICKET_COOKIE)
    if not value:
        raise LoginError(f"未找到 {TINGWU_TICKET_COOKIE} cookie")
    target = path if path is not None else DEFAULT_TICKET_FILE
    payload = {
        "value": value,
        "issued_at": None,
        "obtained_at": time.time(),
        "source": source,
        "extra_cookies": {},
    }
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = target.with_name(target.name + f".{secrets.token_hex(4)}.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(target)
    return target


def maybe_save_ticket(args: argparse.Namespace, client: HttpClient, login_method: str) -> None:
    if getattr(args, "no_ticket_out", False):
        return
    target_arg = getattr(args, "ticket_out", None)
    target = Path(target_arg).expanduser() if target_arg else None
    try:
        saved = save_tingwu_ticket(
            client, target, source=f"protocol-login-{login_method}",
        )
    except LoginError as exc:
        print(f"  ticket 未写入: {exc}", file=sys.stderr)
        return
    print(f"  ticket 已写入: {saved}")


def finalize_login_result(
    args: argparse.Namespace,
    *,
    accounts_path: Path,
    client: HttpClient,
    verified: Dict[str, Any],
    login_method: str,
    label: str,
    login_id: str = "",
    reused: bool = False,
) -> int:
    fields = extract_user_fields(verified)
    if args.no_save:
        print_login_result(verified, fields, accounts_path, label)
        print("  （--no-save，未写入账号文件）")
    else:
        fields = store_account(
            accounts_path, label=label, login_method=login_method,
            verified=verified, client=client, login_id=login_id,
        )
        print_login_result(verified, fields, accounts_path, label)
    if reused:
        print("  （复用已保存的 cookie，未重新登录）")
    maybe_save_ticket(args, client, login_method)
    maybe_provision_out(
        args, login_method=login_method, verified=verified,
        client=client, login_id=login_id,
    )
    if getattr(args, "cookie_jar", None):
        save_session_cookie_jar(client, Path(args.cookie_jar).expanduser())
        print(f"  cookie jar: {args.cookie_jar}")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _read_password(args: argparse.Namespace) -> str:
    if args.password:
        return args.password
    if getattr(args, "password_stdin", False):
        line = sys.stdin.readline()
        if not line:
            raise LoginError("标准输入没有密码")
        return line.rstrip("\r\n")
    env_pw = os.environ.get("TINGWU_PASSWORD") or os.environ.get("ALIYUN_PASSWORD")
    if env_pw:
        return env_pw
    if sys.stdin.isatty():
        return getpass.getpass("阿里云登录密码（不回显）> ")
    raise LoginError("缺少登录密码，请使用 --password、--password-stdin 或环境变量 TINGWU_PASSWORD")


def _cmd_password(args: argparse.Namespace) -> int:
    accounts_path = resolve_accounts_path(args)
    if not args.relogin:
        reused = try_reuse_saved_session(
            accounts_path, args.label, timeout=args.timeout, debug=args.debug,
        )
        if reused:
            client, verified, fields, label = reused
            return finalize_login_result(
                args, accounts_path=accounts_path, client=client, verified=verified,
                login_method=str(fields.get("LOGIN_METHOD") or "password"),
                label=label, login_id=str(fields.get("LOGIN_ID") or ""), reused=True,
            )
    account = args.account or os.environ.get("TINGWU_ACCOUNT") or os.environ.get("ALIYUN_LOGIN_ID")
    if not account:
        raise LoginError("缺少登录账号，请使用 --account 或环境变量 TINGWU_ACCOUNT")
    password = _read_password(args)
    client = HttpClient(timeout=args.timeout, debug=args.debug)
    state, data = password_login(client, account, password, keep_login=args.keep_login)
    complete_login(client, state, data)
    verified = verify_login(client)
    return finalize_login_result(
        args, accounts_path=accounts_path, client=client, verified=verified,
        login_method="password", label=args.label, login_id=account,
    )


def _cmd_qr(args: argparse.Namespace) -> int:
    accounts_path = resolve_accounts_path(args)
    if not args.relogin:
        reused = try_reuse_saved_session(
            accounts_path, args.label, timeout=args.timeout, debug=args.debug,
        )
        if reused:
            client, verified, fields, label = reused
            return finalize_login_result(
                args, accounts_path=accounts_path, client=client, verified=verified,
                login_method=str(fields.get("LOGIN_METHOD") or "qr"),
                label=label, login_id=str(fields.get("LOGIN_ID") or ""), reused=True,
            )
    client = HttpClient(timeout=args.timeout, debug=args.debug)

    def log(message: str) -> None:
        print(message, file=sys.stderr, flush=True)

    def on_qr(info: Dict[str, Any]) -> None:
        print(f"二维码已生成: {info['png']}", flush=True)
        if args.show_url:
            print(f"二维码内容: {info['url']}", flush=True)

    qr_info, verified = qr_login(
        client,
        timeout=args.qr_timeout,
        interval=args.interval,
        qr_out=args.qr_out,
        on_qr=on_qr,
        log=log,
    )
    return finalize_login_result(
        args, accounts_path=accounts_path, client=client, verified=verified,
        login_method="qr", label=args.label,
    )


def _cmd_sms(args: argparse.Namespace) -> int:
    accounts_path = resolve_accounts_path(args)
    if not args.relogin:
        reused = try_reuse_saved_session(
            accounts_path, args.label, timeout=args.timeout, debug=args.debug,
        )
        if reused:
            client, verified, fields, label = reused
            return finalize_login_result(
                args, accounts_path=accounts_path, client=client, verified=verified,
                login_method=str(fields.get("LOGIN_METHOD") or "sms"),
                label=label, login_id=str(fields.get("LOGIN_ID") or ""), reused=True,
            )
    if not args.phone:
        raise LoginError("缺少手机号，请使用 --phone")
    client = HttpClient(timeout=args.timeout, debug=args.debug)
    state = fetch_login_page(
        client,
        app_entrance=APP_ENTRANCE_SMS,
        login_method="sms_login",
        register_method="mobile_login2reg",
    )
    if not args.code:
        sms_send(client, state, args.phone)
        if sys.stdin.isatty():
            code = input("短信验证码> ").strip()
        else:
            code = sys.stdin.readline().strip()
            if not code:
                raise LoginError("已发送验证码，请通过 --code 传入验证码")
    else:
        code = args.code
    data = sms_login(client, state, args.phone, code)
    complete_login(client, state, data)
    verified = verify_login(client)
    return finalize_login_result(
        args, accounts_path=accounts_path, client=client, verified=verified,
        login_method="sms", label=args.label, login_id=args.phone,
    )


def _cmd_check(args: argparse.Namespace) -> int:
    accounts_path = resolve_accounts_path(args)
    fields, label = find_account(accounts_path, args.label)
    cookies = fields.get("COOKIES") or []
    client = HttpClient(cookie_jar=load_cookie_jar(cookies), timeout=args.timeout, debug=args.debug)
    try:
        verified = verify_login(client)
    except LoginError:
        fields["STATUS"] = "expired"
        fields["UPDATED_AT"] = now_iso()
        data = load_accounts_file(accounts_path)
        for account in ((data.get("services") or {}).get(TENANT_NAME) or {}).get("accounts", []):
            if account.get("label") == label:
                account["fields"] = fields
        save_accounts_file(accounts_path, data)
        print(f"登录态已失效: {label}")
        return 1
    new_fields = extract_user_fields(verified)
    fields.update(new_fields)
    fields["STATUS"] = "active"
    fields["UPDATED_AT"] = now_iso()
    data = load_accounts_file(accounts_path)
    for account in ((data.get("services") or {}).get(TENANT_NAME) or {}).get("accounts", []):
        if account.get("label") == label:
            account["fields"] = fields
    data["updated_at"] = now_iso()
    save_accounts_file(accounts_path, data)
    print(f"登录态有效: {label} (USER_ID={fields.get('USER_ID') or '-'}, ALIYUN_UID={fields.get('ALIYUN_UID') or '-'})")
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    accounts_path = resolve_accounts_path(args)
    data = load_accounts_file(accounts_path)
    service = (data.get("services") or {}).get(TENANT_NAME) or {}
    accounts = service.get("accounts") or []
    if not accounts:
        print(f"没有账号记录: {accounts_path}")
        return 0
    for account in accounts:
        fields = account.get("fields") or {}
        print(
            f"{account.get('label') or 'default'}: "
            f"method={fields.get('LOGIN_METHOD') or '-'} "
            f"status={fields.get('STATUS') or '-'} "
            f"user_id={fields.get('USER_ID') or '-'} "
            f"aliyun_uid={fields.get('ALIYUN_UID') or '-'} "
            f"updated_at={fields.get('UPDATED_AT') or '-'}"
        )
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    accounts_path = resolve_accounts_path(args)
    fields, label = find_account(accounts_path, args.label)
    cookies = fields.get("COOKIES") or []
    if args.format == "json":
        output = json.dumps(cookies, ensure_ascii=False, indent=2)
        if args.out:
            Path(args.out).expanduser().write_text(output + "\n", encoding="utf-8")
        else:
            print(output)
    else:
        client = HttpClient(cookie_jar=load_cookie_jar(cookies))
        out = Path(args.out).expanduser() if args.out else Path(f"tingwu-{label}.cookies.txt")
        save_session_cookie_jar(client, out)
        print(f"cookie jar 已写入: {out}")
    return 0


def _cmd_probe(args: argparse.Namespace) -> int:
    client = HttpClient(timeout=args.timeout, debug=args.debug)
    version = fetch_fast_login_version(client)
    print(f"fast_login_version: {version}")
    state = fetch_login_page(client)
    print(f"login_page: {state.page_url}")
    print(f"rsa_bits: {int(state.rsa_modulus, 16).bit_length()}")
    print(f"csrf: {state.csrf[:6]}...")
    print(f"login_types: {json.dumps(state.view_config.get('loginTypes'), ensure_ascii=False)}")
    print(f"api: {json.dumps(state.api, ensure_ascii=False)}")
    print(f"return_url: {state.login_form_data.get('returnUrl', '')[:120]}...")
    return 0


def _cmd_checkin(args: argparse.Namespace) -> int:
    accounts_path = resolve_accounts_path(args)
    client: Optional[HttpClient] = None
    try:
        fields, _label = find_account(accounts_path, args.label)
        cookies = fields.get("COOKIES") or []
        if cookies:
            client = HttpClient(
                cookie_jar=load_cookie_jar(cookies),
                timeout=args.timeout,
                debug=args.debug,
            )
    except LoginError:
        client = None
    if client is None:
        ticket_path = Path(args.ticket_file).expanduser() if args.ticket_file else None
        client = client_from_ticket_file(ticket_path, timeout=args.timeout, debug=args.debug)
    if client is None:
        raise LoginError("未找到已保存的 cookie 或 ticket，请先运行 login.py login 或 qr")

    data = gain_daily(client)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    max_seconds = int(data.get("maxTimeFlow") or 0)
    print(f"签到日期: {data.get('gainDate') or data.get('currentDate') or '-'}")
    print(f"今日已领: {data.get('isAlreadyGain')}")
    print(f"连续签到: {data.get('count')} 天")
    print(f"时长上限: {max_seconds // 3600} 小时")
    if data.get("exceedMaxTimeFlow"):
        print("提示: 当前时长已达上限")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="通义听悟（tingwu.aliyun.com）协议登录工具",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--accounts-file", default=None, help="账号 JSON 文件路径")
        p.add_argument("--timeout", type=float, default=30.0, help="HTTP 超时秒数")
        p.add_argument("--debug", action="store_true", help="输出请求 URL 调试信息")

    p_pwd = sub.add_parser("password", aliases=["pwd", "login"], help="账号密码登录")
    add_common(p_pwd)
    p_pwd.add_argument("--account", default=None, help="阿里云账号名/手机号/邮箱")
    p_pwd.add_argument("--password", default=None, help="登录密码（不推荐写在命令行）")
    p_pwd.add_argument("--password-stdin", action="store_true", help="从标准输入读取密码")
    p_pwd.add_argument("--keep-login", action="store_true", help="勾选保持登录")
    p_pwd.add_argument("--label", default="default", help="账号标签")
    p_pwd.add_argument("--relogin", "--force-login", dest="relogin", action="store_true",
                       help="忽略已保存的 cookie，强制重新登录")
    p_pwd.add_argument("--no-save", action="store_true", help="不写入账号文件")
    p_pwd.add_argument("--cookie-jar", default=None, help="额外导出 Netscape cookie jar")
    p_pwd.add_argument("--provision-out", default=None, help="把账号字段与 cookie 写入 0600 JSON")
    p_pwd.add_argument("--ticket-out", default=None, help="tingwu-python ticket 路径（默认 ~/.tingwu/ticket.json）")
    p_pwd.add_argument("--no-ticket-out", action="store_true", help="不写入 tingwu-python ticket")
    p_pwd.set_defaults(func=_cmd_password)

    p_qr = sub.add_parser("qr", help="扫码登录（阿里云 App / 支付宝 / 钉钉）")
    add_common(p_qr)
    p_qr.add_argument("--label", default="default", help="账号标签")
    p_qr.add_argument("--relogin", "--force-login", dest="relogin", action="store_true",
                      help="忽略已保存的 cookie，强制重新扫码")
    p_qr.add_argument("--qr-timeout", type=float, default=180.0, help="等待扫码超时秒数")
    p_qr.add_argument("--interval", type=float, default=1.5, help="轮询间隔秒数")
    p_qr.add_argument("--qr-out", default=None, help="二维码 PNG 输出路径")
    p_qr.add_argument("--show-url", action="store_true", help="打印二维码内容 URL")
    p_qr.add_argument("--no-save", action="store_true", help="不写入账号文件")
    p_qr.add_argument("--cookie-jar", default=None, help="额外导出 Netscape cookie jar")
    p_qr.add_argument("--provision-out", default=None, help="把账号字段与 cookie 写入 0600 JSON")
    p_qr.add_argument("--ticket-out", default=None, help="tingwu-python ticket 路径（默认 ~/.tingwu/ticket.json）")
    p_qr.add_argument("--no-ticket-out", action="store_true", help="不写入 tingwu-python ticket")
    p_qr.set_defaults(func=_cmd_qr)

    p_sms = sub.add_parser("sms", help="手机号短信登录")
    add_common(p_sms)
    p_sms.add_argument("--phone", default=None, help="手机号（复用已保存 cookie 时可省略）")
    p_sms.add_argument("--code", default=None, help="短信验证码（不传则先发送并交互输入）")
    p_sms.add_argument("--label", default="default", help="账号标签")
    p_sms.add_argument("--relogin", "--force-login", dest="relogin", action="store_true",
                       help="忽略已保存的 cookie，强制重新登录")
    p_sms.add_argument("--no-save", action="store_true", help="不写入账号文件")
    p_sms.add_argument("--cookie-jar", default=None, help="额外导出 Netscape cookie jar")
    p_sms.add_argument("--provision-out", default=None, help="把账号字段与 cookie 写入 0600 JSON")
    p_sms.add_argument("--ticket-out", default=None, help="tingwu-python ticket 路径（默认 ~/.tingwu/ticket.json）")
    p_sms.add_argument("--no-ticket-out", action="store_true", help="不写入 tingwu-python ticket")
    p_sms.set_defaults(func=_cmd_sms)

    p_check = sub.add_parser("check", help="校验已保存登录态")
    add_common(p_check)
    p_check.add_argument("--label", default=None, help="账号标签")
    p_check.set_defaults(func=_cmd_check)

    p_list = sub.add_parser("list", help="列出已保存账号（不输出 cookie）")
    add_common(p_list)
    p_list.set_defaults(func=_cmd_list)

    p_export = sub.add_parser("export", help="导出 cookie")
    add_common(p_export)
    p_export.add_argument("--label", default=None, help="账号标签")
    p_export.add_argument("--format", choices=["netscape", "json"], default="netscape")
    p_export.add_argument("--out", default=None, help="输出路径")
    p_export.set_defaults(func=_cmd_export)

    p_probe = sub.add_parser("probe", help="探测登录页参数（不执行登录）")
    add_common(p_probe)
    p_probe.set_defaults(func=_cmd_probe)

    p_checkin = sub.add_parser("checkin", aliases=["signin"], help="每日签到（复用已保存 cookie / ticket）")
    add_common(p_checkin)
    p_checkin.add_argument("--label", default=None, help="账号标签")
    p_checkin.add_argument("--ticket-file", default=None, help="ticket 文件路径（默认 ~/.tingwu/ticket.json）")
    p_checkin.add_argument("--json", action="store_true", help="输出 JSON")
    p_checkin.set_defaults(func=_cmd_checkin)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except LoginError as exc:
        print(f"登录失败: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("已取消", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
