"""收藏夹：列表 / 收藏 / 取消收藏。

用法：
    python scripts/collect.py list [--keyword 科技] [--page 1] [--limit 12]
    python scripts/collect.py add <contentId> [<contentId> ...]
    python scripts/collect.py remove <contentId> [<contentId> ...]
"""

from __future__ import annotations

import argparse
import json
import sys

from _bootstrap import add_common, apply_sdk_arg, client, out


def main() -> int:
    ap = argparse.ArgumentParser(description="通义听悟收藏夹")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("list", help="收藏列表")
    sp.add_argument("--keyword", default="")
    sp.add_argument("--page", type=int, default=1)
    sp.add_argument("--limit", type=int, default=12)
    add_common(sp)

    sp = sub.add_parser("add", help="收藏内容")
    sp.add_argument("ids", nargs="+")
    sp.add_argument("--type", type=int, default=2, dest="type_")
    add_common(sp)

    sp = sub.add_parser("remove", help="取消收藏")
    sp.add_argument("ids", nargs="+")
    sp.add_argument("--type", type=int, default=2, dest="type_")
    add_common(sp)

    args = ap.parse_args()
    apply_sdk_arg(args.sdk)
    c = client()

    if args.cmd == "list":
        data = c.collect.list(
            keyword=args.keyword, page=args.page, page_size=args.limit, raw=True,
        )
        if args.json:
            out(data, as_json=True)
        else:
            items = data.get("data") or []
            print(f"收藏总数: {data.get('total', len(items))}")
            for it in items:
                print(f"{it.get('contentId') or it.get('id')}  {it.get('showName') or it.get('title') or ''}")
        return 0

    if args.cmd == "add":
        data = c.collect.add(args.ids, type_=args.type_)
    else:
        data = c.collect.remove(args.ids, type_=args.type_)
    if args.json:
        out(data, as_json=True)
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        raise SystemExit(1)
