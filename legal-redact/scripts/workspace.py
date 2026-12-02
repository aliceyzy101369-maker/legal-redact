#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""律师脱敏工作文件夹：建立、脱敏、还原。

  python3 workspace.py go [--ws 工作空间] [附件…]        脱敏（推荐）：脚本自己判断就地还是放进“律师脱敏”，完成后打开核对清单
  python3 workspace.py back-any [--ws 工作空间]           还原（推荐），完成后打开还原结果
  python3 workspace.py prep 文件或文件夹…              就地脱敏：在文件所在的文件夹里生成“脱敏副本”（原件不动）
  python3 workspace.py back 案件文件夹                  就地还原：把“脱敏副本”里写好的成果还原到“还原结果”
  python3 workspace.py open 清单|结果 --in 案件文件夹    打开就地方式的核对清单、还原结果
  python3 workspace.py add 文件或文件夹… [--case 案件NN]   收下指定文件，复制进“1 放原件”并脱敏（原件不动）
  python3 workspace.py redact                         脱敏“1 放原件”里的全部材料，结果放进“2 交给AI”
  python3 workspace.py restore                        还原“2 交给AI”里写好的成果，结果放进“3 还原结果”
  python3 workspace.py open 原件|交给AI|结果|清单|词库|不脱敏词库 [--case 案件NN]
                                                      在访达或资源管理器里打开，给用户本人看
  python3 workspace.py status                         列出已有案件（只有编号和数量）
  python3 workspace.py init                           建立“律师脱敏”文件夹（其他命令第一次运行时也会自动建立）
  以上命令都可以加 --root 路径，指定“律师脱敏”文件夹的位置（默认在用户主目录下）。

