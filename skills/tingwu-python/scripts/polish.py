"""文本润色：读取 / 触发 / 等待结果。

用法：
    python scripts/polish.py get <transId> --wait
    python scripts/polish.py open <transId> --wait
"""

from __future__ import annotations

import argparse
import json
import sys

from _bootstrap import add_common, apply_sdk_arg, client, out


def main() -> int:
    ap = argparse.ArgumentParser(description="通义听悟文本润色")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, help_text in (("get", "读取润色结果"), ("open", "触发/刷新润色")):
        sp = sub.add_parser(name, help=help_text)
        sp.add_argument("trans_id")
        sp.add_argument("--wait", action="store_true", help="轮询到完成")
        sp.add_argument("--timeout", type=float, default=120.0)
        sp.add_argument("--interval", type=float, default=2.0)
        add_common(sp)

    args = ap.parse_args()
    apply_sdk_arg(args.sdk)
    c = client()

    if args.cmd == "open":
        data = c.polish.open(args.trans_id)
    else:
        data = c.polish.get(args.trans_id)

    if args.wait:
        data = c.polish.wait(
            args.trans_id, timeout=args.timeout, interval=args.interval,
        )

    if args.json:
        out(data, as_json=True)
    elif isinstance(data, (dict, list)):
        print(json.dumps(data, ensure_ascii=False, indent=2, default=str))
    else:
        print(data)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        raise SystemExit(1)
