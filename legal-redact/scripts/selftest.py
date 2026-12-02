#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自检：用内置的虚构样例，在临时文件夹里把“建立、脱敏、还原”完整跑一遍。

用法：python3 selftest.py
不读取你的任何文件，结束后自动删除临时文件夹。
"""
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import redact_core as rc  # noqa: E402

PARAS = [
    ['原告：欧阳明月，女，公民身份号码140105198604452281，联系电话13912345678。'],
    ['被告：晋阳示例建材有限公司，住所地太原市万柏林区示范路88号，法定代表人', '韩', '立新', '。'],
    ['证人苏晓禾全程参与交货。本案案号为（2025）晋0105民初1234号。'],
]
SECRETS = ['欧阳明月', '140105198604452281', '13912345678', '晋阳示例建材有限公司', '韩立新', '苏晓禾',
           '（2025）晋0105民初1234号', '太原市万柏林区示范路88号', '示例借款案']

CT = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
      '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')


def make_docx(path, paras):
    body = ''.join('<w:p>' + ''.join('<w:r><w:t>%s</w:t></w:r>' % run for run in p) + '</w:p>' for p in paras)
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           '<w:body>%s</w:body></w:document>' % body)
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', CT)
        z.writestr('_rels/.rels', RELS)
        z.writestr('word/document.xml', doc)


def run(*args):
    r = subprocess.run([sys.executable, str(HERE / 'workspace.py')] + list(args), capture_output=True, text=True, encoding='utf-8')
    if r.returncode != 0:
        raise SystemExit('运行失败：\n' + r.stdout + r.stderr)
    return r.stdout


def all_text(folder):
    out = ''
    for f in sorted(Path(folder).rglob('*')):
        if not f.is_file():
            continue
        out += str(f.relative_to(folder)) + '\n'
        if f.suffix == '.docx':
            with zipfile.ZipFile(f) as z:
                out += ''.join(rc._xml_unescape(z.read(n).decode('utf-8', 'ignore')) for n in z.namelist() if n.endswith('.xml'))
        else:
            out += f.read_text(encoding='utf-8')
    return out


def main():
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
    original = '\n'.join(''.join(p) for p in PARAS)
    with tempfile.TemporaryDirectory() as d:
        root = Path(d) / '律师脱敏'
        run('init', '--root', str(root))
        case = root / '1 放原件' / '示例借款案'
        case.mkdir()
        (case / '欧阳明月起诉状.txt').write_text(original, encoding='utf-8')
        make_docx(case / '证据目录.docx', PARAS)

        log = run('redact', '--root', str(root))
        ai = root / '2 交给AI'
        leaked = [s for s in SECRETS if s in log or s in all_text(ai)]
        assert not leaked, '原文出现在屏幕输出或交给 AI 的文件里：%s' % leaked
        red_txt = (ai / '案件01' / '【人名1】起诉状.脱敏.txt').read_text(encoding='utf-8')
        assert red_txt == '\n'.join(rc.docx_texts(ai / '案件01' / '证据目录.脱敏.docx')), '同一内容在两种格式中的占位符不一致'

        # 模拟 AI 在案件文件夹里写好成果
        (ai / '案件01' / '【人名1】代理意见.md').write_text(red_txt, encoding='utf-8')
        make_docx(ai / '案件01' / '律师函.docx', [[red_txt.splitlines()[0]]])
        log = run('restore', '--root', str(root))
        assert not [s for s in SECRETS if s in log], '还原时屏幕输出出现原文'
        back = root / '3 还原结果' / '示例借款案'
        assert (back / '欧阳明月代理意见.md').read_text(encoding='utf-8') == original, '文本还原与原文不一致'
        assert rc.docx_texts(back / '律师函.docx')[0] == original.splitlines()[0], 'Word 还原与原文不一致'
    print('自检通过：建立文件夹、脱敏（含 Word 跨段文字和文件名）、还原均正常。Python 版本 %s。' % sys.version.split()[0])
    return 0


if __name__ == '__main__':
    sys.exit(main())
