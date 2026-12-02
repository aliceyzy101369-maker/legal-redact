# -*- coding: utf-8 -*-
"""回归测试：对 samples 里的虚构样例脱敏，检查原文无残留、还原与原文一致。
用法：python3 tests/test_redact.py"""
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / 'legal-redact' / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import redact_core as rc  # noqa: E402

SECRETS = ['欧阳明月', '140105198604452281', '13912345678', '晋阳示例建材有限公司', '韩立新', '苏晓禾',
           '（2025）晋0105民初1234号', '太原市小店区坞城路123号5栋2单元301室', '91140105MA0L12345X',
           '6222 0205 1234 5678 901', '赵丽丽', '李明', '王五', '陈静', '周建国', '孙丽', 'sunli@example.com',
           '0351-7654321', '91140100MA0K98765Y', '和信示例软件有限公司', '并州示例信息技术有限公司',
           '140106197901013318', '13698765432', '山西示范律师事务所']
NOT_TOUCHED = ['太原市万柏林区人民法院', '太原仲裁委员会', '30日内']


def run(*args):
    r = subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True, encoding='utf-8')
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout


def blob(path):
    if path.suffix == '.docx':
        with zipfile.ZipFile(path) as z:
            return ''.join(z.read(n).decode('utf-8', 'ignore') for n in z.namelist() if n.endswith('.xml'))
    return path.read_text(encoding='utf-8')


def main():
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        for f in (ROOT / 'tests' / 'samples').iterdir():
            if f.suffix in ('.txt', '.md', '.docx'):
                shutil.copy(f, d / f.name)
        log = run(SCRIPTS / 'redact.py', d)
        assert not any(s in log for s in SECRETS), '屏幕输出含原文'
        out = d / '脱敏结果'
        reds = [p for p in out.iterdir() if '.脱敏' in p.name]
        assert len(reds) == 3, reds
        for p in reds:
            text = blob(p)
            leaks = [s for s in SECRETS if s in text]
            assert not leaks, '%s 残留 %s' % (p.name, leaks)
        joined = ''.join(blob(p) for p in reds)
        for s in NOT_TOUCHED:
            assert s in joined, '不该替换的内容被替换了：%s' % s
        assert not (out / '对照表_含原文_勿发送.json').exists(), '对照表不应放在交给 AI 的文件夹里'
        run(SCRIPTS / 'restore.py', *reds, '--map', d / '对照表_含原文_勿发送.json')
        for p in reds:
            src = d / p.name.replace('.脱敏', '')
            back = out / p.name.replace('.脱敏', '.还原')
            if p.suffix == '.docx':
                assert rc.docx_texts(src) == rc.docx_texts(back), 'Word 还原不一致'
            else:
                assert src.read_text(encoding='utf-8') == back.read_text(encoding='utf-8'), '%s 还原不一致' % p.name
    print('命令行方式通过：3 个样例无原文残留，还原与原文一致。')
    test_workspace()
    print('工作文件夹方式通过：交给 AI 的文件夹里没有原文、案件名称和原文件名。')
    test_add()
    print('收件方式通过：附件复制进本机后脱敏，原件不动，补充材料沿用编号，还原正确。')
    test_prep()
    print('就地方式通过：在用户选定的文件夹里脱敏、还原，对照表不在该文件夹，多案件分开编号。')
    test_go()
    print('一条命令方式通过：工作空间、附件、无工作空间三种情况都正确，沙箱建文件夹报错也不影响。')
    test_pdf()
    print('PDF 通过：不依赖电脑上的组件，跨行的地址、名称也能替换。')
    test_ocr()
    print('扫描件与图片离线识别通过：扫描版 PDF、拍照证据、Word 内嵌截图均完成识别脱敏且无原文残留。')


def test_workspace():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d) / '律师脱敏'
        run(SCRIPTS / 'workspace.py', 'init', '--root', root)
        case = root / '1 放原件' / '欧阳明月诉晋阳建材'
        case.mkdir()
        for f in (ROOT / 'tests' / 'samples').iterdir():
            if f.suffix in ('.txt', '.md', '.docx'):
                shutil.copy(f, case / ('欧阳明月' + f.name))
        (case / '保密词库.txt').write_text('单位:晋阳建材\n', encoding='utf-8')
        log = run(SCRIPTS / 'workspace.py', 'redact', '--root', root)
        ai = root / '2 交给AI'
        names = '\n'.join(str(p.relative_to(ai)) for p in ai.rglob('*'))
        content = ''.join(blob(p) for p in ai.rglob('*') if p.is_file())
        for s in SECRETS + ['晋阳建材']:
            assert s not in log, '屏幕输出含原文：%s' % s
            assert s not in names, '文件名或文件夹名含原文：%s' % s
            assert s not in content, '交给 AI 的文件含原文：%s' % s
        assert not any(p.name.endswith('.json') for p in ai.rglob('*')), '对照表不应在交给 AI 的文件夹里'


