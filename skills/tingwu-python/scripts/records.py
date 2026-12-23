"""搜索历史 / 操作记录 / 客户端记录。

用法：
    python scripts/records.py search-history <transId>
    python scripts/records.py search-history-update <transId> --co '{"...": "..."}' --type 0
    python scripts/records.py search-history-clear <transId>
    python scripts/records.py op-get <docId> --doc-type 0
    python scripts/records.py op-sync <docId> --doc-type 0 --play-progress 12345
    python scripts/records.py client-get --key EmptyMeetingCancel
    python scripts/records.py client-sync --value 1 --key SharePrivacyReminder --type 1 --bind-id <transId>
"""

from __future__ import annotations

import argparse
import json
import sys

from _bootstrap import add_common, apply_sdk_arg, client, out


def _json_value(raw: str):
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def main() -> int:
    ap = argparse.ArgumentParser(description="通义听悟搜索历史与操作记录")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("search-history", help="读取搜索历史")
    sp.add_argument("trans_id")

    sp = sub.add_parser("search-history-update", help="更新搜索历史")
    sp.add_argument("trans_id")
    sp.add_argument("--co", required=True, help="transDocSearchCO JSON")
    sp.add_argument("--type", type=int, default=0, dest="update_type")

    sp = sub.add_parser("search-history-clear", help="清空搜索历史")
    sp.add_argument("trans_id")

    sp = sub.add_parser("op-get", help="读取操作记录")
    sp.add_argument("doc_id")
    sp.add_argument("--doc-type", type=int, default=0)

    sp = sub.add_parser("op-sync", help="同步操作记录")
    sp.add_argument("doc_id")
    sp.add_argument("--doc-type", type=int, default=0)
    sp.add_argument("--play-progress", type=int, default=None)
    sp.add_argument("--translation-lang", default=None)

    sp = sub.add_parser("client-get", help="读取客户端记录")
    sp.add_argument("--key", default="EmptyMeetingCancel")
    sp.add_argument("--type", type=int, default=0, dest="record_type")
    sp.add_argument("--bind-id", default=None)

    sp = sub.add_parser("client-sync", help="写入客户端记录")
    sp.add_argument("--value", required=True)
    sp.add_argument("--key", default="EmptyMeetingCancel")
    sp.add_argument("--type", type=int, default=0, dest="record_type")
    sp.add_argument("--bind-id", default=None)

    for p in sub.choices.values():
        add_common(p)

    args = ap.parse_args()
    apply_sdk_arg(args.sdk)
    c = client()

    if args.cmd == "search-history":
        data = c.history.get(args.trans_id)
    elif args.cmd == "search-history-update":
        data = c.history.update(
            args.trans_id, _json_value(args.co), args.update_type,
        )
    elif args.cmd == "search-history-clear":
        data = c.history.delete(args.trans_id)
    elif args.cmd == "op-get":
        data = c.operation_record.get(args.doc_id, args.doc_type)
    elif args.cmd == "op-sync":
        data = c.operation_record.sync(
            args.doc_id, args.doc_type,
            play_progress=args.play_progress,
            translation_lang=args.translation_lang,
        )
    elif args.cmd == "client-get":
        data = c.client_record.get(
            args.key, record_type=args.record_type, record_bind_id=args.bind_id,
        )
    else:
        data = c.client_record.sync(
            _json_value(args.value), args.key,
            record_type=args.record_type, record_bind_id=args.bind_id,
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
