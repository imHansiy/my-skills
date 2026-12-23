"""OpenAPI / OAuth2 授权与开放接口。

用法：
    python scripts/openapi.py authorize --client-id <id> --scope user:base
    python scripts/openapi.py user-info --token <transToken> --fields aliyunUid
    python scripts/openapi.py user-extend --token <transToken> --fields aliyunUid
    python scripts/openapi.py result --token <transToken> --trans-id <transId>
    python scripts/openapi.py extensions --token <transToken> --trans-id <transId> --names summary
    python scripts/openapi.py status --token <transToken> --trans-id <transId>
    python scripts/openapi.py submit --token <transToken> --json-file body.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from _bootstrap import add_common, apply_sdk_arg, client, out


def _split_csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def main() -> int:
    ap = argparse.ArgumentParser(description="通义听悟 OpenAPI / OAuth2")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("authorize", help="同意第三方授权（使用听悟 cookie 登录态）")
    sp.add_argument("--client-id", required=True)
    sp.add_argument("--scope", action="append", default=[],
                    help="授权范围，可重复（如 user:base）")
    add_common(sp)

    sp = sub.add_parser("user-info", help="开放接口：用户信息")
    sp.add_argument("--token", required=True)
    sp.add_argument("--fields", default="")
    add_common(sp)


    sp = sub.add_parser("user-extend", help="开放接口：用户扩展信息")
    sp.add_argument("--token", required=True)
    sp.add_argument("--fields", default="aliyunUid")
    add_common(sp)


    sp = sub.add_parser("result", help="开放接口：转写结果")
    sp.add_argument("--token", required=True)
    sp.add_argument("--trans-id", required=True)
    add_common(sp)


    sp = sub.add_parser("extensions", help="开放接口：转写扩展内容")
    sp.add_argument("--token", required=True)
    sp.add_argument("--trans-id", required=True)
    sp.add_argument("--names", required=True)
    add_common(sp)


    sp = sub.add_parser("status", help="开放接口：转写状态")
    sp.add_argument("--token", required=True)
    sp.add_argument("--trans-id", action="append", required=True)
    add_common(sp)


    sp = sub.add_parser("submit", help="开放接口：提交转写任务")
    sp.add_argument("--token", required=True)
    sp.add_argument("--json-file", required=True)
    add_common(sp)

    args = ap.parse_args()
    apply_sdk_arg(args.sdk)

    if args.cmd == "authorize":
        c = client()
        data = c.openapi.authorize(args.client_id, args.scope)
        if args.json:
            out(data, as_json=True)
        else:
            print(json.dumps(data, ensure_ascii=False, indent=2, default=str))
        return 0

    from tingwu import OpenApiClient

    api = OpenApiClient(args.token)
    if args.cmd == "user-info":
        data = api.user_info(_split_csv(args.fields))
    elif args.cmd == "user-extend":
        data = api.user_extend_info(_split_csv(args.fields))
    elif args.cmd == "result":
        data = api.trans_result(args.trans_id)
    elif args.cmd == "extensions":
        data = api.trans_extensions(args.trans_id, _split_csv(args.names))
    elif args.cmd == "status":
        data = api.trans_status(args.trans_id)
    else:
        body = json.loads(Path(args.json_file).read_text(encoding="utf-8"))
        data = api.trans_submit(body)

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