def test_add():
    os.environ['LEGAL_REDACT_NO_OPEN'] = '1'
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        down = d / '下载'
        down.mkdir()
        a = down / '欧阳明月起诉状.txt'
        b = down / '判决书.docx'
        shutil.copy(ROOT / 'tests' / 'samples' / '起诉状.txt', a)
        shutil.copy(ROOT / 'tests' / 'samples' / '民事判决书节选.docx', b)
        before = {p.name: p.read_bytes() for p in down.iterdir()}
        root = d / '律师脱敏'  # 不事先 init：第一次收件时应自动建立
        logs = [run(SCRIPTS / 'workspace.py', 'add', a, '--root', root),
                run(SCRIPTS / 'workspace.py', 'add', b, '--case', '1', '--root', root),
                run(SCRIPTS / 'workspace.py', 'status', '--root', root),
                run(SCRIPTS / 'workspace.py', 'open', '清单', '--root', root)]
        assert {p.name: p.read_bytes() for p in down.iterdir()} == before, '原位置的文件被改动了'
        ai = root / '2 交给AI'
        assert sorted(p.name for p in (ai / '案件01').iterdir()) == ['【人名1】起诉状.脱敏.txt', '判决书.脱敏.docx']
        assert not (ai / '案件02').exists(), '补充材料应沿用案件01'
        content = ''.join(blob(p) for p in ai.rglob('*') if p.is_file())
        for s in SECRETS:
            for log in logs:
                assert s not in log, '屏幕输出含原文：%s' % s
            assert s not in content, '交给 AI 的文件含原文：%s' % s
        assert '欧阳明月' not in ''.join(logs), '屏幕输出含案件名称'
        (ai / '案件01' / '代理意见.md').write_text('【人名1】诉【单位1】一案代理意见\n', encoding='utf-8')
        log = run(SCRIPTS / 'workspace.py', 'restore', '--root', root)
        assert '欧阳明月' not in log
        back = next((root / '3 还原结果').rglob('代理意见.md')).read_text(encoding='utf-8')
        assert back.startswith('欧阳明月诉晋阳示例建材有限公司'), back
        # 双击启动文件调用的是“app”里的副本，也要能用
        run(root / 'app' / 'workspace.py', 'status', '--root', root)


def test_prep():
    os.environ['LEGAL_REDACT_NO_OPEN'] = '1'
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        root = d / '律师脱敏'
        case = d / '案卷' / '欧阳明月诉晋阳建材'
        case.mkdir(parents=True)
        shutil.copy(ROOT / 'tests' / 'samples' / '起诉状.txt', case / '欧阳明月起诉状.txt')
        shutil.copy(ROOT / 'tests' / 'samples' / '民事判决书节选.docx', case / '判决书.docx')
        before = {p.name: p.read_bytes() for p in case.iterdir()}
        logs = [run(SCRIPTS / 'workspace.py', 'prep', case / '欧阳明月起诉状.txt', '--root', root),
                run(SCRIPTS / 'workspace.py', 'prep', case / '判决书.docx', '--root', root),
                run(SCRIPTS / 'workspace.py', 'prep', case, '--root', root),
                run(SCRIPTS / 'workspace.py', 'open', '清单', '--in', case, '--root', root)]
        assert {p.name: p.read_bytes() for p in case.iterdir() if p.is_file()} == before, '原件被改动了'
        ai = case / '脱敏副本'
        assert sorted(p.name for p in ai.iterdir() if p.suffix != '.md' and not p.name.startswith('.')) == ['【人名1】起诉状.脱敏.txt', '判决书.脱敏.docx']
        assert not any(p.suffix == '.json' for p in case.rglob('*')), '对照表不应在案件文件夹里'
        content = ''.join(blob(p) for p in ai.iterdir() if '.脱敏' in p.name)
        for s in SECRETS:
            assert s not in content, '脱敏副本含原文：%s' % s
            for log in logs:
                assert s not in log, '屏幕输出含原文：%s' % s
        (ai / '答辩要点.md').write_text('【人名1】诉【单位1】答辩要点\n', encoding='utf-8')
        log = run(SCRIPTS / 'workspace.py', 'back', case, '--root', root)
        assert '欧阳明月' not in log
        back = (case / '还原结果' / '答辩要点.md').read_text(encoding='utf-8')
        assert back.startswith('欧阳明月诉晋阳示例建材有限公司'), back
        other = d / '案卷' / '另一案'
        other.mkdir()
        shutil.copy(ROOT / 'tests' / 'samples' / '技术服务合同.md', other / '合同.md')
        assert '案件02' in run(SCRIPTS / 'workspace.py', 'prep', other, '--root', root)


