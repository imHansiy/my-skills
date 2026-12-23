"""翻译：目标语言、文件翻译、AI 翻译、段落翻译。

用法：
    python scripts/translate.py langs <transId>
    python scripts/translate.py open <transId> --source cn --target en
    python scripts/translate.py get <transId> --target en --kind file
    python scripts/translate.py get <transId> --target en --kind lab
    python scripts/translate.py paragraph <transId> --source cn --target en \
        --paragraph-version <ver> --source-doc <doc>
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
        print(data if data not in (None, "") else "(空)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="通义听悟翻译")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("langs", help="查询可翻译目标语言")
    sp.add_argument("trans_id")

    sp = sub.add_parser("open", help="触发文件翻译")
    sp.add_argument("trans_id")
    sp.add_argument("--source", default="cn", help="源语言（默认 cn）")
    sp.add_argument("--target", default="en", help="目标语言（默认 en）")
    sp.add_argument("--method", choices=["open", "translation"], default="open",
                    help="openFileTranslate（默认）或 openFileTranslation")

    sp = sub.add_parser("get", help="读取翻译结果")
    sp.add_argument("trans_id")
    sp.add_argument("--target", default="en", help="目标语言（默认 en）")
    sp.add_argument("--kind", choices=["file", "lab"], default="file",
                    help="file=getFileTranslation，lab=getLabTranslation")

    sp = sub.add_parser("paragraph", help="翻译指定段落")
    sp.add_argument("trans_id")
    sp.add_argument("--source", default="cn")
    sp.add_argument("--target", default="en")
    sp.add_argument("--paragraph-version", default="")
    sp.add_argument("--source-doc", default="")

    sp = sub.add_parser("content-open", help="发现页内容触发翻译")
    sp.add_argument("content_id")
    sp.add_argument("--source", default="cn")
    sp.add_argument("--target", default="en")

    sp = sub.add_parser("content-get", help="发现页内容读取翻译")
    sp.add_argument("content_id")
    sp.add_argument("--target", default="en")
    sp.add_argument("--kind", choices=["file", "lab"], default="file")

    for p in sub.choices.values():
        add_common(p)

    args = ap.parse_args()
    apply_sdk_arg(args.sdk)
    c = client()

    if args.cmd == "langs":
        data = c.translate.target_languages(args.trans_id)
    elif args.cmd == "open":
        if args.method == "translation":
            data = c.translate.open_translation(args.trans_id, args.source, args.target)
        else:
            data = c.translate.open(args.trans_id, args.source, args.target)
    elif args.cmd == "get":
        if args.kind == "lab":
            data = c.translate.lab(args.trans_id, args.target)
        else:
            data = c.translate.file(args.trans_id, args.target)
    elif args.cmd == "paragraph":
        data = c.translate.paragraph(
            args.trans_id, args.source, args.target,
            args.paragraph_version, args.source_doc,
        )
    elif args.cmd == "content-open":
        data = c.translate.content_open(args.content_id, args.source, args.target)
    else:  # content-get
        if args.kind == "lab":
            data = c.translate.content_lab(args.content_id, args.target)
        else:
            data = c.translate.content_file(args.content_id, args.target)
    return _print(data, args.json)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        raise SystemExit(1)
