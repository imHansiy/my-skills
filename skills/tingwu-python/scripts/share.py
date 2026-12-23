"""分享管理：我的分享 / 分享配置 / 分享给用户 / 取消 / 分享载体。

用法：
    python scripts/share.py invite
    python scripts/share.py list-info
    python scripts/share.py config <transId>
    python scripts/share.py sync <transId> --status 1 --allow-save 1
    python scripts/share.py to-users <transId> <identifier> <userCO> [...]
    python scripts/share.py cancel <transId> <userCO> [...]
    python scripts/share.py history <userId>
    python scripts/share.py save <transId>
    python scripts/share.py delete-me <transId> [...]
    python scripts/share.py poster <transId>
    python scripts/share.py carrier <transId> --type 1
    python scripts/share.py public <transId> <identifier>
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
    ap = argparse.ArgumentParser(description="通义听悟分享管理")
    sub = ap.add_subparsers(dest="cmd", required=True)

    for name, help_text in (
        ("invite", "邀请码与二维码"),
        ("list-info", "分享列表汇总"),
    ):
        sp = sub.add_parser(name, help=help_text)

    sp = sub.add_parser("config", help="查询某条转写的分享配置")
    sp.add_argument("trans_id")

    sp = sub.add_parser("sync", help="同步分享配置")
    sp.add_argument("trans_id")
    sp.add_argument("--status", type=int, default=None)
    sp.add_argument("--expired", type=int, default=None)
    sp.add_argument("--content-type", type=int, default=None)
    sp.add_argument("--allow-save", type=int, default=None)

    sp = sub.add_parser("to-users", help="分享给指定用户")
    sp.add_argument("trans_id")
    sp.add_argument("identifier")
    sp.add_argument("users", nargs="+")

    sp = sub.add_parser("cancel", help="取消对指定用户的分享")
    sp.add_argument("trans_id")
    sp.add_argument("users", nargs="+")

    sp = sub.add_parser("history", help="分享对象历史")
    sp.add_argument("user_id")

    sp = sub.add_parser("save", help="保存他人分享")
    sp.add_argument("trans_id")

    sp = sub.add_parser("delete-me", help="删除分享给我的记录")
    sp.add_argument("trans_ids", nargs="+")

    sp = sub.add_parser("poster", help="申请分享海报上传地址")
    sp.add_argument("trans_id")

    sp = sub.add_parser("carrier", help="获取分享载体")
    sp.add_argument("trans_id")
    sp.add_argument("--type", type=int, default=2, dest="carrier_type",
                    help="0=微信 1=二维码 2=链接 3=钉钉 5=海报 6=QQ 7=微博 8=QQZ")

    sp = sub.add_parser("public", help="查询公开分享配置")
    sp.add_argument("trans_id")
    sp.add_argument("identifier")

    for p in sub.choices.values():
        add_common(p)

    args = ap.parse_args()
    apply_sdk_arg(args.sdk)
    c = client()

    if args.cmd == "invite":
        data = c.share.invite_info()
    elif args.cmd == "list-info":
        data = c.share.list_info()
    elif args.cmd == "config":
        data = c.share.config_for(args.trans_id)
    elif args.cmd == "sync":
        params = {"transId": args.trans_id}
        if args.status is not None:
            params["status"] = args.status
        if args.expired is not None:
            params["expired"] = args.expired
        if args.content_type is not None:
            params["contentType"] = args.content_type
        if args.allow_save is not None:
            params["allowSave"] = args.allow_save
        data = c.share.sync_new_config(**params)
    elif args.cmd == "to-users":
        data = c.share.share_to_users(args.users, args.identifier, args.trans_id)
    elif args.cmd == "cancel":
        data = c.share.cancel_to_user(args.users, args.trans_id)
    elif args.cmd == "history":
        data = c.share.user_history(args.user_id)
    elif args.cmd == "save":
        data = c.share.save_share(args.trans_id)
    elif args.cmd == "delete-me":
        data = c.share.delete_me(args.trans_ids)
    elif args.cmd == "poster":
        data = c.share.poster_put_link(args.trans_id)
    elif args.cmd == "carrier":
        data = c.share.carrier(args.trans_id, args.carrier_type)
    else:  # public
        data = c.share.public_config_for(args.trans_id, args.identifier)
    return _print(data, args.json)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        raise SystemExit(1)
