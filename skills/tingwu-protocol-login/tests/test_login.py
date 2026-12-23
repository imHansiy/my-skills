#!/usr/bin/env python3
"""通义听悟协议登录工具单元测试（仅标准库）。"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
sys.path.insert(0, str(_HERE.parent / "scripts"))

import login  # noqa: E402
import qr  # noqa: E402

# 仅用于测试 RSA PKCS#1 v1.5 填充的 1023-bit 测试密钥对
_TEST_P = 0xB21A99D32B012833E3C562C99FE09A07F8F891DB59A5649CD3A8E9C9230BFE5765F257BFD66EEDFF62DFC8C06BF30435164DC7D2772D106D3352E62FAC7D463D
_TEST_Q = 0xA8409E334437A094BF841118E8526660776F00B91985DB86F62A9EF991155CF78B2D58BC32C8444698468F348A740077D15207D2464E31A8ECD442E900445B21
_TEST_N = _TEST_P * _TEST_Q
_TEST_E = 65537
_TEST_D = pow(_TEST_E, -1, (_TEST_P - 1) * (_TEST_Q - 1))


class RsaTest(unittest.TestCase):
    def test_rsa_pkcs1_v15_roundtrip(self) -> None:
        message = "P@ssw0rd-测试-123"
        cipher_hex = login.rsa_encrypt_pkcs1_v15(message, format(_TEST_N, "x"), format(_TEST_E, "x"))
        cipher = int(cipher_hex, 16)
        k = (_TEST_N.bit_length() + 7) // 8
        em = pow(cipher, _TEST_D, _TEST_N).to_bytes(k, "big")
        self.assertEqual(em[:2], b"\x00\x02")
        sep = em.index(b"\x00", 2)
        self.assertGreaterEqual(sep - 2, 8)
        self.assertEqual(em[sep + 1:].decode("utf-8"), message)
        # JSEncrypt 输出十六进制长度保证为偶数
        self.assertEqual(len(cipher_hex) % 2, 0)


class ParsingTest(unittest.TestCase):
    def test_parse_json_assignment(self) -> None:
        html = (
            "<script>window.viewConfig = {\"rsaModulus\":\"ab\",\"nested\":{\"a\":1}};\n"
            "window.viewData = {\"loginFormData\":{\"_csrf\":\"tok\"}};\n</script>"
        )
        view_config = login.parse_json_assignment(html, "viewConfig")
        view_data = login.parse_json_assignment(html, "viewData")
        self.assertEqual(view_config["nested"]["a"], 1)
        self.assertEqual(view_data["loginFormData"]["_csrf"], "tok")

    def test_parse_meta_content(self) -> None:
        html = '<meta name="eagleeye-trace" content="trace-123">'
        self.assertEqual(login.parse_meta_content(html, "eagleeye-trace"), "trace-123")

    def test_extract_js_redirect_variable(self) -> None:
        html = 'var _url = "https://tingwu.aliyun.com/home"; location.replace(_url);'
        self.assertEqual(
            login.extract_js_redirect(html, "https://account.aliyun.com/login/st_login.htm"),
            "https://tingwu.aliyun.com/home",
        )

    def test_extract_js_redirect_direct(self) -> None:
        html = 'location.href = "/login/login.htm?x=1";'
        self.assertEqual(
            login.extract_js_redirect(html, "https://account.aliyun.com/login/st_login.htm"),
            "https://account.aliyun.com/login/login.htm?x=1",
        )

    def test_extract_js_cookies(self) -> None:
        html = 'document.cookie = "login_aliyunid=abc%40example.com; domain=.aliyun.com; path=/; secure";'
        cookies = login.extract_js_cookies(html, "https://account.aliyun.com/login/x.htm")
        self.assertEqual(len(cookies), 1)
        cookie = cookies[0]
        self.assertEqual(cookie["name"], "login_aliyunid")
        self.assertEqual(cookie["value"], "abc%40example.com")
        self.assertEqual(cookie["domain"], ".aliyun.com")
        self.assertEqual(cookie["path"], "/")
        self.assertTrue(cookie["secure"])

    def test_cookie_roundtrip(self) -> None:
        import http.cookiejar

        jar = http.cookiejar.CookieJar()
        login.add_cookie(jar, "login_aliyunid", "user", ".aliyun.com", "/", False, 2000000000)
        dumped = login.dump_cookie_jar(jar)
        loaded = login.load_cookie_jar(dumped)
        self.assertEqual(login.get_cookie(loaded, "login_aliyunid"), "user")
        self.assertEqual(loaded._cookies[".aliyun.com"]["/"]["login_aliyunid"].domain, ".aliyun.com")

    def test_parse_home_user(self) -> None:
        html = """<script>window._USER_ = {
            avatarUrl: "https://img/x.png",
            showName: "测试用户",
            userId: "u-1",
            aliyunUid: "123456",
        }</script>"""
        user = login.parse_home_user(html)
        self.assertEqual(user["userId"], "u-1")
        self.assertEqual(user["aliyunUid"], "123456")


class UrlTest(unittest.TestCase):
    def test_build_havana_login_url(self) -> None:
        url = login.build_havana_login_url()
        self.assertIn("passport.aliyun.com/havanaone/login/login.htm?", url)
        self.assertIn("appName=gpt", url)
        self.assertIn("appEntrance=tingwu", url)
        self.assertIn("login_method%3Dpwd_login", url)  # returnUrl 被二次编码
        self.assertIn("redirectType=iframeRedirect", url)

    def test_build_havana_login_url_sms(self) -> None:
        url = login.build_havana_login_url(
            app_entrance=login.APP_ENTRANCE_SMS,
            login_method="sms_login",
            register_method="mobile_login2reg",
        )
        self.assertIn("appEntrance=tingwu_sms", url)
        self.assertIn("login_method%3Dsms_login", url)
        self.assertIn("register_method%3Dmobile_login2reg", url)

    def test_build_login_aliyun_url(self) -> None:
        data = {
            "st": "st-value",
            "stEncrypt": "enc-value",
            "action": "login",
            "resultCode": 100,
            "loginType": "pwd",
            "returnUrl": "https://account.aliyun.com/login/login_aliyun?x=1",
        }
        url = login.build_login_aliyun_url(data)
        self.assertTrue(url.startswith("https://account.aliyun.com/login/login_aliyun.htm?"))
        self.assertIn("action=login", url)
        self.assertIn("st=st-value", url)
        self.assertIn("stEncrypt=enc-value", url)
        self.assertIn("havanaSt=st-value", url)
        self.assertIn("havanaStEncrypt=enc-value", url)
        self.assertIn("loginType=pwd", url)
        self.assertNotIn("stEncrypt=enc-value&havanaStEncrypt=enc-value&st=", url)  # 不应重复 st
        self.assertIn("bizPassParams=", url)

    def test_login_success_detection(self) -> None:
        self.assertFalse(login._looks_like_login_success({"titleMsg": "该账号不存在", "resultCode": 100}))
        self.assertTrue(login._looks_like_login_success({"st": "x", "resultCode": 100}))
        self.assertTrue(login._looks_like_login_success({"iframeRedirectUrl": "https://x", "resultCode": 100}))
        self.assertFalse(login._looks_like_login_success({"resultCode": 100}))

    def test_extract_user_fields(self) -> None:
        verified = {"data": {"userId": "u1", "aliyunUid": "a1", "showName": "nick",
                             "avatarUrl": "https://img/a.png"}}
        fields = login.extract_user_fields(verified)
        self.assertEqual(fields["USER_ID"], "u1")
        self.assertEqual(fields["ALIYUN_UID"], "a1")
        self.assertEqual(fields["SHOW_NAME"], "nick")
        self.assertEqual(fields["AVATAR_URL"], "https://img/a.png")

    def test_extract_user_fields_tingwu_shape(self) -> None:
        verified = {"data": {
            "userId": 44722,
            "accountUserId": 69599,
            "aliyunUserId": "1227958140834021",
            "aliyunUserName": "nick",
            "userAvatarUrl": "https://img/home.png",
            "avatarUrl": "https://img/tw.png",
            "accountId": "zGwId4b4IJML",
            "accountType": 4,
        }}
        fields = login.extract_user_fields(verified)
        self.assertEqual(fields["USER_ID"], "44722")
        self.assertEqual(fields["ACCOUNT_USER_ID"], "69599")
        self.assertEqual(fields["ALIYUN_UID"], "1227958140834021")
        self.assertEqual(fields["SHOW_NAME"], "nick")
        self.assertEqual(fields["AVATAR_URL"], "https://img/home.png")
        self.assertEqual(fields["ACCOUNT_ID"], "zGwId4b4IJML")
        self.assertEqual(fields["ACCOUNT_TYPE"], "4")

    def test_netscape_export_writes_session_expiry_zero(self) -> None:
        import tempfile

        client = login.HttpClient()
        login.add_cookie(client.cookie_jar, "login_aliyunid_ticket", "ticket", ".aliyun.com")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cookies.txt"
            login.save_session_cookie_jar(client, path)
            lines = [line for line in path.read_text(encoding="utf-8").splitlines()
                     if line and not line.startswith("#")]
            self.assertEqual(len(lines), 1)
            parts = lines[0].split("\t")
            self.assertEqual(parts[0], ".aliyun.com")
            self.assertEqual(parts[4], "0")
            self.assertEqual(parts[5], "login_aliyunid_ticket")

    def test_save_tingwu_ticket(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ticket.json"
            client = login.HttpClient()
            login.add_cookie(
                client.cookie_jar, "login_aliyunid_ticket", "ticket-value", ".aliyun.com",
            )
            saved = login.save_tingwu_ticket(client, path, source="protocol-login-qr")
            self.assertEqual(saved, path)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["value"], "ticket-value")
            self.assertIsNone(data["issued_at"])
            self.assertEqual(data["source"], "protocol-login-qr")
            self.assertEqual(data["extra_cookies"], {})
            self.assertIsInstance(data["obtained_at"], float)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(login.LoginError):
                login.save_tingwu_ticket(login.HttpClient(), path)

    def test_try_reuse_saved_session(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "accounts.json"
            client = login.HttpClient()
            login.add_cookie(client.cookie_jar, "login_aliyunid_ticket", "ticket", ".aliyun.com")
            login.store_account(
                path, label="default", login_method="qr",
                verified={"data": {"userId": 44722, "aliyunUserId": "122"}},
                client=client,
            )
            fresh = {"data": {
                "userId": 44722, "aliyunUserId": "122", "aliyunUserName": "nick",
            }}
            with mock.patch.object(login, "verify_login", return_value=fresh):
                reused = login.try_reuse_saved_session(path, "default")
            self.assertIsNotNone(reused)
            assert reused is not None
            reused_client, verified, fields, label = reused
            self.assertEqual(label, "default")
            self.assertEqual(verified["data"]["aliyunUserName"], "nick")
            self.assertEqual(
                login.get_cookie(reused_client.cookie_jar, "login_aliyunid_ticket"),
                "ticket",
            )
            with mock.patch.object(login, "verify_login", side_effect=login.LoginError("expired")):
                self.assertIsNone(login.try_reuse_saved_session(path, "default"))
            self.assertIsNone(login.try_reuse_saved_session(path, "missing"))
            self.assertIsNone(login.try_reuse_saved_session(Path(tmp) / "none.json", "default"))


class LocalServerTest(unittest.TestCase):
    """用本地 HTTP 服务验证 JS cookie / JS 跳转 / HTTP 重定向处理。"""

    def setUp(self) -> None:
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):  # noqa: A003
                pass

            def do_GET(self):  # noqa: N802
                if self.path == "/login_aliyun.htm":
                    body = (
                        "<html><script>"
                        'document.cookie = "login_aliyunid=alice; domain=127.0.0.1; path=/";'
                        'location.replace("/done");'
                        "</script></html>"
                    ).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif self.path == "/set-cookie":
                    self.send_response(302)
                    self.send_header("Location", "/done")
                    self.send_header("Set-Cookie", "login_aliyunid_pk=12345; Path=/")
                    self.end_headers()
                elif self.path == "/done":
                    body = b"ok"
                    self.send_response(200)
                    self.send_header("Content-Type", "text/plain")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def do_POST(self):  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                if self.path.startswith("/api/subscription/equity/gainEquity"):
                    request_body = json.loads(raw.decode("utf-8")) if raw else {}
                    self.server.last_checkin_body = request_body  # type: ignore[attr-defined]
                    body = json.dumps({
                        "success": True,
                        "code": "0",
                        "message": "success",
                        "data": {
                            "equityType": "daily_sign_in",
                            "equityCode": "every_day",
                            "gainDate": "2026-12-23",
                            "count": 68,
                            "maxTimeFlow": 1440000,
                            "timeFlow": 0,
                            "isAlreadyGain": True,
                            "exceedMaxTimeFlow": False,
                        },
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def test_follow_url_js_cookie_and_js_redirect(self) -> None:
        client = login.HttpClient()
        resp = login.follow_url(client, self.base + "/login_aliyun.htm")
        self.assertEqual(resp.url, self.base + "/done")
        self.assertEqual(login.get_cookie(client.cookie_jar, "login_aliyunid"), "alice")

    def test_follow_url_http_redirect_and_set_cookie(self) -> None:
        client = login.HttpClient()
        resp = login.follow_url(client, self.base + "/set-cookie")
        self.assertEqual(resp.url, self.base + "/done")
        self.assertEqual(login.get_cookie(client.cookie_jar, "login_aliyunid_pk"), "12345")

    def test_gain_daily_posts_expected_body(self) -> None:
        client = login.HttpClient()
        with mock.patch.object(login, "TINGWU_BASE", self.base), \
                mock.patch.object(login, "TINGWU_HOME", self.base + "/home"):
            data = login.gain_daily(client)
        self.assertEqual(data["count"], 68)
        self.assertTrue(data["isAlreadyGain"])
        self.assertEqual(data["maxTimeFlow"], 1440000)
        self.assertEqual(self.server.last_checkin_body, {  # type: ignore[attr-defined]
            "equityType": "daily_sign_in",
            "equityCode": "every_day",
        })

    def test_complete_login_follows_iframe_redirect_url(self) -> None:
        client = login.HttpClient()
        state = login.LoginPageState(
            page_url=self.base + "/login.htm",
            view_config={},
            view_data={},
            trace_id="",
            csrf="",
        )
        data = {"iframeRedirect": True, "iframeRedirectUrl": self.base + "/login_aliyun.htm"}
        resp = login.complete_login(client, state, data)
        self.assertEqual(resp.url, self.base + "/done")
        self.assertEqual(login.get_cookie(client.cookie_jar, "login_aliyunid"), "alice")


class QrTest(unittest.TestCase):
    def test_qr_hello_world(self) -> None:
        code = qr.encode("HELLO WORLD")
        self.assertEqual(code.version, 1)
        self.assertEqual(code.size, 21)
        bits = "".join("1" if cell else "0" for row in code.modules for cell in row)
        self.assertEqual(
            hashlib.sha256(bits.encode()).hexdigest(),
            "f516d851861750f4deffb7514598d7058ab57a40b130409930189536174c89aa",
        )

    def test_qr_url_vector(self) -> None:
        text = (
            "https://account.aliyun.com/login/uni_qr_login.htm?check_ua=&yst=test123"
            "&isTracing=true&ft=m_alipay_qr&ignoreRam=true"
        )
        code = qr.encode(text)
        self.assertEqual(code.version, 7)
        self.assertEqual(code.size, 45)
        bits = "".join("1" if cell else "0" for row in code.modules for cell in row)
        self.assertEqual(
            hashlib.sha256(bits.encode()).hexdigest(),
            "d570e6f1485c05a6b58ac84db2b0e4652844d65cd8d6667b4aad2218e1d4499a",
        )

    def test_qr_format_and_function_patterns(self) -> None:
        code = qr.encode("HELLO WORLD")
        modules = code.modules
        size = code.size
        # 左上定位图形
        for y in range(7):
            for x in range(7):
                expected = max(abs(x - 3), abs(y - 3)) != 2
                self.assertEqual(modules[y][x], expected)
        # 暗模块
        self.assertTrue(modules[size - 8][8])
        # 时序图形
        for i in range(8, size - 8):
            self.assertEqual(modules[6][i], i % 2 == 0)
            self.assertEqual(modules[i][6], i % 2 == 0)

    def test_rs_remainder_zero_for_valid_block(self) -> None:
        data = list(b"HELLO WORLD")
        divisor = qr._rs_divisor(10)
        ecc = qr._rs_remainder(data, divisor)
        self.assertEqual(qr._rs_remainder(data + ecc, divisor), [0] * 10)

    def test_qr_png_and_svg(self) -> None:
        import tempfile

        code = qr.encode("https://example.com/login")
        with tempfile.TemporaryDirectory() as tmp:
            png_path = qr.write_png(Path(tmp) / "a.png", code)
            svg_path = qr.write_svg(Path(tmp) / "a.svg", code)
            self.assertTrue(png_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertIn("<svg", svg_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