原件、对照表、还原结果都不在“2 交给AI”里。AI 只读“2 交给AI”，原件就不会离开电脑。
屏幕输出只用案件编号（案件01……）和数字，不出现原文、原文件名或案件名称。
"""
import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import redact_core as rc  # noqa: E402

D_ORIG, D_AI, D_BACK, D_MAPS, D_APP = '1 放原件', '2 交给AI', '3 还原结果', '对照表（含原文）', 'app'
INDEX, INDEX_TXT = '案件编号.json', '案件编号.txt'
TERMS, KEEP = '保密词库.txt', '不脱敏词库.txt'
AI_NOTE = '使用约定.md'
H_AI, H_BACK, H_ID = '脱敏副本', '还原结果', '.案件编号'
UNGROUPED = '未分组'
TEXT_OUT = {'.txt', '.md', '.markdown', '.csv'}
RISKY_PARENTS = {'Desktop', 'Documents', 'Downloads', '桌面', '文稿', '文档', '下载', 'OneDrive', 'iCloud Drive'}
SKIP_HINT = {
    '.doc': '旧版 Word 格式，请另存为 .docx', '.wps': 'WPS 格式，请另存为 .docx',
    '.xlsx': '暂不支持表格文件，可另存为 .csv', '.xls': '暂不支持表格文件，可另存为 .csv', '.et': '暂不支持表格文件，可另存为 .csv',
    '.pptx': '暂不支持演示文稿', '.ppt': '暂不支持演示文稿', '.zip': '压缩包请先解压', '.rar': '压缩包请先解压',
}


def say(*a):
    print(*a)
    sys.stdout.flush()


def find_root(arg):
    if arg:
        return Path(arg).expanduser().resolve()
    if HERE.name == D_APP and (HERE.parent / D_ORIG).exists():
        return HERE.parent
    return Path.home() / '律师脱敏'


def ensure_dirs(root):
    for d in (D_ORIG, D_AI, D_BACK, D_MAPS):
        rc.mkd(root / d)


def load_index(root):
    p = root / D_MAPS / INDEX
    if p.exists():
        return json.loads(p.read_text(encoding='utf-8'))
    return {}


def save_index(root, index):
    (root / D_MAPS / INDEX).write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding='utf-8')
    lines = ['案件编号对照（含案件名称，只供本人查看，请勿发给 AI）', '']
    for case, ai in sorted(index.items(), key=lambda x: x[1]):
        lines.append('%s　=　%s' % (ai, case))
    (root / D_MAPS / INDEX_TXT).write_text('\n'.join(lines) + '\n', encoding='utf-8-sig')


def next_case_no(index):
    nums = [int(m.group(1)) for v in index.values() for m in [re.fullmatch(r'案件(\d+)', v)] if m]
    return '案件%02d' % (max(nums) + 1 if nums else 1)


def installed_version(root):
    p = root / D_APP / 'redact_core.py'
    if not p.exists():
        return None
    m = re.search(r"^VERSION = '([^']+)'", p.read_text(encoding='utf-8'), re.M)
    return m.group(1) if m else None


def ensure_ready(root):
    """第一次使用时自动建立文件夹；技能更新后同步“app”里的脚本。返回是否刚刚新建。"""
    if not (root / D_ORIG).exists():
        cmd_init(root, quiet=True)
        say('已在本机建立“律师脱敏”文件夹：%s' % root)
        warn_risky(root)
        return True
    if HERE != (root / D_APP).resolve() and installed_version(root) != rc.VERSION:
        install_app(root)
    return False


def case_by_no(index, case_no):
    want = case_no.strip()
    if re.fullmatch(r'\d+', want):
        want = '案件%02d' % int(want)
    for case, ai in index.items():
        if ai == want:
            return case, ai
    return None, want


# ---------------------------------------------------------------- init
def install_app(root):
    app = root / D_APP
    rc.mkd(app)
    for name in ('redact_core.py', 'ocr_engine.py', 'workspace.py'):
        shutil.copy2(HERE / name, app / name)
    if (HERE / 'vendor').is_dir():  # 随附的 PDF 组件
        copy_tree(HERE / 'vendor', app / 'vendor')
    lic = HERE.parent / 'LICENSE'
    if lic.exists():
        shutil.copy2(lic, app / 'LICENSE')
    write_launchers(root)
    (root / '使用说明.txt').write_text(GUIDE.replace('{VERSION}', rc.VERSION), encoding='utf-8-sig')
    (root / D_AI / AI_NOTE).write_text(AI_NOTE_TEXT, encoding='utf-8')


def warn_risky(root):
    hits = [p for p in root.parents if p.name in RISKY_PARENTS]
    if hits:
        say('注意：这个文件夹建在“%s”里面。很多人会把这个位置整体授权给 AI 工具，那样原件就可能被读到。' % hits[0].name)
        say('建议改建在用户主目录下：加上 --root ~/律师脱敏 重新建立。')


def cmd_init(root, quiet=False):
    ensure_dirs(root)
    install_app(root)
    tpl = HERE.parent / 'templates'
    for name in (TERMS, KEEP):
        dst = root / name
        if not dst.exists():
            src = tpl / name
            dst.write_text(src.read_text(encoding='utf-8') if src.exists() else '', encoding='utf-8-sig')
    if quiet:
        return 0
    say('已建立“律师脱敏”文件夹：%s' % root)
    say('')
    say('接下来：把原件放进“%s”（一个案件一个子文件夹），然后对 WorkBuddy 说“脱敏”，或者双击“脱敏”。' % D_ORIG)
    warn_risky(root)
    return 0


def write_launchers(root):
    for action, label in (('redact', '脱敏'), ('restore', '还原')):
        cmd = root / ('%s.command' % label)
        cmd.write_text(COMMAND_TPL.replace('{ACTION}', action).replace('{LABEL}', label), encoding='utf-8')
        cmd.chmod(cmd.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        bat = root / ('%s.bat' % label)
        bat.write_bytes(BAT_TPL.replace('{ACTION}', action).replace('\n', '\r\n').encode('gbk'))


# ---------------------------------------------------------------- redact
def list_cases(root):
    orig = root / D_ORIG
    cases = []
    loose = []
    for p in sorted(orig.iterdir()):
        if p.name.startswith('.') or p.name.startswith('~$'):
            continue
        if p.is_dir():
            cases.append((p.name, p, True))
        elif p.name not in (TERMS, KEEP):
            loose.append(p)
    if loose:
        cases.append((UNGROUPED, orig, False))
    return cases


def case_files(case_dir, recursive, exclude=()):
    items = case_dir.rglob('*') if recursive else case_dir.iterdir()
    ok, skipped = [], []
    for f in sorted(items):
        if not f.is_file():
            continue
        rel = f.relative_to(case_dir)
        if any(part.startswith('.') or part.startswith('~$') for part in rel.parts):
            continue
        if len(rel.parts) > 1 and rel.parts[0] in exclude:
            continue
        if f.name in (TERMS, KEEP) and f.parent == case_dir:
            continue
        ext = f.suffix.lower()
        if ext in rc.SUPPORTED:
            ok.append((f, rel))
        else:
            skipped.append((rel, SKIP_HINT.get(ext, '不支持的文件类型')))
    return ok, skipped


def read_terms_file(path):
    return rc.read_terms(path) if path.exists() else []


def docx_leftovers(path, entities):
    with zipfile.ZipFile(path) as z:
        blob = ''.join(rc._xml_unescape(z.read(n).decode('utf-8', 'ignore')) for n in z.namelist() if n.endswith('.xml') or n.endswith('.rels'))
    return {e: blob.count(e) for e in entities if e in blob}


def redact_files(root, case, ai_name, files, skipped, terms, keep, out_dir, map_path, checklist_path, keep_images=False, partial=False):
    warned = False
    texts, plan = [], []
    info_sum = {}
    for f, rel in files:
        texts.append(' '.join(rel.with_suffix('').parts))
        ext = f.suffix.lower()
        try:
            if ext == '.docx':
                texts.extend(rc.docx_texts(f))
                img_items = [] if keep_images else rc.docx_image_texts(f)
                for _, itxt in img_items:
                    texts.append(itxt)
                plan.append((f, rel, 'docx', img_items))
            elif ext == '.pdf':
                t, err, ocr_pages = rc.read_pdf(f, with_stats=True)
                if err:
                    skipped.append((rel, err))
                    continue
                if ocr_pages:
                    info_sum['pdf_ocr_pages'] = info_sum.get('pdf_ocr_pages', 0) + ocr_pages
                texts.append(t)
                plan.append((f, rel, 'pdf', t))
            elif ext in rc.IMAGE_EXTS:
                t, err = rc.read_image(f)
                if err:
                    skipped.append((rel, err))
                    continue
                info_sum['image_files_ocr'] = info_sum.get('image_files_ocr', 0) + 1
                texts.append(t)
                plan.append((f, rel, 'image', t))
            else:
                t = rc.read_text_file(f)
                texts.append(t)
                plan.append((f, rel, 'text', t))
        except Exception as e:  # 单个文件出错不影响其他文件
            skipped.append((rel, '读取失败（%s）' % type(e).__name__))

    enabled = {k for k, _, _, d in rc.CATEGORIES if d}
    mapping = rc.Mapping.load(map_path)
    if partial:  # 只处理部分文件时，沿用本案已识别出的对象，补充材料里没有称谓的名字也能替换
        by_name = {v: k for k, v in rc.CAT_NAME.items()}
        terms = list(terms) + [(by_name.get(e['category'], 'custom'), e['text']) for e in mapping.entries]
    entities = rc.build_entities(texts, enabled, terms, keep)
    replacer = rc.make_replacer(entities, mapping)
    rc.mkd(out_dir)

    outputs, rows, leftovers, n_case = [], [], [], 0
    for f, rel, kind, payload in plan:
        parts = [rc.apply_names(p, replacer) for p in rel.parts]
        stem = Path(parts[-1]).stem
        suffix = '.txt' if kind in ('pdf', 'image') else Path(parts[-1]).suffix
        out_rel = Path(*parts[:-1], '%s.脱敏%s' % (stem, suffix))
        dst = out_dir / out_rel
        rc.mkd(dst.parent)
        if kind == 'docx':
            n, info = rc.rewrite_docx(f, dst, rc.literal_spans_fn(entities, mapping), clear_meta=True, blank_images=not keep_images)
            for k, v in info.items():
                info_sum[k] = info_sum.get(k, 0) + v
            left = docx_leftovers(dst, entities)
            if payload:  # Word 内嵌截图识别出的文字另存一份纯文本脱敏件
                raw_img_txt = '\n\n'.join('【附图 %d】\n%s' % (idx, itxt) for idx, itxt in payload)
                new_img_txt, n_img = replacer(raw_img_txt)
                img_rel = Path(*parts[:-1], '%s.附图.脱敏.txt' % stem)
                (out_dir / img_rel).write_text(new_img_txt, encoding='utf-8')
                n += n_img
                info_sum['images_ocr'] = info_sum.get('images_ocr', 0) + len(payload)
                outputs.append(img_rel.as_posix())
                img_left = {e: new_img_txt.count(e) for e in entities if e in new_img_txt}
                if img_left:
                    leftovers.append((img_rel, img_left))
        else:
            new, n = replacer(payload)
            dst.write_text(new, encoding='utf-8')
            left = {e: new.count(e) for e in entities if e in new}
        if left:
            leftovers.append((out_rel, left))
        n_case += n
        outputs.append(out_rel.as_posix())
        rows.append((rel, out_rel, n))

    # 清理上次生成、这次已不再对应原件的旧文件（AI 写的文件不动）
    for old in mapping.meta.get('outputs', []):
        if partial and old not in outputs and (out_dir / old).exists():
            outputs.append(old)
        elif old not in outputs:
            p = out_dir / old
            if p.exists() and '.脱敏' in p.name:
                p.unlink()
    mapping.meta = {'case': case, 'ai_folder': ai_name, 'outputs': outputs}
    mapping.save(map_path)
    write_checklist(checklist_path, case, ai_name, rows, entities, mapping, texts, skipped, info_sum, leftovers, keep_images)

    per_cat = {}
    for cat in entities.values():
        per_cat[cat] = per_cat.get(cat, 0) + 1
    detail = ' · '.join('%s %d' % (rc.CAT_NAME[k], per_cat[k]) for k, _, _, _ in rc.CATEGORIES if k in per_cat)
    say('')
    say('%s：处理 %d 个文件，替换 %d 处%s' % (ai_name, len(rows), n_case, '（%s）' % detail if detail else ''))
    if info_sum.get('pdf_ocr_pages') or info_sum.get('image_files_ocr'):
        ocr_parts = []
        if info_sum.get('pdf_ocr_pages'):
            ocr_parts.append('扫描 PDF %d 页' % info_sum['pdf_ocr_pages'])
        if info_sum.get('image_files_ocr'):
            ocr_parts.append('图片 %d 张' % info_sum['image_files_ocr'])
        say('  已在本机离线文字识别：%s（手写字或红章遮挡处请留意核对清单）。' % '、'.join(ocr_parts))
    if info_sum.get('images_blanked'):
        if info_sum.get('images_ocr'):
            say('  Word 里的 %d 张图片已换成空白，其中 %d 张识别出文字并另存为“.附图.脱敏.txt”。' % (info_sum['images_blanked'], info_sum['images_ocr']))
        else:
            say('  Word 里的 %d 张图片已换成空白（未检出文字）。' % info_sum['images_blanked'])
    if info_sum.get('images_kept'):
        say('  注意：保留了 %d 张图片，图片中的信息没有脱敏。' % info_sum['images_kept'])
        warned = True
    if info_sum.get('images_left'):
        say('  注意：有 %d 张特殊格式的图片未能处理，交给 AI 前请在 Word 里删除。' % info_sum['images_left'])
        warned = True
    if info_sum.get('embeddings') or info_sum.get('charts'):
        say('  注意：有 %d 个嵌入文件或图表，其中的文字没有处理，交给 AI 前请检查。' % (info_sum.get('embeddings', 0) + info_sum.get('charts', 0)))
        warned = True
    if leftovers:
        say('  注意：有 %d 个文件里仍有原文未能替换（多在图表、文本框等特殊位置），清单见核对清单。交给 AI 前请处理。' % len(leftovers))
        warned = True
    if skipped:
        kinds = {}
        for _, why in skipped:
            kinds[why] = kinds.get(why, 0) + 1
        say('  跳过 %d 个文件：%s。名单见核对清单。' % (len(skipped), '；'.join('%s %d 个' % (k, v) for k, v in kinds.items())))
    if not entities:
        say('  没有识别到需要脱敏的信息。如有遗漏，请把相关词写进保密词库后再脱敏一次。')
    return n_case, warned


def cmd_redact(root, keep_images=False, only=None):
    ensure_dirs(root)
    index = load_index(root)
    g_terms = read_terms_file(root / TERMS)
    g_keep = [v for _, v in read_terms_file(root / KEEP)]
    cases = list_cases(root)
    if only is not None:
        cases = [c for c in cases if c[0] == only]
    if not cases:
        say('“%s”里还没有文件。' % D_ORIG)
        say('请把原件放进去（一个案件一个子文件夹），再脱敏一次。')
        return 2
    say('开始脱敏（在本机离线处理，不联网，不上传云端）')
    grand, warned = 0, False
    for case, cdir, recursive in cases:
        files, skipped = case_files(cdir, recursive)
        if case not in index:
            index[case] = UNGROUPED if case == UNGROUPED else next_case_no(index)
        ai_name = index[case]
        terms = g_terms + (read_terms_file(cdir / TERMS) if recursive else [])
        keep = g_keep + ([v for _, v in read_terms_file(cdir / KEEP)] if recursive else [])

        n_case, w = redact_files(root, case, ai_name, files, skipped, terms, keep, root / D_AI / ai_name,
                                 root / D_MAPS / ('%s.json' % case), root / D_MAPS / ('%s（核对清单）.md' % case), keep_images)
        grand += n_case
        warned = warned or w

    save_index(root, index)
    (root / D_AI / AI_NOTE).write_text(AI_NOTE_TEXT, encoding='utf-8')
    say('')
    say('完成，共替换 %d 处。' % grand)
    say('脱敏副本在：%s' % (root / D_AI))
    say('核对清单在：%s（含原文，只供本人查看）' % (root / D_MAPS))
    say('请先看一眼核对清单，确认无误再让 AI 处理。' if not warned else '有需要注意的地方，请先看核对清单，处理后再让 AI 处理。')
    return 0


# ---------------------------------------------------------------- add
def copy_tree(src, dst):
    for f in sorted(src.rglob('*')):
        if f.is_file() and not any(x.startswith('.') for x in f.relative_to(src).parts):
            t = dst / f.relative_to(src)
            rc.mkd(t.parent)
            shutil.copy2(f, t)


def clean_case_name(name):
    name = re.sub(r'[\\/:*?"<>|\r\n\t]', ' ', name).strip(' .')
    return name[:80] or '未命名案件'


def cmd_add(root, paths, case_no=None, keep_images=False):
    srcs = []
    for i, raw in enumerate(paths, 1):
        p = Path(raw).expanduser()
        if not p.exists():
            say('第 %d 个文件找不到，请确认路径。' % i)
            return 1
        srcs.append(p.resolve())
    orig = (root / D_ORIG).resolve()
    index = load_index(root)
    if case_no:
        case, ai = case_by_no(index, case_no)
        if case is None:
            say('没有找到%s。可以先运行 status 查看已有案件。' % ai)
            return 1
    else:
        first = srcs[0]
        try:  # 已经在“1 放原件”里：直接按所在的案件文件夹处理
            rel = first.relative_to(orig)
            case = rel.parts[0] if len(rel.parts) > 1 or first.is_dir() else UNGROUPED
        except ValueError:
            case = clean_case_name(first.name if first.is_dir() else first.stem)
    dest = orig / case if case != UNGROUPED else orig
    rc.mkd(dest)
    n = 0
    for p in srcs:
        try:
            p.relative_to(orig)
            continue  # 已在“1 放原件”里，不用复制
        except ValueError:
            pass
        if p.is_dir():
            copy_tree(p, dest / p.name if case_no else dest)
        else:
            shutil.copy2(p, dest / p.name)
        n += 1
    if n:
        say('已把 %d 份材料复制进“%s”（你原来位置的文件没有改动）。' % (n, D_ORIG))
    return cmd_redact(root, keep_images=keep_images, only=case)


# ---------------------------------------------------------------- 就地：在用户选定的文件夹里脱敏
def here_dir(raw):
    p = Path(raw).expanduser()
    if not p.exists():
        return None
    p = p.resolve()
    return p if p.is_dir() else p.parent


def here_id(case_dir):
    f = case_dir / H_AI / H_ID
    return f.read_text(encoding='utf-8').strip() if f.exists() else None


def here_paths(root, ai):
    return root / D_MAPS / ('就地-%s.json' % ai), root / D_MAPS / ('就地-%s（核对清单）.md' % ai)


def cmd_prep(root, paths, keep_images=False):
    srcs = []
    for i, raw in enumerate(paths, 1):
        p = Path(raw).expanduser()
        if not p.exists():
            say('第 %d 个文件找不到，请确认路径。' % i)
            return 1
        srcs.append(p.resolve())
    whole = any(p.is_dir() for p in srcs)
    case_dir = srcs[0] if srcs[0].is_dir() else srcs[0].parent
    if case_dir == Path.home().resolve() or case_dir.name in RISKY_PARENTS or case_dir == Path(case_dir.anchor):
        say('这个文件夹太大了（像是用户主目录、桌面、文稿或下载）。请选一个具体案件的文件夹。')
        return 1
    for p in srcs[1:]:
        if (p if p.is_dir() else p.parent) != case_dir:
            say('要脱敏的文件请放在同一个文件夹里，一次处理一个案件。')
            return 1
    ex = {H_AI, H_BACK}
    if whole:
        files, skipped = case_files(case_dir, True, exclude=ex)
    else:
        files, skipped = [], []
        for p in srcs:
            rel = p.relative_to(case_dir)
            if p.suffix.lower() in rc.SUPPORTED:
                files.append((p, rel))
            else:
                skipped.append((rel, SKIP_HINT.get(p.suffix.lower(), '不支持的文件类型')))
    if not files and not skipped:
        say('这个文件夹里没有可以脱敏的文件。')
        return 2
    index = load_index(root)
    key = '[就地]%s' % case_dir
    ai = here_id(case_dir) or index.get(key) or next_case_no(index)
    for k in [k for k, v in index.items() if v == ai and k.startswith('[就地]') and k != key]:
        del index[k]  # 文件夹被移动或改名后，沿用原编号
    index[key] = ai
    save_index(root, index)
    out_dir = case_dir / H_AI
    rc.mkd(out_dir)
    (out_dir / H_ID).write_text(ai, encoding='utf-8')
    (out_dir / AI_NOTE).write_text(HERE_NOTE_TEXT, encoding='utf-8')
    terms = read_terms_file(root / TERMS) + read_terms_file(case_dir / TERMS)
    keep = [v for _, v in read_terms_file(root / KEEP)] + [v for _, v in read_terms_file(case_dir / KEEP)]
    map_path, ck = here_paths(root, ai)
    say('开始脱敏（在本机离线处理，不联网，不上传云端）')
    n, warned = redact_files(root, key, ai, files, skipped, terms, keep, out_dir, map_path, ck, keep_images, partial=not whole)
    say('')
    say('完成。脱敏副本在这个文件夹的“%s”里，原件没有改动。' % H_AI)
    say('请先看一眼核对清单，确认无误再让 AI 处理。' if not warned else '有需要注意的地方，请先看核对清单，处理后再让 AI 处理。')
    return 0


def cmd_back(root, raw):
    case_dir = here_dir(raw)
    ai = here_id(case_dir) if case_dir else None
    if not ai:
        say('这个文件夹还没有脱敏过，没有可以还原的内容。')
        return 1
    map_path, _ = here_paths(root, ai)
    if not map_path.exists():
        say('找不到%s的对照表，无法还原。对照表应在：%s' % (ai, root / D_MAPS))
        return 1
    unknown = set()
    files = list(iter_outputs(case_dir / H_AI))
    if not files:
        say('“%s”里没有写好的成果。成果要存在“%s”里，文件名不要带“.脱敏”。' % (H_AI, H_AI))
        return 2
    n_files, n_rep = restore_case(root, None, case_dir / H_AI, files, unknown, map_path, case_dir / H_BACK)
    say('%s：还原 %d 个文件，共 %d 处。' % (ai, n_files, n_rep))
    if unknown:
        say('有 %d 个占位符在对照表里找不到，已原样保留：%s' % (len(unknown), '、'.join(sorted(unknown))))
        say('通常是写作时改动了占位符的写法，改回原样后再还原即可。')
    say('还原后的文件在这个文件夹的“%s”里（含原文，请勿再发给 AI）。' % H_BACK)
    return 0


# ---------------------------------------------------------------- go：一条命令，脚本自己判断
CHECKLISTS = []


def usable_ws(ws):
    if not ws:
        return None
    p = Path(ws).expanduser()
    if not p.is_dir():
        return None
    p = p.resolve()
    if p == Path.home().resolve() or p.name in RISKY_PARENTS or p == Path(p.anchor):
        return None
    return p


def cmd_go(root, items, ws=None, keep_images=False):
    ws_dir = usable_ws(ws)
    if ws and ws_dir is None:
        say('提示：工作空间是用户主目录、桌面、文稿或下载这类大文件夹，不在里面生成副本。')
    if not items:
        if ws_dir:
            rc_ = cmd_prep(root, [str(ws_dir)], keep_images)
        else:
            rc_ = cmd_redact(root, keep_images)
        auto_open(root)
        return rc_
    inside, outside = [], []
    for raw in items:
        p = Path(raw).expanduser()
        if not p.exists():
            say('有文件找不到，请确认路径。')
            return 1
        p = p.resolve()
        try:
            if ws_dir:
                p.relative_to(ws_dir)
                inside.append(p)
                continue
        except ValueError:
            pass
        outside.append(p)
    if ws_dir:
        for p in outside:  # 附件：复制进工作空间，副本和成果放在一起
            if p.is_dir():
                copy_tree(p, ws_dir / p.name)
                inside.append(ws_dir / p.name)
            else:
                shutil.copy2(p, ws_dir / p.name)
                inside.append(ws_dir / p.name)
        if outside:
            say('已把 %d 份附件复制进工作空间（原来的文件没有改动）。' % len(outside))
        groups = {}
        for p in inside:
            groups.setdefault(p if p.is_dir() else p.parent, []).append(p)
        rc_ = 0
        for g, ps in groups.items():
            rc_ = cmd_prep(root, [str(x) for x in ps], keep_images) or rc_
    else:
        rc_ = cmd_add(root, [str(p) for p in outside], None, keep_images)
    auto_open(root)
    return rc_


def auto_open(root):
    cks = [c for c in CHECKLISTS if c.exists()]
    if len(cks) == 1:
        if show(cks[0], text=True):
            say('核对清单已在你的电脑上打开（含原文，只供你本人查看）。')
    elif cks:
        if show(root / D_MAPS):
            say('核对清单所在的文件夹已在你的电脑上打开（含原文，只供你本人查看）。')


def cmd_restore_any(root, ws=None):
    ws_dir = usable_ws(ws)
    if ws_dir and here_id(ws_dir):
        r = cmd_back(root, str(ws_dir))
        if r == 0 and show(ws_dir / H_BACK):
            say('“%s”文件夹已在你的电脑上打开。' % H_BACK)
        return r
    r = cmd_restore(root)
    if r == 0 and show(root / D_BACK):
        say('“%s”文件夹已在你的电脑上打开。' % D_BACK)
    return r


# ---------------------------------------------------------------- open / status
OPEN_TARGETS = ['原件', '交给AI', '结果', '清单', '词库', '不脱敏词库', '文件夹']


def show(path, text=False):
    if os.environ.get('LEGAL_REDACT_NO_OPEN'):
        return True
    try:
        if sys.platform == 'darwin':
            subprocess.run(['open', '-t', str(path)] if text else ['open', str(path)], check=True)
        elif os.name == 'nt':
            if text:
                subprocess.Popen(['notepad.exe', str(path)])
            else:
                os.startfile(str(path))  # noqa
        else:
            subprocess.run(['xdg-open', str(path)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


def cmd_open(root, what, case_no=None, where=None):
    index = load_index(root)
    text, label = False, what
    if where:
        case_dir = here_dir(where)
        ai = here_id(case_dir) if case_dir else None
        if what == '清单' and ai:
            path, label, text = here_paths(root, ai)[1], '%s的核对清单' % ai, True
        elif what == '结果' and case_dir and (case_dir / H_BACK).exists():
            path, label = case_dir / H_BACK, '“%s”文件夹' % H_BACK
        elif what in ('清单', '结果'):
            say('这个文件夹还没有%s。' % ('脱敏过' if what == '清单' else '还原结果'))
            return 1
        else:
            where = None
    if where:
        pass
    elif what == '原件':
        path, label = root / D_ORIG, '“%s”文件夹' % D_ORIG
    elif what == '交给AI':
        path, label = root / D_AI, '“%s”文件夹' % D_AI
    elif what == '文件夹':
        path, label = root, '“律师脱敏”文件夹'
    elif what == '词库':
        path, label, text = root / TERMS, '保密词库', True
    elif what == '不脱敏词库':
        path, label, text = root / KEEP, '不脱敏词库', True
    elif what in ('结果', '清单'):
        case, ai = (case_by_no(index, case_no) if case_no else (None, None))
        if case_no and case is None:
            say('没有找到%s。' % ai)
            return 1
        if case is None and len(index) == 1:
            case, ai = next(iter(index.items()))
        if what == '结果':
            path = root / D_BACK / case if case and (root / D_BACK / case).exists() else root / D_BACK
            label = '“%s”里%s的文件夹' % (D_BACK, ai) if path != root / D_BACK else '“%s”文件夹' % D_BACK
        else:
            if case is None:
                path, label = root / D_MAPS, '“%s”文件夹' % D_MAPS
            else:
                path, label, text = root / D_MAPS / ('%s（核对清单）.md' % case), '%s的核对清单' % ai, True
                if not path.exists():
                    say('%s还没有核对清单，请先脱敏。' % ai)
                    return 1
    rc.mkd(path.parent)
    if text and not path.exists():
        path.write_text('', encoding='utf-8-sig')
    if show(path, text):
        say('已在你的电脑上打开%s。' % label)
    else:
        say('没能自动打开，请自己打开：%s' % path)
    if what in ('结果', '清单', '原件'):
        say('（含原文，只供你本人查看。）')
    return 0


def cmd_status(root):
    index = load_index(root)
    names = {c for c, _, _ in list_cases(root)}
    new = [c for c in names if c not in index]
    if not index and not new:
        say('还没有案件。“%s”是空的。' % D_ORIG)
        return 0
    for case, ai in sorted(index.items(), key=lambda x: x[1]):
        d = root / D_AI / ai
        reds = [f for f in d.rglob('*') if f.is_file() and '.脱敏' in f.name] if d.exists() else []
        outs = list(iter_outputs(d)) if d.exists() else []
        back = (root / D_BACK / case).exists()
        gone = '' if case in names else '（原件已移走）'
        say('%s：脱敏副本 %d 份，写好的成果 %d 份%s%s' % (ai, len(reds), len(outs), '，已还原过' if back else '', gone))
    if new:
        say('“%s”里还有 %d 个案件没有脱敏。' % (D_ORIG, len(new)))
    return 0


def write_checklist(checklist_path, case, ai_name, rows, entities, mapping, texts, skipped, info, leftovers, keep_images):
    counts = {}
    if entities:
        rx = re.compile('|'.join(re.escape(k) for k in sorted(entities, key=len, reverse=True)))
        for t in texts:
            for m in rx.finditer(t):
                counts[m.group(0)] = counts.get(m.group(0), 0) + 1
    L = ['# 核对清单：%s（%s）' % (case, ai_name), '',
         '> 含原文，只供本人查看。请勿发给 AI 或他人。', '',
         '请逐条看一遍：漏掉的词写进保密词库，不该替换的词写进不脱敏词库，然后再脱敏一次。占位符编号保持不变。', '']
    if leftovers or info.get('images_left') or info.get('embeddings') or info.get('charts') or (keep_images and info.get('images_kept')):
        L += ['## 需要处理', '']
        for out_rel, left in leftovers:
            L.append('- “%s”中仍有原文：%s' % (out_rel.as_posix(), '、'.join('%s（%d 处）' % (k, v) for k, v in left.items())))
        if info.get('images_left'):
            L.append('- 有 %d 张特殊格式的图片未能处理，请在交给 AI 的文件里手动删除。' % info['images_left'])
        if info.get('embeddings') or info.get('charts'):
            L.append('- 有 %d 个嵌入文件或图表，其中的文字没有处理，请检查。' % (info.get('embeddings', 0) + info.get('charts', 0)))
        if keep_images and info.get('images_kept'):
            L.append('- 保留了 %d 张图片，图片中的信息没有脱敏。' % info['images_kept'])
        L.append('')
    L += ['## 文件', '', '| 原件 | 交给 AI 的文件 | 替换处数 |', '| --- | --- | --- |']
    for rel, out_rel, n in rows:
        L.append('| %s | %s/%s | %d |' % (rel.as_posix(), ai_name, out_rel.as_posix(), n))
    for rel, why in skipped:
        L.append('| %s | 已跳过：%s | — |' % (rel.as_posix(), why))
    if info.get('pdf_ocr_pages') or info.get('image_files_ocr'):
        L += ['', '扫描件与图片已在本机离线识别文字（扫描 PDF %d 页，图片 %d 张）。手写字、印章压字处偶有误认，请重点核对上方列表。' % (info.get('pdf_ocr_pages', 0), info.get('image_files_ocr', 0))]
    if info.get('images_blanked'):
        if info.get('images_ocr'):
            L += ['', 'Word 里的 %d 张图片已换成空白，其中 %d 张识别出文字并脱敏另存为“.附图.脱敏.txt”。' % (info['images_blanked'], info['images_ocr'])]
        else:
            L += ['', 'Word 里的 %d 张图片已换成空白（未识别出文字）。' % info['images_blanked']]
    L += ['', '## 替换对照', '', '| 占位符 | 类别 | 原文 | 出现次数 |', '| --- | --- | --- | --- |']
    for e in mapping.entries:
        if e['text'] in entities:
            L.append('| %s | %s | %s | %d |' % (e['placeholder'], e['category'], e['text'].replace('|', '\\|'), counts.get(e['text'], 0)))
    rc.mkd(checklist_path.parent)
    checklist_path.write_text('\n'.join(L) + '\n', encoding='utf-8')
    if checklist_path not in CHECKLISTS:
        CHECKLISTS.append(checklist_path)


# ---------------------------------------------------------------- restore
def cmd_restore(root):
    ensure_dirs(root)
    index = load_index(root)
    by_ai = {v: k for k, v in index.items()}
    ai_root = root / D_AI
    total_files, unknown_all, skipped_dirs, loose = 0, set(), [], []
    for p in sorted(ai_root.iterdir()):
        if p.name.startswith('.'):
            continue
        if p.is_file():
            if p.name != AI_NOTE and p.suffix.lower() in TEXT_OUT | {'.docx'}:
                loose.append(p)
            continue
        if p.name not in by_ai:
            skipped_dirs.append(p.name)
            continue
        n_files, n_rep = restore_case(root, by_ai[p.name], p, list(iter_outputs(p)), unknown_all)
        if n_files:
            say('%s：还原 %d 个文件，共 %d 处' % (p.name, n_files, n_rep))
        total_files += n_files
    if loose:
        if len(by_ai) == 1:
            ai_name = next(iter(by_ai))
            n_files, n_rep = restore_case(root, by_ai[ai_name], ai_root, loose, unknown_all)
            say('“%s”根目录：还原 %d 个文件，共 %d 处（按%s还原）' % (D_AI, n_files, n_rep, ai_name))
            total_files += n_files
        else:
            say('“%s”根目录下有 %d 个文件，无法判断属于哪个案件，已跳过。请移到对应的案件文件夹后再还原。' % (D_AI, len(loose)))
    for d in skipped_dirs:
        say('文件夹“%s”不是本工具生成的案件文件夹，已跳过。' % d)
    if unknown_all:
        say('有 %d 个占位符在对照表里找不到，已原样保留：%s' % (len(unknown_all), '、'.join(sorted(unknown_all))))
        say('通常是写作时改动了占位符的写法，改回原样后再还原即可。')
    if total_files:
        say('完成。还原后的文件在：%s（含原文，请勿再发给 AI）' % (root / D_BACK))
    else:
        say('没有找到需要还原的文件。写好的成果要保存在“%s”下对应的案件文件夹里，文件名不要带“.脱敏”。' % D_AI)
        return 2
    return 0


def iter_outputs(case_dir):
    for f in sorted(case_dir.rglob('*')):
        if not f.is_file() or f.name.startswith('.') or f.name.startswith('~$'):
            continue
        if '.脱敏' in f.name or f.name == AI_NOTE:
            continue
        if f.suffix.lower() in TEXT_OUT | {'.docx'}:
            yield f


def restore_case(root, case, base, files, unknown_all, map_path=None, out_dir=None):
    mapping = rc.Mapping.load(map_path or root / D_MAPS / ('%s.json' % case))
    out_dir = out_dir or root / D_BACK / case
    back = mapping.by_placeholder()
    n_files, n_rep = 0, 0
    for f in files:
        rel = f.relative_to(base)
        out = out_dir / Path(*[rc.restore_name(x, back) for x in rel.parts])
        rc.mkd(out.parent)
        if f.suffix.lower() == '.docx':
            n, _ = rc.rewrite_docx(f, out, rc.literal_spans_fn(back), clear_meta=False)
            for t in rc.docx_texts(f):
                unknown_all |= {m.group(0) for m in rc.PH_RE.finditer(t) if rc._norm_ph(m) not in back}
        else:
            text = rc.read_text_file(f)
            cnt = [0]

            def sub(m):
                key = rc._norm_ph(m)
                if key in back:
                    cnt[0] += 1
                    return back[key]
                unknown_all.add(m.group(0))
                return m.group(0)
            out.write_text(rc.PH_RE.sub(sub, text), encoding='utf-8')
            n = cnt[0]
        n_files += 1
        n_rep += n
    return n_files, n_rep


# ---------------------------------------------------------------- 文本模板
COMMAND_TPL = r'''#!/bin/bash
# 律师脱敏：双击运行（{LABEL}）
cd "$(dirname "$0")" || exit 1
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; then
  echo "需要 Python 3.8 或以上。"
  echo "如果刚才弹出了安装“命令行开发者工具”的提示，请点“安装”，装好后再双击一次。"
  echo "也可以从 https://www.python.org/downloads/ 下载安装。"
else
  python3 "app/workspace.py" {ACTION} --root "$(pwd)"
fi
echo
read -n 1 -s -r -p "按任意键关闭窗口"
echo
'''

BAT_TPL = r'''@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
set "PY="
where py >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if defined PY goto check
where python >nul 2>nul
if not errorlevel 1 set "PY=python"
if not defined PY goto nopy
:check
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" >nul 2>nul
if errorlevel 1 goto nopy
%PY% "app\workspace.py" {ACTION} --root "%~dp0."
goto done
:nopy
echo 需要 Python 3.8 或以上。请从 https://www.python.org/downloads/ 下载安装，
echo 安装时勾选“Add python.exe to PATH”，装好后再双击一次。
:done
echo.
pause
'''

AI_NOTE_TEXT = '''# 给 AI 的使用约定

这个文件夹里的文件都已在用户电脑上脱敏：当事人信息已替换为【人名1】【单位1】【证件号码1】这样的占位符。

- 回答和写作中原样保留占位符，不要猜测、补全或改写占位符。
- 写好的成果保存到对应的案件文件夹（如“案件01”），格式用 .docx、.md 或 .txt，文件名不要带“.脱敏”。用户之后会在本机还原。
- 只读本文件夹里的文件。不要读取上级文件夹“律师脱敏”里的其他内容，那里有原件和对照表。
'''

HERE_NOTE_TEXT = '''# 给 AI 的使用约定

这个“脱敏副本”文件夹里的文件都已在用户电脑上脱敏：当事人信息已替换为【人名1】【单位1】这样的占位符。

- 只读本文件夹里的文件。上一级文件夹里是原件，不要读取、列出或搜索。
- 回答和写作中原样保留占位符，不要猜测、补全或改写占位符。
- 写好的成果保存在本文件夹里，格式用 .docx、.md 或 .txt，文件名不要带“.脱敏”。用户之后会在本机还原。
- 成果是正式文本，正文里不要写“脱敏副本”“案件编号”“占位符”这类字眼。
'''

GUIDE = '''律师脱敏 · 使用说明（版本 {VERSION}）

这个文件夹只在你的电脑上。原件、对照表和还原结果都留在这里，AI 只读“2 交给AI”。

一、在 WorkBuddy 里用（推荐）
装好“律师文书脱敏与还原”技能后，直接跟它说：
- “脱敏”：把原件放进“1 放原件”后说这句。也可以直接附上文件说“脱敏这份”，它会把文件复制进来再处理，原件不动。
- “帮我审一下案件01 的合同”：它只读脱敏副本，成果存回“2 交给AI/案件01”。
- “打开核对清单”“打开保密词库”：在你电脑上打开给你看，AI 不读。
- “还原”：成品在“3 还原结果”里，按案件名称分好。

二、不用 WorkBuddy 时
1. 把原件放进“1 放原件”，一个案件建一个子文件夹，例如“1 放原件/某某借款案/起诉状.docx”。
2. 双击“脱敏”（Mac 用“脱敏.command”，Windows 用“脱敏.bat”）。
3. 把“2 交给AI/案件01”里的文件上传给豆包、DeepSeek、Kimi、元宝等，
   请它在回答中原样保留【人名1】这样的占位符。把它写好的成果保存回“2 交给AI/案件01”。
4. 双击“还原”。成品在“3 还原结果”里。

三、看核对清单、补充词库
- 每次脱敏都会在“对照表（含原文）”里生成核对清单。请看一眼有没有漏掉或误替换的词。
- 漏掉的词写进“保密词库.txt”（每行一个，可写“人名:张三”）；
  只对某个案件有效的，在“1 放原件/该案件”里新建同名文件。
- 不该替换的词（本所名称、开户银行）写进“不脱敏词库.txt”。
改完再脱敏一次，已有的占位符编号保持不变。
案件编号和案件名称的对应关系在“对照表（含原文）/案件编号.txt”。

四、注意
- 不要把整个“律师脱敏”文件夹或用户主目录设为 AI 的工作空间。
- 不要把原文粘贴进对话框。
- 扫描版 PDF、拍照证据（.jpg/.png/.heic 等）会在本机离线识别文字并输出为纯文本脱敏件；Word 里的图片会换成空白，若识别出文字会另存为“.附图.脱敏.txt”。手写体或印章遮挡处请结合核对清单检查。
- “对照表（含原文）”丢了就无法还原。请和案卷一起妥善保存，结案后可以删除。
- 第一次双击时，Mac 可能提示“无法验证开发者”：打开“系统设置 → 隐私与安全性”，点“仍要打开”。
  Windows 可能提示“已保护你的电脑”：点“更多信息 → 仍要运行”。
'''


def main():
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
    ap = argparse.ArgumentParser(description='律师脱敏工作文件夹')
    ap.add_argument('action', choices=['go', 'back-any', 'init', 'prep', 'back', 'add', 'redact', 'restore', 'open', 'status'])
    ap.add_argument('items', nargs='*', help='add：要收下的文件或文件夹；open：要打开的位置')
    ap.add_argument('--case', help='案件编号，例如 案件01 或 1')
    ap.add_argument('--in', '--ws', dest='where', help='工作空间（案件所在的文件夹）')
    ap.add_argument('--root', help='“律师脱敏”文件夹的位置（默认在用户主目录下）')
    ap.add_argument('--keep-images', action='store_true', help='保留 Word 里的图片（图片中的信息不会被脱敏）')
    args = ap.parse_args()
    root = find_root(args.root)
    if args.action == 'init':
        return cmd_init(root)
    ensure_ready(root)
    if args.action == 'go':
        return cmd_go(root, args.items, args.where, args.keep_images)
    if args.action == 'back-any':
        return cmd_restore_any(root, args.where)
    if args.action == 'prep':
        if not args.items:
            say('请给出要脱敏的文件或文件夹。')
            return 1
        return cmd_prep(root, args.items, args.keep_images)
    if args.action == 'back':
        if not args.items:
            say('请给出案件所在的文件夹。')
            return 1
        return cmd_back(root, args.items[0])
    if args.action == 'add':
        if not args.items:
            say('请给出要脱敏的文件。')
            return 1
        return cmd_add(root, args.items, args.case, args.keep_images)
    if args.action == 'redact':
        if args.case:
            case, ai = case_by_no(load_index(root), args.case)
            if case is None:
                say('没有找到%s。' % ai)
                return 1
            return cmd_redact(root, keep_images=args.keep_images, only=case)
        return cmd_redact(root, keep_images=args.keep_images)
    if args.action == 'restore':
        return cmd_restore(root)
    if args.action == 'open':
        what = args.items[0] if args.items else '文件夹'
        if what not in OPEN_TARGETS:
            say('可以打开的位置：%s' % '、'.join(OPEN_TARGETS))
            return 1
        return cmd_open(root, what, args.case, args.where)
    return cmd_status(root)


if __name__ == '__main__':
    sys.exit(main())