SHIM = '''import os, sys, runpy, pathlib
_m = os.mkdir
def bad(p, mode=0o777, *a, **k):
    if os.path.isdir(p): raise FileExistsError(p)
    return _m(p, mode)
os.mkdir = bad
_pm = pathlib.Path.mkdir
def badp(self, mode=0o777, parents=False, exist_ok=False):
    if self.is_dir(): raise FileExistsError(str(self))
    return _pm(self, mode, parents, exist_ok)
pathlib.Path.mkdir = badp
s = sys.argv[1]; sys.argv = sys.argv[1:]; sys.path.insert(0, os.path.dirname(s))
runpy.run_path(s, run_name='__main__')
'''


def test_go():
    os.environ['LEGAL_REDACT_NO_OPEN'] = '1'
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        shim = d / 'shim.py'
        shim.write_text(SHIM, encoding='utf-8')  # 模拟 WorkBuddy 沙箱：文件夹已存在时建文件夹会报错
        root, ws, att = d / '律师脱敏', d / '案卷' / '测试借款案', d / '附件'
        ws.mkdir(parents=True)
        att.mkdir()
        shutil.copy(ROOT / 'tests' / 'samples' / '起诉状.txt', ws / '欧阳明月起诉状.txt')
        shutil.copy(ROOT / 'tests' / 'samples' / '民事判决书节选.docx', att / '判决书.docx')
        shutil.copy(ROOT / 'tests' / 'samples' / '技术服务合同.md', att / '合同.md')
        W = SCRIPTS / 'workspace.py'
        logs = [run(shim, W, 'go', '--ws', ws, '--root', root),
                run(shim, W, 'go', '--ws', ws, '--root', root),
                run(shim, W, 'go', att / '判决书.docx', '--ws', ws, '--root', root),
                run(shim, W, 'go', att / '合同.md', '--root', root)]
        assert (att / '判决书.docx').exists() and (ws / '判决书.docx').exists()
        ai = ws / '脱敏副本'
        assert sorted(p.name for p in ai.iterdir() if '.脱敏' in p.name) == ['【人名1】起诉状.脱敏.txt', '判决书.脱敏.docx']
        assert (root / '2 交给AI' / '案件02' / '合同.脱敏.md').exists(), '没有工作空间时应放进“律师脱敏”'
        for s in SECRETS:
            for log in logs:
                assert s not in log, '屏幕输出含原文：%s' % s
        (ai / '要点.md').write_text('【人名1】要点\n', encoding='utf-8')
        run(shim, W, 'back-any', '--ws', ws, '--root', root)
        assert (ws / '还原结果' / '要点.md').read_text(encoding='utf-8').startswith('欧阳明月')


def test_pdf():
    os.environ['LEGAL_REDACT_NO_OPEN'] = '1'
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        ws = d / 'PDF案'
        ws.mkdir()
        for name in ('起诉状.pdf', '民事判决书节选.pdf'):
            shutil.copy(ROOT / 'tests' / 'samples' / name, ws / name)
        # -S：不加载电脑上已装的组件，确认用的是技能随附的 pypdf
        r = subprocess.run([sys.executable, '-S', '-I', str(SCRIPTS / 'workspace.py'), 'go', '--ws', str(ws), '--root', str(d / '律师脱敏')],
                           capture_output=True, text=True, encoding='utf-8')
        assert r.returncode == 0, r.stdout + r.stderr
        outs = sorted((ws / '脱敏副本').glob('*.脱敏.txt'))
        assert len(outs) == 2, r.stdout
        text = ''.join(p.read_text(encoding='utf-8') for p in outs)
        leaks = [s for s in SECRETS if s in text and s not in ('sunli@example.com', '0351-7654321', '91140100MA0K98765Y', '和信示例软件有限公司', '并州示例信息技术有限公司', '13698765432')]
        assert not leaks, 'PDF 残留：%s' % leaks
        assert '太原市万柏林区人民法院' in text


