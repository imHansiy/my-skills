"""钉钉待办：详情 / 历史 / UnionId / 发送 / 创建。

注意：2026-12-23 实测 ``/api/notify/request`` 返回 404，线上可能尚未开放。
脚本按前端协议实现，服务端开放后即可使用。

用法：
    python scripts/dingtodo.py details <transId>
    python scripts/dingtodo.py history
    python scripts/dingtodo.py union-id '{"...": "..."}'
    python scripts/dingtodo.py send --subject "标题" --description "描述" \
        --due 1798000000000 --executor <userCO> --participant <userCO>
    python scripts/dingtodo.py create <transId>
"""

from __future__ import annotations

import argparse
import json
import sys

from _bootstrap import add_common, apply_sdk_arg, client, out


def main() -> int:
    ap = argparse.ArgumentParser(description="通义听悟钉钉待办")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("details", help="待办详情")
    sp.add_argument("trans_id")

    sp = sub.add_parser("history", help="发送历史")

    sp = sub.add_parser("union-id", help="获取钉钉 UnionId")
    sp.add_argument("user_info", help="用户信息 JSON")

    sp = sub.add_parser("send", help="发送钉钉待办")
    sp.add_argument("--subject", required=True)
    sp.add_argument("--description", required=True)
    sp.add_argument("--due", type=int, default=0, help="截止时间 Unix 毫秒")
    sp.add_argument("--executor", action="append", default=[],
                    help="执行人 userCO，可重复")
    sp.add_argument("--participant", action="append", default=[],
                    help="参与人 userCO，可重复")

    sp = sub.add_parser("create", help="从转写创建待办")
    sp.add_argument("trans_id")

    for p in sub.choices.values():
        add_common(p)

    args = ap.parse_args()
    apply_sdk_arg(args.sdk)
    c = client()

    if args.cmd == "details":
        data = c.dingtalk.details(args.trans_id)
    elif args.cmd == "history":
        data = c.dingtalk.history()
    elif args.cmd == "union-id":
        data = c.dingtalk.union_id(json.loads(args.user_info))
    elif args.cmd == "send":
        due = args.due
        if not due:
            import time
            due = int((time.time() + 86400) * 1000)
        data = c.dingtalk.send(
            args.subject, args.description, due, args.executor, args.participant,
        )
    else:
        data = c.dingtalk.create(args.trans_id)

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
