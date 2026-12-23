"""一条命令：上传视频/音频 → 等待转写 → 导出字幕 → 获取 AI 总结。

用法：
    python scripts/video.py 会议.mp4
    python scripts/video.py 会议.mp4 --out-dir ./out --format srt,md
    python scripts/video.py 会议.mp4 --lang en --out-dir ./out
    python scripts/video.py 会议.mp4 --format srt,vtt,md,docx,pdf --no-summary
    python scripts/video.py 会议.mp4 --dir "工作/odoo" --title "项目周会"

输出文件（写入 --out-dir）：
    <title>_原文.srt / .vtt / .md / .docx / .pdf
    <title>_summary.md / _summary.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

from _bootstrap import add_common, apply_sdk_arg, client, die, out

FILE_TYPES = {"docx": 0, "pdf": 1, "srt": 2, "md": 3}
DOC_TYPES = {"original": 1, "note": 3, "ppt": 5, "scan": 7}


def _safe_name(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|]+', "_", name).strip()
    return name or "transcript"


def _flatten_card(card: dict[str, Any]) -> list[str]:
    values: list[str] = []
    for item in card.get("contents") or []:
        for cv in item.get("contentValues") or []:
            if isinstance(cv, dict):
                for key in ("value", "text", "content", "name"):
                    if cv.get(key) not in (None, ""):
                        values.append(str(cv[key]))
                        break
            elif cv not in (None, ""):
                values.append(str(cv))
    return values


def _extract_summary(lab_cards: dict[str, Any]) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "keywords": [],
        "summary": {},
        "todo": [],
        "qa": [],
        "raw_status": {},
    }
    for card in lab_cards.get("labInfo") or []:
        key = card.get("key")
        vals = _flatten_card(card)
        if key == "keyWordsExtractor":
            summary["keywords"] = vals
        elif key == "actionExtractor":
            summary["todo"] = vals
        elif key in ("questionAnswerLlm", "recommendQuestion"):
            summary["qa"].extend(vals)
    for card in lab_cards.get("labSummaryInfo") or []:
        key = card.get("key")
        summary["raw_status"][key] = card.get("status")
        vals = _flatten_card(card)
        if vals:
            summary["summary"][key] = vals
    return summary


def _wait_summary(
    c: Any, trans_id: str, timeout: float = 60.0, interval: float = 3.0,
) -> dict[str, Any]:
    """轮询 AI 摘要，直到不再是 LOADING(1) 或超时。

    labSummaryInfo 状态：0=完成、1=生成中、2=失败、3=文本过短。
    """
    deadline = time.monotonic() + timeout
    cards: dict[str, Any] = {}
    while True:
        try:
            data = c.lab.all_info(trans_id, content=["labInfo", "labSummaryInfo"])
            cards = data.get("labCardsMap") or {}
        except Exception as e:
            print(f"AI 总结获取失败: {type(e).__name__}: {e}", file=sys.stderr)
            return {}
        summary_cards = cards.get("labSummaryInfo") or []
        if not summary_cards or not any(card.get("status") == 1 for card in summary_cards):
            return cards
        if time.monotonic() >= deadline:
            return cards
        time.sleep(interval)


def _write_summary(path_md: Path, path_json: Path, title: str, summary: dict[str, Any]) -> None:
    lines = [f"# {title}", ""]
    if summary.get("summary"):
        lines.append("## 摘要")
        for key, vals in summary["summary"].items():
            lines.append(f"### {key}")
            for v in vals:
                lines.append(f"- {v}")
            lines.append("")
    if summary.get("keywords"):
        lines.append("## 关键词")
        lines.extend(f"- {v}" for v in summary["keywords"])
        lines.append("")
    if summary.get("todo"):
        lines.append("## 待办事项")
        lines.extend(f"- {v}" for v in summary["todo"])
        lines.append("")
    if summary.get("qa"):
        lines.append("## 问答")
        lines.extend(f"- {v}" for v in summary["qa"])
        lines.append("")
    if not any(summary.get(k) for k in ("summary", "keywords", "todo", "qa")):
        lines.append("_AI 总结暂未生成（短音频/短视频可能返回 TEXT_TOO_SHORT）。_")
        lines.append("")
    path_md.write_text("\n".join(lines), encoding="utf-8")
    path_json.write_text(
        json.dumps({"title": title, **summary}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="上传音视频并获取字幕与 AI 总结")
    ap.add_argument("path", help="本地音视频文件")
    ap.add_argument("--title", default="", help="记录名（默认用文件名）")
    ap.add_argument("--dir", default="0", help="目标文件夹：名/路径/dirId")
    ap.add_argument("--lang", default="cn", help="语言（默认 cn）")
    ap.add_argument("--out-dir", default="./out", help="输出目录（默认 ./out）")
    ap.add_argument(
        "--format", default="srt,md",
        help="输出格式，逗号分隔：srt,vtt,md,docx,pdf（默认 srt,md）",
    )
    ap.add_argument("--no-summary", action="store_true", help="跳过 AI 总结")
    ap.add_argument("--timeout", type=float, default=3600, help="等待转写超时秒数")
    ap.add_argument("--interval", type=float, default=10, help="轮询间隔秒数")
    ap.add_argument("--summary-timeout", type=float, default=60, help="等待 AI 摘要超时秒数")
    ap.add_argument("--summary-interval", type=float, default=3, help="AI 摘要轮询间隔秒数")
    add_common(ap)
    args = ap.parse_args()

    if not os.path.isfile(args.path):
        die(f"文件不存在：{args.path}")

    formats = [f.strip().lower() for f in args.format.split(",") if f.strip()]
    bad = [f for f in formats if f not in FILE_TYPES and f not in ("vtt", "text")]
    if bad:
        die(f"不支持的格式：{', '.join(bad)}")

    apply_sdk_arg(args.sdk)
    c = client()

    dir_arg: object = args.dir
    if str(args.dir).isdigit():
        dir_arg = int(args.dir)
    try:
        r = c.trans.upload_file(
            args.path, title=args.title, dir=dir_arg, lang=args.lang,
        )
    except ValueError as e:
        die(f"{e}\n用 scripts/list_dirs.py 看有哪些文件夹")

    trans_id = r.get("transId")
    title = args.title or os.path.splitext(os.path.basename(args.path))[0]
    print(f"已上传: {os.path.basename(args.path)}")
    print(f"transId: {trans_id}")
    print(f"媒体类型: {r.get('contentType')}")

    st = c.trans.wait(trans_id, timeout=args.timeout, interval=args.interval)
    if st.get("status") != 0:
        die(f"转写未完成（status={st.get('status')}）")
    print("转写完成")

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    safe = _safe_name(title)
    written: list[str] = []

    tr = c.trans.result(trans_id)
    if "srt" in formats:
        p = out_dir / f"{safe}_原文.srt"
        p.write_text(tr.to_srt(with_speaker=True), encoding="utf-8")
        written.append(str(p))
    if "vtt" in formats:
        p = out_dir / f"{safe}_原文.vtt"
        p.write_text(tr.to_vtt(with_speaker=True), encoding="utf-8")
        written.append(str(p))
    if "md" in formats:
        p = out_dir / f"{safe}_原文.md"
        p.write_text(tr.to_markdown(), encoding="utf-8")
        written.append(str(p))
    if "text" in formats:
        p = out_dir / f"{safe}_原文.txt"
        p.write_text(tr.to_text(with_timestamps=True, with_speaker=True), encoding="utf-8")
        written.append(str(p))

    # docx / pdf 走官方导出服务
    for fmt in ("docx", "pdf"):
        if fmt in formats:
            paths = c.export.save(
                trans_id, str(out_dir), doc_type=DOC_TYPES["original"],
                file_type=FILE_TYPES[fmt], timeout=args.timeout,
            )
            written.extend(paths)

    summary_data: dict[str, Any] = {}
    if not args.no_summary:
        lab_cards = _wait_summary(
            c, trans_id,
            timeout=args.summary_timeout,
            interval=args.summary_interval,
        )
        summary_data = _extract_summary(lab_cards)
        p_md = out_dir / f"{safe}_summary.md"
        p_json = out_dir / f"{safe}_summary.json"
        _write_summary(p_md, p_json, title, summary_data)
        written.extend([str(p_md), str(p_json)])

    if args.json:
        out({
            "transId": trans_id,
            "title": title,
            "files": written,
            "summary": summary_data,
        }, as_json=True)
    else:
        print("已生成:")
        for p in written:
            print(f"  {p}")
        if not args.no_summary and not summary_data.get("summary"):
            print("提示: AI 摘要尚未生成（短视频可能返回 TEXT_TOO_SHORT）。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        raise SystemExit(1)
