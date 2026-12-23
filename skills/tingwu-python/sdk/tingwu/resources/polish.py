"""文本润色接口。"""

from __future__ import annotations

import json
import time
from typing import Any, Optional


class PolishResource:
    """AI 文本润色（``getFileTextPolish`` / ``openFileTextPolish``）。"""

    def __init__(self, client: Any) -> None:
        self._c = client

    def get(self, trans_id: str) -> Any:
        """读取润色结果。

        Returns:
            含 ``textPolishStatus``（``init`` / ``processing`` / ``completed``）
            与 ``textPolishedDoc``（JSON 字符串）的数据。
        """
        return self._c.request("getFileTextPolish", params={"transId": trans_id})

    def open(self, trans_id: str) -> Any:
        """触发/刷新润色任务。"""
        return self._c.request("openFileTextPolish", params={"transId": trans_id})

    def wait(
        self,
        trans_id: str,
        *,
        timeout: float = 120.0,
        interval: float = 2.0,
    ) -> Any:
        """轮询到润色完成，返回解析后的润色文档。

        Raises:
            TimeoutError: 超时仍处于 init / processing。
            ValueError: 服务端返回失败状态。
        """
        deadline = time.monotonic() + timeout
        while True:
            data = self.get(trans_id) or {}
            status = str(data.get("textPolishStatus") or "")
            if status == "completed":
                raw = data.get("textPolishedDoc")
                if isinstance(raw, str) and raw:
                    try:
                        return json.loads(raw)
                    except json.JSONDecodeError:
                        return raw
                return raw
            if status not in ("init", "processing", ""):
                raise ValueError(f"文本润色失败：status={status}")
            if time.monotonic() >= deadline:
                raise TimeoutError(f"文本润色超时：status={status}")
            time.sleep(interval)