_MAKE_SCAN_JXA = r'''
ObjC.import("Foundation");
ObjC.import("AppKit");
ObjC.import("PDFKit");

function run(argv) {
    var srcPdf = argv[0], outPng = argv[1], outScanPdf = argv[2];
    var doc = $.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath($(srcPdf)));
    var page = doc.pageAtIndex(0);
    var b = page.boundsForBox($.kPDFDisplayBoxMediaBox);
    var w = Math.round(b.size.width * 2.5), h = Math.round(b.size.height * 2.5);
    var img = page.thumbnailOfSizeForBox($.NSMakeSize(w, h), $.kPDFDisplayBoxMediaBox);
    var tiff = img.TIFFRepresentation;
    var rep = $.NSBitmapImageRep.imageRepWithData(tiff);
    var png = rep.representationUsingTypeProperties($.NSBitmapImageFileTypePNG, $.NSDictionary.dictionary);
    png.writeToFileAtomically($(outPng), true);
    var scanDoc = $.PDFDocument.alloc.init;
    var imgPage = $.PDFPage.alloc.initWithImage(img);
    scanDoc.insertPageAtIndex(imgPage, 0);
    scanDoc.writeToFile($(outScanPdf));
    return "ok";
}
'''


def test_ocr():
    if sys.platform != 'darwin':
        return
    os.environ['LEGAL_REDACT_NO_OPEN'] = '1'
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        ws = d / '扫描测试案'
        ws.mkdir()
        jxa = d / 'make_scan.js'
        jxa.write_text(_MAKE_SCAN_JXA, encoding='utf-8')
        png_path = ws / '欧阳明月起诉状照片.png'
        scan_pdf = ws / '证据卷扫描件.pdf'
        subprocess.run(
            ['/usr/bin/osascript', '-l', 'JavaScript', str(jxa),
             str(ROOT / 'tests' / 'samples' / '起诉状.pdf'), str(png_path), str(scan_pdf)],
            check=True, capture_output=True, text=True,
        )
        # 构造含内嵌证据截图的 Word 文档
        docx_with_img = ws / '带截图证据清单.docx'
        with zipfile.ZipFile(ROOT / 'tests' / 'samples' / '民事判决书节选.docx') as zin, \
                zipfile.ZipFile(docx_with_img, 'w', zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                zout.writestr(item, zin.read(item.filename))
            zout.writestr('word/media/image1.png', png_path.read_bytes())

        # 在完全隔离第三方库 (-S -I) 下验证：扫描版 PDF + 独立图片 + Word 内嵌截图全部脱敏且统一占位符
        r = subprocess.run(
            [sys.executable, '-S', '-I', str(SCRIPTS / 'workspace.py'), 'go', '--ws', str(ws), '--root', str(d / '律师脱敏')],
            capture_output=True, text=True, encoding='utf-8',
        )
        assert r.returncode == 0, r.stdout + r.stderr
        ai = ws / '脱敏副本'
        assert not list(ai.glob('*.png')) and not list(ai.glob('*.pdf')), '原图或原扫描件不应进入脱敏副本'
        txt_files = sorted(ai.glob('*.脱敏.txt'))
        assert len(txt_files) == 3, [p.name for p in ai.iterdir()]  # 照片.脱敏.txt + 扫描件.脱敏.txt + 带截图证据清单.附图.脱敏.txt
        combined = ''.join(p.read_text(encoding='utf-8') for p in txt_files)
        must_hide = ['欧阳明月', '140105198604452281', '13912345678', '晋阳示例建材有限公司',
                     '韩立新', '苏晓禾', '91140105MA0L12345X', '6222 0205 1234 5678 901']
        leaks = [s for s in must_hide if s in combined or s in r.stdout]
        assert not leaks, '扫描件识别后仍有敏感信息残留：%s\n%s' % (leaks, combined)
        # Word 内嵌图片本身必须已被替换成 1x1 空白图
        with zipfile.ZipFile(ai / '带截图证据清单.脱敏.docx') as zred:
            assert len(zred.read('word/media/image1.png')) < 200, 'Word 内嵌原图未被清空'
        assert '【人名1】' in combined and '【信用代码1】' in combined and '【证件号码1】' in combined


if __name__ == '__main__':
    main()
