"""钉钉待办接口。

对应前端 ``/notify/request`` 模块（``notify``）。

Note:
    2026-12-23 实测 ``/api/notify/request`` 返回 HTTP 404，当前线上可能未开放
    或已迁移；本资源按前端协议实现，服务端恢复后即可直接使用。
"""

from __future__ import annotations

from typing import Any, Optional, Sequence


class DingTalkResource:
    """钉钉待办：详情、历史、UnionId、发送与创建。"""

    def __init__(self, client: Any) -> None:
        self._c = client

    def details(self, trans_id: str) -> Any:
        """获取某条转写的钉钉待办详情。"""
        return self._c.request("getDingToDoDetails", params={"transId": trans_id})

    def history(self) -> Any:
        """获取钉钉待办发送历史。"""
        return self._c.request("getDingToDoHistory")

    def union_id(self, user_info: Any) -> Any:
        """根据用户信息获取钉钉 UnionId。"""
        return self._c.request("getDingUnionId", params={"userInfo": user_info})

    def send(
        self,
        subject: str,
        description: str,
        due_unix_time: int,
        executor_user_cos: Sequence[Any],
        participant_user_cos: Sequence[Any],
    ) -> Any:
        """发送钉钉待办（会真实发送到钉钉，请确认目标用户）。"""
        return self._c.request(
            "sendDingToDo",
            params={
                "subject": subject,
                "description": description,
                "dueUnixTime": due_unix_time,
                "executorUserCOs": list(executor_user_cos),
                "participantUserCOs": list(participant_user_cos),
            },
        )

    def create(self, trans_id: str, **params: Any) -> Any:
        """从转写创建钉钉待办。"""
        return self._c.request(
            "createDingToDo", params={"transId": trans_id, **params}
        )
