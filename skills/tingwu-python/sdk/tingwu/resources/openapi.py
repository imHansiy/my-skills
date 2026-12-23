"""OpenAPI / OAuth2 授权与开放接口。

包含两部分：

1. :class:`OpenApiResource` —— 挂在 :class:`TingwuClient` 上，用听悟登录 cookie
   调用 ``/openapi/oauth2/authorize`` 生成第三方授权跳转地址。
2. :class:`OpenApiClient` —— 使用第三方应用拿到的 ``transToken``（Bearer）调用
   ``/openapi/v1/*`` 开放接口。
"""

from __future__ import annotations

from typing import Any, Mapping, Optional, Sequence

from ..auth import DEFAULT_UA
from ..exceptions import APIError, AuthError, HTTPError


class OpenApiResource:
    """OAuth2 授权（挂在 TingwuClient 上，使用 cookie 登录态）。"""

    def __init__(self, client: Any) -> None:
        self._c = client

    def authorize(
        self,
        client_id: str,
        scope: Optional[Sequence[str]] = None,
    ) -> Any:
        """同意授权，返回包含 ``redirectUri`` 的数据。

        Args:
            client_id: 第三方应用的 client_id（来自授权页 ``window._OPENAUTH_CLIENT_``）。
            scope: 授权范围列表，如 ``["user:base", "trans:read"]``。

        Returns:
            服务端 ``data``，通常含 ``redirectUri``。
        """
        url = f"{self._c.base_url}/openapi/oauth2/authorize"
        data = [("client_id", client_id)]
        for item in scope or []:
            data.append(("scope", item))
        headers = self._c._headers(
            {"Content-Type": "application/x-www-form-urlencoded"}
        )
        r = self._c.session.post(
            url, data=data, headers=headers, timeout=self._c.timeout
        )
        if r.status_code in (401, 403):
            raise AuthError("登录状态失效，请重新登录", payload=r.text[:500])
        if not (200 <= r.status_code < 300):
            raise HTTPError(r.status_code, r.text[:300], url=url)
        try:
            body = r.json()
        except ValueError as exc:
            raise APIError(f"响应不是 JSON：{r.text[:200]}", payload=r.text[:500]) from exc
        if isinstance(body, dict) and body.get("success") is False:
            raise APIError(
                body.get("message") or "授权失败",
                code=str(body["code"]) if body.get("code") is not None else None,
                request_id=body.get("requestId"),
                payload=body,
            )
        if isinstance(body, dict):
            return body.get("data", body)
        return body


class OpenApiClient:
    """使用 ``transToken`` 调用听悟开放接口 ``/openapi/v1/*``。

    Example:
        >>> api = OpenApiClient("<transToken>")
        >>> api.user_info(["aliyunUid"])
    """

    def __init__(
        self,
        trans_token: str,
        *,
        base_url: str = "https://tingwu.aliyun.com",
        timeout: float = 30.0,
        user_agent: str = DEFAULT_UA,
        session: Any = None,
    ) -> None:
        import requests

        self.trans_token = trans_token
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.user_agent = user_agent
        self.session = session or requests.Session()

    def _headers(self) -> dict[str, str]:
        return {
            "User-Agent": self.user_agent,
            "Accept": "application/json, text/plain, */*",
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.trans_token}",
        }

    def _post(self, path: str, body: Optional[Mapping[str, Any]] = None, *, raw: bool = False) -> Any:
        url = f"{self.base_url}{path}"
        r = self.session.post(
            url, json=dict(body or {}), headers=self._headers(), timeout=self.timeout
        )
        if r.status_code in (401, 403):
            raise AuthError("transToken 无效或已过期", payload=r.text[:500])
        if not (200 <= r.status_code < 300):
            raise HTTPError(r.status_code, r.text[:300], url=url)
        try:
            payload = r.json()
        except ValueError as exc:
            raise APIError(f"响应不是 JSON：{r.text[:200]}", payload=r.text[:500]) from exc
        if isinstance(payload, dict) and payload.get("success") is False:
            raise APIError(
                payload.get("message") or "开放接口返回失败",
                code=str(payload["code"]) if payload.get("code") is not None else None,
                request_id=payload.get("requestId"),
                payload=payload,
            )
        if raw or not isinstance(payload, dict):
            return payload
        return payload.get("data", payload)

    def user_info(self, fields: Optional[Sequence[str]] = None, *, raw: bool = False) -> Any:
        """查询用户信息。"""
        return self._post(
            "/openapi/v1/user/info", {"fields": list(fields or [])}, raw=raw
        )

    def user_extend_info(
        self, fields: Optional[Sequence[str]] = None, *, raw: bool = False
    ) -> Any:
        """查询用户扩展信息（如 ``aliyunUid``）。"""
        return self._post(
            "/openapi/v1/user/extend/info", {"fields": list(fields or [])}, raw=raw
        )

    def trans_result(self, trans_id: str, *, raw: bool = False) -> Any:
        """获取转写结果。"""
        return self._post(
            "/openapi/v1/trans/result", {"transId": trans_id}, raw=raw
        )

    def trans_extensions(
        self, trans_id: str, names: Sequence[str], *, raw: bool = False
    ) -> Any:
        """获取转写扩展内容（如摘要、章节等）。"""
        return self._post(
            "/openapi/v1/trans/extensions",
            {"transId": trans_id, "names": list(names)},
            raw=raw,
        )

    def trans_status(
        self, trans_ids: "str | Sequence[str]", *, raw: bool = False
    ) -> Any:
        """查询转写状态。"""
        ids = [trans_ids] if isinstance(trans_ids, str) else list(trans_ids)
        return self._post(
            "/openapi/v1/trans/status", {"transIds": ids}, raw=raw
        )

    def trans_submit(self, payload: Mapping[str, Any], *, raw: bool = False) -> Any:
        """提交转写任务（参数以开放平台文档为准）。"""
        return self._post("/openapi/v1/trans/submit", payload, raw=raw)
