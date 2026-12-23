"""分享 / 邀请接口。"""

from __future__ import annotations

from typing import Any, Optional, Sequence

from ..endpoints import DEFAULT_VERSION


class ShareResource:
    """转写分享、邀请码、分享配置。"""

    def __init__(self, client: Any) -> None:
        self._c = client

    def invite_info(self) -> dict[str, Any]:
        """邀请信息，含 ``inviteCode`` 与微信二维码链接。

        Returns:
            ``{"inviteCode": "...", "inviteWeChatQRCodeLink": "https://..."}``
        """
        return self._c.request("getInviteShareInfo")

    def invite_code(self) -> Optional[str]:
        """仅取邀请码。"""
        return self.invite_info().get("inviteCode")

    def list(self, **params: Any) -> Any:
        """分享配置（含已分享列表）。"""
        return self._c.request("getShareConfig", params=params)

    def list_info(self) -> Any:
        """分享列表汇总（未读分享数等）。"""
        return self._c.request("getShareListInfo")

    def config(self) -> Any:
        """分享配置。"""
        return self._c.request("getShareConfig")

    def config_for(self, trans_id: str, **params: Any) -> Any:
        """查询某条转写的分享配置。"""
        return self._c.request(
            "getShareConfig", params={"transId": trans_id, **params}
        )

    def update(self, **params: Any) -> Any:
        """创建/更新分享。"""
        return self._c.request("updateShare", params=params)

    def sync_config(self, **params: Any) -> Any:
        """同步分享配置。"""
        return self._c.request("syncShareConfig", params=params)

    def sync_new_config(self, **params: Any) -> Any:
        """按前端默认参数同步分享配置（``linkSwitch=0``、``viewPermission=1``）。"""
        body = {"linkSwitch": 0, "viewPermission": 1, **params}
        return self.sync_config(**body)

    def query_update(self, trans_id: str) -> Any:
        """查询分享更新状态。"""
        return self._c.request("queryShareUpdate", params={"transId": trans_id})

    def share_to_users(
        self,
        to_user_list: Sequence[Any],
        identifier: str,
        trans_id: str,
    ) -> Any:
        """分享给指定用户。"""
        return self._c.request(
            "shareToUsers",
            params={
                "transId": trans_id,
                "toUserList": list(to_user_list),
                "identifier": identifier,
            },
        )

    def cancel_to_user(self, to_user_list: Sequence[Any], trans_id: str) -> Any:
        """取消对指定用户的分享。"""
        return self._c.request(
            "cancelShareToUser",
            params={"transId": trans_id, "toUserList": list(to_user_list)},
        )

    def user_history(self, user_id: Any) -> Any:
        """分享对象历史（最近分享给谁）。"""
        return self._c.request(
            "getShareUserHistory", params={"userId": str(user_id)}
        )

    def save_share(self, trans_id: str) -> Any:
        """保存他人分享到我的记录。"""
        return self._c.request("saveShare", params={"transId": trans_id})

    def delete_me(self, trans_ids: "str | Sequence[str]") -> Any:
        """删除分享给我的记录（``delShareMe``）。"""
        ids = [trans_ids] if isinstance(trans_ids, str) else list(trans_ids)
        return self._c.request("delShareMe", params={"transIds": ids, "userId": ""})

    def get(self, share_id: str, **params: Any) -> Any:
        """取某个分享详情。"""
        return self._c.direct("getShare", body={"shareId": share_id, **params})

    def public_config(self) -> Any:
        """公开分享配置（无需登录）。"""
        return self._c.direct("getSharePublicConfig")

    def public_config_for(self, trans_id: str, identifier: str) -> Any:
        """查询某条公开分享的配置。"""
        return self._c.call_path(
            "/share/getSharePublicConfig",
            body={
                "action": "getSharePublicConfig",
                "version": DEFAULT_VERSION,
                "transId": trans_id,
                "identifier": identifier,
            },
        )

    def carrier(
        self,
        trans_id: str,
        carrier_type: int,
        *,
        content_id: Optional[str] = None,
    ) -> Any:
        """获取分享载体（链接 / 二维码 / 小程序码等）。

        ``carrier_type``：``0`` 微信、``1`` 二维码、``2`` 链接、``3`` 钉钉、
        ``5`` 海报、``6`` QQ、``7`` 微博、``8`` QQZ。
        """
        if content_id:
            path = "/explore/share/getShareCarrier"
            key = "contentId"
            value = content_id
        else:
            path = "/share/getShareCarrier"
            key = "transId"
            value = trans_id
        return self._c.call_path(
            path,
            body={
                "action": "getShareCarrier",
                "version": DEFAULT_VERSION,
                key: value,
                "carrierType": carrier_type,
            },
        )

    def poster_put_link(self, trans_id: str, *, forward: bool = True) -> Any:
        """申请分享海报上传地址。"""
        return self._c.request(
            "generateSharePosterPutLink",
            params={"transId": trans_id, "forward": forward},
        )
