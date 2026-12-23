"""翻译接口（文件翻译 / 段落翻译 / 实验室翻译）。"""

from __future__ import annotations

from typing import Any, Optional

from ..endpoints import DEFAULT_VERSION


class TranslateResource:
    """翻译：目标语言、文件翻译、段落翻译、AI 翻译。

    Note:
        文件翻译通常需要先 ``open`` 触发翻译任务，再用 ``file`` 取结果。
        ``target_languages`` 对部分记录会返回空字符串，表示该记录没有配置
        翻译目标语言。
    """

    def __init__(self, client: Any) -> None:
        self._c = client

    def target_languages(self, trans_id: str) -> Any:
        """查询该转写可用的翻译目标语言。"""
        return self._c.request(
            "getTransTranslateTargetLang", params={"transId": trans_id}
        )

    def open(
        self,
        trans_id: str,
        source_language: str,
        target_language: str,
    ) -> Any:
        """触发文件翻译（``openFileTranslate``）。"""
        return self._c.request(
            "openFileTranslate",
            params={
                "transId": trans_id,
                "sourceLanguage": source_language,
                "targetLanguage": target_language,
            },
        )

    def open_translation(
        self,
        trans_id: str,
        source_language: str,
        target_language: str,
    ) -> Any:
        """触发文件翻译（``openFileTranslation`` 独立路径）。"""
        return self._c.direct(
            "open_file_translation",
            body={
                "action": "openFileTranslation",
                "version": DEFAULT_VERSION,
                "transId": trans_id,
                "sourceLanguage": source_language,
                "targetLanguage": target_language,
            },
        )

    def file(self, trans_id: str, target_language: str) -> Any:
        """读取文件翻译结果。"""
        return self._c.direct(
            "get_file_translation",
            body={
                "action": "getFileTranslation",
                "version": DEFAULT_VERSION,
                "transId": trans_id,
                "targetLanguage": target_language,
            },
        )

    def lab(self, trans_id: str, target_language: str) -> Any:
        """读取 AI 翻译结果（``getLabTranslation``）。"""
        return self._c.direct(
            "get_lab_translation",
            body={
                "action": "getLabTranslation",
                "version": DEFAULT_VERSION,
                "transId": trans_id,
                "targetLanguage": target_language,
            },
        )

    def paragraph(
        self,
        trans_id: str,
        source_language: str,
        target_language: str,
        paragraph_version: Any = "",
        source_doc: Any = "",
    ) -> Any:
        """翻译指定段落。"""
        return self._c.request(
            "translateParagraph",
            params={
                "transId": trans_id,
                "sourceLanguage": source_language,
                "targetLanguage": target_language,
                "paragraphVersion": paragraph_version,
                "sourceDoc": source_doc,
            },
        )

    # ---- 发现页内容翻译（contentId） ----

    def content_file(self, content_id: str, target_language: str) -> Any:
        """发现页内容文件翻译。"""
        return self._c.call_path(
            "/explore/content/getFileTranslation",
            body={
                "action": "getFileTranslation",
                "version": DEFAULT_VERSION,
                "contentId": content_id,
                "targetLanguage": target_language,
            },
        )

    def content_lab(self, content_id: str, target_language: str) -> Any:
        """发现页内容 AI 翻译。"""
        return self._c.call_path(
            "/explore/content/getLabTranslation",
            body={
                "action": "getLabTranslation",
                "version": DEFAULT_VERSION,
                "contentId": content_id,
                "targetLanguage": target_language,
            },
        )

    def content_open(
        self,
        content_id: str,
        source_language: str,
        target_language: str,
    ) -> Any:
        """发现页内容触发翻译。"""
        return self._c.call_path(
            "/explore/content/openFileTranslation",
            body={
                "action": "openFileTranslation",
                "version": DEFAULT_VERSION,
                "contentId": content_id,
                "sourceLanguage": source_language,
                "targetLanguage": target_language,
            },
        )
