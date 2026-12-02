#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""脱敏：在本机把文书里的敏感信息替换成占位符。

用法：
  python3 redact.py 文件或文件夹 [更多文件...] [选项]

常用选项：
  --out 文件夹        输出位置，默认在第一个文件旁边新建“脱敏结果”文件夹
  --map 对照表.json   对照表位置（默认在原件旁边；同一案件分几次处理时沿用）
  --terms 词库.txt    保密词库：必须脱敏的词，每行一个，可写“人名:张三”
  --keep 词库.txt     不脱敏词库：不要替换的词，每行一个
  --with 日期,金额    额外脱敏的类别（日期、金额默认不脱敏）
  --without 单位名称  不脱敏的类别

推荐使用 workspace.py 的工作文件夹方式（原件与交给 AI 的文件物理分开）。本脚本供熟悉命令行的用户使用。
屏幕输出只有统计数字和脱敏后的文件位置，不会显示原文或原文件名。
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import redact_core as rc  # noqa: E402

MAP_NAME = '对照表_含原文_勿发送.json'
REVIEW_NAME = '核对清单_含原文_勿发送.md'
SKIP_HINT = {
    '.doc': '旧版 Word 格式，请另存为 .docx 后再处理',
    '.wps': 'WPS 格式，请另存为 .docx 后再处理',
    '.xlsx': '当前版本暂不支持表格文件，可另存为 .csv 后处理',
    '.xls': '当前版本暂不支持表格文件，可另存为 .csv 后处理',
}


def parse_cats(text):
    out = set()
    for raw in re.split(r'[,，、\s]+', text or ''):
        if not raw:
            continue
        if raw not in rc.CAT_ALIAS:
            names = '、'.join(n for _, n, _, _ in rc.CATEGORIES)
            sys.exit('未知类别：%s。可用类别：%s' % (raw, names))
        out.add(rc.CAT_ALIAS[raw])
    return out


def collect(inputs):
    files, skipped = [], []
    for raw in inputs:
        p = Path(raw).expanduser()
        if not p.exists():
            skipped.append((p.name or raw, '找不到这个文件'))
            continue
        items = sorted(x for x in p.rglob('*') if x.is_file()) if p.is_dir() else [p]
        for f in items:
            if f.name.startswith('~$') or f.name.startswith('.'):
                continue
            if '.脱敏' in f.name or '.还原' in f.name or f.name in (MAP_NAME, REVIEW_NAME) or '脱敏结果' in f.parts[:-1]:
                continue
            ext = f.suffix.lower()
            if ext in rc.SUPPORTED:
                files.append(f)
            elif p.is_file() or ext in SKIP_HINT:
                skipped.append((f.name, SKIP_HINT.get(ext, '不支持的文件类型')))
    return files, skipped


def unique_path(path):
    if not path.exists():
        return path
    for i in range(2, 1000):
        cand = path.with_name('%s(%d)%s' % (path.stem, i, path.suffix))
        if not cand.exists():
            return cand
    return path


