"""回收站：查看 / 还原 / 彻底删除 / 清空。

用法：
    python scripts/trash.py
    python scripts/trash.py --keyword 周会
    python scripts/trash.py --json
    python scripts/trash.py --restore <trashId> [...]
    python scripts/trash.py --delete <trashId> [...] --yes
    python scripts/trash.py --empty --yes
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from _bootstrap import add_common, apply_sdk_arg, client, out


def main() -> int:
    ap = argparse.ArgumentParser(description="通义听悟回收站")
    ap.add_argument("--keyword", default="", help="按名称过滤")
    ap.add_argument("--restore", nargs="+", default=None, metavar="TRASH_ID",
                    help="还原指定回收站条目")
    ap.add_argument("--delete", nargs="+", default=None, metavar="TRASH_ID",
                    help="彻底删除指定回收站条目（需 --yes）")
    ap.add_argument("--empty", action="store_true", help="清空回收站（需 --yes）")
    ap.add_argument("--yes", action="store_true", help="确认执行删除/清空")
    add_common(ap)
    args = ap.parse_args()

    apply_sdk_arg(args.sdk)
    c = client()

    if args.restore:
        data = c.trash.restore(args.restore)
        if args.json:
            out(data, as_json=True)
        else:
            print(f"已还原 {len(args.restore)} 项")
            print(json.dumps(data, ensure_ascii=False, default=str))
        return 0

    if args.delete:
        if not args.yes:
            print("彻底删除需要加 --yes 确认", file=sys.stderr)
            return 2
        data = c.trash.delete(args.delete)
        if args.json:
            out(data, as_json=True)
        else:
            print(f"已彻底删除 {len(args.delete)} 项")
            print(json.dumps(data, ensure_ascii=False, default=str))
        return 0

    if args.empty:
        if not args.yes:
            print("清空回收站需要加 --yes 确认", file=sys.stderr)
            return 2
        data = c.trash.empty()
        if args.json:
            out(data, as_json=True)
        else:
            print("回收站已清空")
            print(json.dumps(data, ensure_ascii=False, default=str))
        return 0

    items = c.trash.list(keyword=args.keyword)
    if args.json:
        out(items, as_json=True)
        return 0
    if not items:
        print("(回收站为空)")
        return 0
    print(f"{'trashId':<12} {'删除时间':<18} 名称")
    print("-" * 60)
    for it in items:
        ts = it.get("deleteTime")
        when = (
            time.strftime("%Y-%m-%d %H:%M", time.localtime(ts / 1000))
            if ts
            else "-"
        )
        print(f"{str(it.get('trashId', '')):<12} {when:<18} {it.get('showName', '')}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        raise SystemExit(1)
