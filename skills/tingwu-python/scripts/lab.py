"""AI 实验室：速览 / 关键词 / 章节 / PPT / 问答。

用法：
    python scripts/lab.py info <transId> [--content labInfo]
    python scripts/lab.py questions <transId>
    python scripts/lab.py ppt <transId>
    python scripts/lab.py key-status <transId>
    python scripts/lab.py ask <transId> "问题"
    python scripts/lab.py ask-status --trans-id <transId> --search-type <type>
    python scripts/lab.py ask-result --trans-id <transId> --search-type <type>
    python scripts/lab.py ask-history <transId> --search-type <type>
    python scripts/lab.py clear-history <transId>
"""

from __future__ import annotations

import argparse
import json
import sys

from _bootstrap import add_common, apply_sdk_arg, client, out


def _print(data, as_json: bool) -> int:
    if as_json:
        out(data, as_json=True)
    elif isinstance(data, (dict, list)):
        print(json.dumps(data, ensure_ascii=False, indent=2, default=str))
    else:
        print(data)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="通义听悟 AI 实验室")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("info", help="读取 AI 结果")
    sp.add_argument("trans_id")
    sp.add_argument("--content", action="append", default=None,
                    help="内容类型，可重复（默认 labInfo）")

    sp = sub.add_parser("questions", help="猜你想问")
    sp.add_argument("trans_id")

    sp = sub.add_parser("ppt", help="提取 PPT 结果")
    sp.add_argument("trans_id")

    sp = sub.add_parser("key-status", help="AI 结果生成进度")
    sp.add_argument("trans_id")

    sp = sub.add_parser("ask", help="对转写提问")
    sp.add_argument("trans_id")
    sp.add_argument("question")

    sp = sub.add_parser("ask-status", help="问答进度")
    sp.add_argument("--trans-id", required=True)
    sp.add_argument("--search-type", default="")

    sp = sub.add_parser("ask-result", help="问答结果")
    sp.add_argument("--trans-id", required=True)
    sp.add_argument("--search-type", default="")

    sp = sub.add_parser("ask-history", help="问答历史")
    sp.add_argument("trans_id")
    sp.add_argument("--search-type", default="")

    sp = sub.add_parser("clear-history", help="清空问答历史")
    sp.add_argument("trans_id")

    for p in sub.choices.values():
        add_common(p)

    args = ap.parse_args()
    apply_sdk_arg(args.sdk)
    c = client()

    if args.cmd == "info":
        data = c.lab.all_info(args.trans_id, content=args.content)
    elif args.cmd == "questions":
        data = c.lab.recommend_questions(args.trans_id)
    elif args.cmd == "ppt":
        data = c.lab.ppt_info(args.trans_id)
    elif args.cmd == "key-status":
        data = c.lab.key_status(args.trans_id)
    elif args.cmd == "ask":
        data = c.lab.ask(args.trans_id, args.question)
    elif args.cmd == "ask-status":
        data = c.lab.ask_status(transId=args.trans_id, searchType=args.search_type)
    elif args.cmd == "ask-result":
        data = c.lab.ask_result(transId=args.trans_id, searchType=args.search_type)
    elif args.cmd == "ask-history":
        data = c.lab.ask_history(args.trans_id, searchType=args.search_type)
    else:  # clear-history
        data = c.lab.clear_history(args.trans_id)
    return _print(data, args.json)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        raise SystemExit(1)