def main():
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
    ap = argparse.ArgumentParser(description='律师文书脱敏：在本机把敏感信息替换成占位符')
    ap.add_argument('inputs', nargs='+', help='要脱敏的文件或文件夹')
    ap.add_argument('--out', help='输出文件夹')
    ap.add_argument('--map', help='对照表路径')
    ap.add_argument('--terms', help='保密词库路径')
    ap.add_argument('--keep', help='不脱敏词库路径')
    ap.add_argument('--with', dest='with_', default='', help='额外脱敏的类别，如：日期,金额')
    ap.add_argument('--without', default='', help='不脱敏的类别，如：单位名称')
    ap.add_argument('--keep-meta', action='store_true', help='保留 Word 文件的作者等属性')
    ap.add_argument('--keep-images', action='store_true', help='保留 Word 里的图片（图片中的信息不会被脱敏）')
    args = ap.parse_args()

    files, skipped = collect(args.inputs)
    if not files:
        print('没有找到可处理的文件。支持的格式：.docx .txt .md .csv .pdf（含扫描件）及常见图片（.jpg .png .heic 等）')
        if skipped:
            print('跳过 %d 个文件（%s）。' % (len(skipped), '；'.join(sorted({w for _, w in skipped}))))
        return 1

    enabled = {k for k, _, _, d in rc.CATEGORIES if d}
    enabled |= parse_cats(args.with_)
    enabled -= parse_cats(args.without)

    out_dir = Path(args.out).expanduser() if args.out else files[0].parent / '脱敏结果'
    rc.mkd(out_dir)
    # 对照表和核对清单含原文，放在原件旁边，不放进交给 AI 的“脱敏结果”文件夹
    map_path = Path(args.map).expanduser() if args.map else files[0].parent / MAP_NAME

    terms = rc.read_terms(args.terms)
    keep = [v for _, v in rc.read_terms(args.keep)]

    # 第一遍：读出全部文字，统一识别（同一个人在所有文件里用同一个占位符）
    texts, plan = [], []
    for f in files:
        ext = f.suffix.lower()
        texts.append(f.stem)  # 文件名里的当事人信息也要识别
        try:
            if ext == '.docx':
                ts = rc.docx_texts(f)
                texts.extend(ts)
                img_items = [] if args.keep_images else rc.docx_image_texts(f)
                for _, itxt in img_items:
                    texts.append(itxt)
                plan.append((f, 'docx', img_items))
            elif ext == '.pdf':
                t, err = rc.read_pdf(f)
                if err:
                    skipped.append((f.name, err))
                    continue
                texts.append(t)
                plan.append((f, 'pdf', t))
            elif ext in rc.IMAGE_EXTS:
                t, err = rc.read_image(f)
                if err:
                    skipped.append((f.name, err))
                    continue
                texts.append(t)
                plan.append((f, 'image', t))
            else:
                t = rc.read_text_file(f)
                texts.append(t)
                plan.append((f, 'text', t))
        except Exception as e:  # 单个文件出错不影响其他文件
            skipped.append((f.name, '读取失败（%s）' % type(e).__name__))

    entities = rc.build_entities(texts, enabled, terms, keep)
    mapping = rc.Mapping.load(map_path) if map_path.exists() else rc.Mapping()
    replacer = rc.make_replacer(entities, mapping)

    done, total = [], 0
    for f, kind, payload in plan:
        stem = rc.apply_names(f.stem, replacer)
        if kind == 'docx':
            dst = unique_path(out_dir / ('%s.脱敏.docx' % stem))
            n, _ = rc.rewrite_docx(f, dst, rc.literal_spans_fn(entities, mapping), clear_meta=not args.keep_meta, blank_images=not args.keep_images)
            if payload:
                raw_img_txt = '\n\n'.join('【附图 %d】\n%s' % (idx, itxt) for idx, itxt in payload)
                new_img_txt, n_img = replacer(raw_img_txt)
                img_dst = unique_path(out_dir / ('%s.附图.脱敏.txt' % stem))
                img_dst.write_text(new_img_txt, encoding='utf-8')
                n += n_img
        else:
            new, n = replacer(payload)
            suffix = '.txt' if kind in ('pdf', 'image') else f.suffix
            dst = unique_path(out_dir / ('%s.脱敏%s' % (stem, suffix)))
            dst.write_text(new, encoding='utf-8')
        total += n
        done.append((f, dst, n))

    mapping.save(map_path)

    # 统计各对象出现次数（只写进核对清单，不打印原文）
    counts = {}
    if entities:
        rx = re.compile('|'.join(re.escape(k) for k in sorted(entities, key=len, reverse=True)))
        for t in texts:
            for m in rx.finditer(t):
                counts[m.group(0)] = counts.get(m.group(0), 0) + 1
    review = map_path.parent / REVIEW_NAME
    lines = ['# 脱敏核对清单（含原文，仅供本人查看）', '',
             '> 这份清单和对照表都含原文，只保存在本机。请勿发给 AI 或他人。', '',
             '请逐条看一遍：漏掉的词写进“保密词库”，不该替换的词写进“不脱敏词库”，然后重新运行。', '',
             '| 占位符 | 类别 | 原文 | 出现次数 |', '| --- | --- | --- | --- |']
    for e in mapping.entries:
        if e['text'] in entities:
            lines.append('| %s | %s | %s | %d |' % (e['placeholder'], e['category'], e['text'].replace('|', '\\|'), counts.get(e['text'], 0)))
    review.write_text('\n'.join(lines) + '\n', encoding='utf-8')

    # 屏幕输出：只有统计和位置
    per_cat = {}
    for val, cat in entities.items():
        per_cat[cat] = per_cat.get(cat, 0) + 1
    print('脱敏完成（在本机离线处理，未联网，未上传云端）')
    print('已处理 %d 个文件：' % len(done))
    for f, dst, n in done:
        print('  %s（替换 %d 处）' % (dst, n))
    if per_cat:
        detail = ' · '.join('%s %d' % (rc.CAT_NAME[k], per_cat[k]) for k, _, _, _ in rc.CATEGORIES if k in per_cat)
        print('共替换 %d 处，涉及 %d 个对象：%s' % (total, len(entities), detail))
    else:
        print('没有识别到需要脱敏的信息。如有遗漏，请把相关词写进保密词库后重新运行（--terms）。')
    off = [rc.CAT_NAME[k] for k, _, _, _ in rc.CATEGORIES if k not in enabled]
    if off:
        print('未脱敏的类别：%s（需要时加参数 --with %s）' % ('、'.join(off), ','.join(off)))
    if skipped:
        print('跳过 %d 个文件（%s），名单见核对清单。' % (len(skipped), '；'.join(sorted({w for _, w in skipped}))))
        with review.open('a', encoding='utf-8') as fh:
            fh.write('\n## 已跳过的文件\n\n' + '\n'.join('- %s：%s' % (n, w) for n, w in skipped) + '\n')
    print('对照表（含原文）：%s' % map_path)
    print('核对清单（含原文）：%s' % review)
    print('提醒：对照表和核对清单只供本人核对与还原，请勿发给 AI。后续请只使用“.脱敏”文件。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
