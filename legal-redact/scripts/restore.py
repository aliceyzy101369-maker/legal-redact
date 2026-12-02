#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""还原：把含占位符（如【人名1】）的文件按对照表换回原文。

用法：
  python3 restore.py 文件 [更多文件...] --map 对照表_含原文_勿发送.json [--out 文件夹]

支持 .docx .txt .md .csv。屏幕输出只有统计数字和文件位置，不会显示任何原文。
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import redact_core as rc  # noqa: E402

MAP_NAME = '对照表_含原文_勿发送.json'


def find_map(files):
    for f in files:
        for d in (f.parent, f.parent.parent):
            p = d / MAP_NAME
            if p.exists():
                return p
    return None


def main():
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
    ap = argparse.ArgumentParser(description='把占位符按对照表换回原文')
    ap.add_argument('inputs', nargs='+', help='含占位符的文件')
    ap.add_argument('--map', help='对照表路径（不填时在文件所在文件夹查找）')
    ap.add_argument('--out', help='输出文件夹（默认与原文件相同）')
    args = ap.parse_args()

    files = [Path(x).expanduser() for x in args.inputs]
    missing = [f.name for f in files if not f.exists()]
    files = [f for f in files if f.exists()]
    map_path = Path(args.map).expanduser() if args.map else find_map(files)
    if not map_path or not map_path.exists():
        print('找不到对照表。请用 --map 指定脱敏时生成的“%s”。' % MAP_NAME)
        return 1
    back = rc.Mapping.load(map_path).by_placeholder()

    for f in files:
        ext = f.suffix.lower()
        stem = f.stem[:-3] if f.stem.endswith('.脱敏') else f.stem
        out_dir = Path(args.out).expanduser() if args.out else f.parent
        rc.mkd(out_dir)
        dst = out_dir / ('%s.还原%s' % (rc.restore_name(stem, back), f.suffix))
        unknown = set()
        if ext == '.docx':
            fn = rc.literal_spans_fn(back)
            n, _ = rc.rewrite_docx(f, dst, fn, clear_meta=False)
            for t in rc.docx_texts(f):
                unknown |= {m.group(0) for m in rc.PH_RE.finditer(t) if rc._norm_ph(m) not in back}
        elif ext in ('.txt', '.md', '.markdown', '.csv'):
            text = rc.read_text_file(f)
            n = 0

            def sub(m):
                nonlocal n
                key = rc._norm_ph(m)
                if key in back:
                    n += 1
                    return back[key]
                unknown.add(m.group(0))
                return m.group(0)
            dst.write_text(rc.PH_RE.sub(sub, text), encoding='utf-8')
        else:
            print('跳过 %s：当前只支持 .docx .txt .md .csv' % f.name)
            continue
        print('还原完成：%s（还原 %d 处）' % (f.name, n))
        if unknown:
            print('  有 %d 个占位符在对照表里找不到，已原样保留：%s' % (len(unknown), '、'.join(sorted(unknown))))
    for name in missing:
        print('跳过 %s：找不到这个文件' % name)
    if files:
        print('还原后的文件在：%s（文件名带“.还原”，含原文，请勿再发给 AI）' % (Path(args.out).expanduser() if args.out else files[0].parent))
    return 0


if __name__ == '__main__':
    sys.exit(main())
