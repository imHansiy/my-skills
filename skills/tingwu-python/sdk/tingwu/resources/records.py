"""搜索历史、操作记录与客户端记录接口。"""

from __future__ import annotations

from typing import Any, Optional

from ..endpoints import DEFAULT_VERSION


class HistoryResource:
    """文档内搜索历史（``/history/request``）。"""

    def __init__(self, client: Any) -> None:
        self._c = client

    def get(self, trans_id: str) -> Any:
        """读取某条转写的搜索历史。"""
        return self._c.request(
            "getTransDocSearchHistory", params={"transId": trans_id}
        )

    def update(
        self,
        trans_id: str,
        trans_doc_search_co: Any,
        update_type: Any = 0,
    ) -> Any:
        """更新搜索历史（前端传 ``returnNewList=1`` 返回新列表）。"""
        return self._c.request(
            "updateTransDocSearchHistory",
            params={
                "transId": trans_id,
                "transDocSearchCO": trans_doc_search_co,
                "updateType": update_type,
                "returnNewList": 1,
            },
        )

    def delete(self, trans_id: str) -> Any:
        """清空某条转写的搜索历史。"""
        return self._c.request(
            "delTransDocSearchHistory", params={"transId": trans_id}
        )


class OperationRecordResource:
    """文档操作记录（播放进度 / 翻译语言）。

    实测 ``getOperationRecord`` 需要 ``docType`` 与 ``docId``：
    ``docType=0`` 对应普通转写记录，``docType=1`` 对应发现页内容。
    """

    def __init__(self, client: Any) -> None:
        self._c = client

    def get(self, doc_id: str, doc_type: int = 0) -> Any:
        """读取操作记录。"""
        return self._c.call_path(
            "/operationRecord/request?getOperationRecord",
            body={
                "action": "getOperationRecord",
                "docType": doc_type,
                "docId": doc_id,
            },
        )

    def sync(
        self,
        doc_id: str,
        doc_type: int = 0,
        *,
        play_progress: Any = None,
        translation_lang: Optional[str] = None,
    ) -> Any:
        """同步操作记录（播放进度、翻译语言等）。"""
        body: dict[str, Any] = {
            "action": "syncOperationRecord",
            "docType": doc_type,
            "docId": doc_id,
        }
        if play_progress is not None:
            body["playProgress"] = play_progress
        if translation_lang is not None:
            body["translationLang"] = translation_lang
        return self._c.call_path(
            "/operationRecord/request?syncOperationRecord", body=body
        )


class ClientRecordResource:
    """客户端键值记录（``/record/request``）。

    前端用它保存 ``EmptyMeetingCancel``、``SharePrivacyReminder`` 等状态。
    """

    def __init__(self, client: Any) -> None:
        self._c = client

    def get(
        self,
        record_key: str = "EmptyMeetingCancel",
        record_type: int = 0,
        record_bind_id: Optional[str] = None,
    ) -> Any:
        """读取客户端记录。"""
        params: dict[str, Any] = {
            "recordType": record_type,
            "recordKey": record_key,
        }
        if record_bind_id is not None:
            params["recordBindId"] = record_bind_id
        return self._c.request("getClientRecord", params=params)

    def sync(
        self,
        record_value: Any,
        record_key: str = "EmptyMeetingCancel",
        record_type: int = 0,
        record_bind_id: Optional[str] = None,
    ) -> Any:
        """写入客户端记录。"""
        params: dict[str, Any] = {
            "recordType": record_type,
            "recordKey": record_key,
            "recordValue": record_value,
        }
        if record_bind_id is not None:
            params["recordBindId"] = record_bind_id
        return self._c.request("syncClientRecord", params=params)

    # ---- 分享隐私提示 ----

    def share_privacy_get(self, record_bind_id: str) -> Any:
        """读取分享隐私提示状态。"""
        return self.get(
            "SharePrivacyReminder", record_type=1, record_bind_id=record_bind_id
        )

    def share_privacy_set(self, record_bind_id: str, value: Any = 1) -> Any:
        """设置分享隐私提示状态。"""
        return self.sync(
            value,
            record_key="SharePrivacyReminder",
            record_type=1,
            record_bind_id=record_bind_id,
        )
