# -*- coding: utf-8 -*-
"""打包发布文件（开发用）。用法：python3 tools/build_dist.py
生成 dist/ 下三个包：
  legal-redact-v<版本>.zip           上传 WorkBuddy 的技能包（技能文件夹在压缩包内）
  legal-redact-v<版本>-根目录版.zip   同上，SKILL.md 在压缩包最外层
  律师脱敏工具-v<版本>.zip           不用 WorkBuddy 的读者直接下载，解压即用
  legal-redact-GitHub仓库-v<版本>.zip 仓库全部内容
"""
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / 'legal-redact'
sys.path.insert(0, str(SKILL / 'scripts'))
import redact_core as rc  # noqa: E402

V = rc.VERSION
DIST = ROOT / 'dist'


def add(z, path, arc):
    info = zipfile.ZipInfo(arc, date_time=(2026, 11, 25, 16, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    mode = 0o755 if path.suffix in ('.command', '.py') else 0o644
    info.external_attr = (0o100000 | mode) << 16
    info.flag_bits |= 0x800  # 文件名按 UTF-8 存储
    z.writestr(info, path.read_bytes())


def add_dir(z, arc):
    info = zipfile.ZipInfo(arc.rstrip('/') + '/', date_time=(2026, 11, 25, 16, 0, 0))
    info.external_attr = (0o40000 | 0o755) << 16 | 0x10
    info.flag_bits |= 0x800
    z.writestr(info, b'')


def clean():
    for p in ROOT.rglob('__pycache__'):
        shutil.rmtree(p)


def main():
    for t in (SKILL / 'scripts' / 'selftest.py', ROOT / 'tests' / 'test_redact.py'):
        subprocess.run([sys.executable, str(t)], check=True)
    clean()
    shutil.copy2(ROOT / 'LICENSE', SKILL / 'LICENSE')
    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir()
    files = sorted(p for p in SKILL.rglob('*') if p.is_file())

    with zipfile.ZipFile(DIST / ('legal-redact-v%s.zip' % V), 'w') as z:
        for p in files:
            add(z, p, 'legal-redact/' + p.relative_to(SKILL).as_posix())
    with zipfile.ZipFile(DIST / ('legal-redact-v%s-根目录版.zip' % V), 'w') as z:
        for p in files:
            add(z, p, p.relative_to(SKILL).as_posix())

    with tempfile.TemporaryDirectory() as d:
        stage = Path(d) / '律师脱敏'
        subprocess.run([sys.executable, str(SKILL / 'scripts' / 'workspace.py'), 'init', '--root', str(stage)],
                       check=True, capture_output=True)
        clean()
        with zipfile.ZipFile(DIST / ('律师脱敏工具-v%s.zip' % V), 'w') as z:
            for p in sorted(stage.rglob('*')):
                arc = '律师脱敏/' + p.relative_to(stage).as_posix()
                if p.is_dir():
                    add_dir(z, arc)
                elif '__pycache__' not in p.parts:
                    add(z, p, arc)

    with zipfile.ZipFile(DIST / ('legal-redact-GitHub仓库-v%s.zip' % V), 'w') as z:
        for p in sorted(ROOT.rglob('*')):
            rel = p.relative_to(ROOT)
            if p.is_file() and rel.parts[0] != 'dist' and '__pycache__' not in rel.parts:
                add(z, p, 'legal-redact-repo/' + rel.as_posix())

    for f in sorted(DIST.iterdir()):
        with zipfile.ZipFile(f) as z:
            print('%s：%d 项，%.0f KB' % (f.name, len(z.namelist()), f.stat().st_size / 1024))


if __name__ == '__main__':
    main()
