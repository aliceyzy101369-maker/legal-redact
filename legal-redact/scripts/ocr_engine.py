# -*- coding: utf-8 -*-
"""本机离线文字识别引擎（扫描版 PDF、图片证据、Word 内嵌截图）。

全程在本机离线运行，没有任何联网或上传代码：
1. 若本机 Python 已安装 rapidocr_onnxruntime，优先调用 RapidOCR 离线识别；
2. 苹果电脑（macOS）直接调用系统内置的 Vision 视觉框架与 PDFKit 页面渲染（零额外安装）；
3. Windows 10/11 电脑直接调用系统内置的 Windows.Media.Ocr 与 Windows.Data.Pdf（零额外安装）。
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.heic', '.bmp', '.tif', '.tiff', '.webp'}

# 国标 GB 32100-2015 规定统一社会信用代码不含 I、O、Z、S、V；扫描识别常把 0/1/2/5 误读为这些字母
_CREDIT_FIX = str.maketrans({'O': '0', 'o': '0', 'I': '1', 'Z': '2', 'z': '2', 'S': '5', 's': '5'})
_ID_BODY_FIX = str.maketrans({'O': '0', 'o': '0', 'I': '1', 'l': '1'})
_ID_TAIL_FIX = str.maketrans({'O': '0', 'o': '0', 'I': '1', 'l': '1', 'x': 'X'})
_FULLWIDTH_ASCII = str.maketrans(
    '０１２３４５６７８９ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ',
    '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz',
)

_RAPID_CHECKED = False
_RAPID_ENGINE = None


def tidy_ocr_text(text):
    """修复扫描识别常见的全半角混用与号码易混字符（如信用代码里的 0→O、身份证里的 1→I）。"""
    if not text:
        return ''
    t = text.translate(_FULLWIDTH_ASCII)
    # 金额千分位常被识别成中文逗号（如 386，500元 -> 386,500元）
    t = re.sub(r'(?<=\d)，(?=\d{3}(?!\d))', ',', t)
    # 修复带前缀的 18 位统一社会信用代码
    t = re.sub(
        r'(统一社会信用代码|信用代码)([:：\s]*)([0-9A-Za-z]{18})(?![0-9A-Za-z])',
        lambda m: m.group(1) + m.group(2) + m.group(3).upper().translate(_CREDIT_FIX),
        t,
    )
    # 修复独立出现的 18 位统一社会信用代码（含字母且符合登记管理部门编码开头）
    t = re.sub(
        r'(?<![0-9A-Za-z])([159Y][1239][0-9OIZSoizs]{6}[0-9A-Za-z]{10})(?![0-9A-Za-z])',
        lambda m: m.group(1).upper().translate(_CREDIT_FIX) if re.search(r'[A-Za-z]', m.group(1)) else m.group(1),
        t,
    )
    # 修复带前缀的 18 位公民身份号码
    t = re.sub(
        r'(公民身份号码|身份证号码|身份证号|证件号码)([:：\s]*)([1-9][0-9OoIl]{16})([0-9XxOoIl])(?![0-9A-Za-z])',
        lambda m: m.group(1) + m.group(2) + m.group(3).translate(_ID_BODY_FIX) + m.group(4).translate(_ID_TAIL_FIX),
        t,
    )
    return t


def _get_rapid_engine():
    global _RAPID_CHECKED, _RAPID_ENGINE
    if _RAPID_CHECKED:
        return _RAPID_ENGINE
    _RAPID_CHECKED = True
    try:
        from rapidocr_onnxruntime import RapidOCR  # type: ignore
        _RAPID_ENGINE = RapidOCR()
    except Exception:
        _RAPID_ENGINE = None
    return _RAPID_ENGINE


def _rapid_lines_from_result(res):
    if not res:
        return ''
    items = []
    for row in res:
        if not row or len(row) < 2:
            continue
        box, txt = row[0], str(row[1]).strip()
        if not txt:
            continue
        try:
            ys = [pt[1] for pt in box]
            xs = [pt[0] for pt in box]
            top, bottom, left = min(ys), max(ys), min(xs)
            h = max(1.0, bottom - top)
            items.append((top, left, h, txt))
        except Exception:
            items.append((0.0, 0.0, 10.0, txt))
    if not items:
        return ''
    items.sort(key=lambda it: it[0])
    lines, cur_y, cur_h, cur = [], None, 0.0, []
    for top, left, h, txt in items:
        if cur_y is None or abs(top - cur_y) <= min(cur_h, h) * 0.55:
            cur.append((left, txt))
            cur_y = top if cur_y is None else (cur_y + top) / 2.0
            cur_h = max(cur_h, h)
        else:
            cur.sort(key=lambda x: x[0])
            lines.append(' '.join(t for _, t in cur))
            cur = [(left, txt)]
            cur_y, cur_h = top, h
    if cur:
        cur.sort(key=lambda x: x[0])
        lines.append(' '.join(t for _, t in cur))
    return '\n'.join(lines)


# -------------------- macOS 原生 Vision + PDFKit 离线引擎 --------------------
_MAC_JXA_SCRIPT = r'''
ObjC.import("Foundation");
ObjC.import("AppKit");
ObjC.import("Vision");
ObjC.import("PDFKit");

function recognizeCGImage(cgImage) {
    if (!cgImage) return "";
    var req = $.VNRecognizeTextRequest.alloc.init;
    req.recognitionLevel = $.VNRequestTextRecognitionLevelAccurate;
    req.usesLanguageCorrection = true;
    req.recognitionLanguages = ObjC.wrap(["zh-Hans", "zh-Hant", "en-US"]);
    var handler = $.VNImageRequestHandler.alloc.initWithCGImageOptions(cgImage, $.NSDictionary.dictionary);
    var err = Ref();
    var ok = handler.performRequestsError(ObjC.wrap([req]), err);
    if (!ok) return "";
    var results = req.results;
    var count = results.count;
    var items = [];
    for (var i = 0; i < count; i++) {
        var obs = results.objectAtIndex(i);
        var cand = obs.topCandidates(1);
        if (cand.count > 0) {
            var txt = ObjC.unwrap(cand.objectAtIndex(0).string);
            var box = obs.boundingBox;
            items.push({text: txt, x: box.origin.x, y: box.origin.y, h: box.size.height});
        }
    }
    items.sort(function(a, b) {
        var thresh = Math.min(a.h, b.h) * 0.5;
        if (Math.abs(a.y - b.y) > thresh) return b.y - a.y;
        return a.x - b.x;
    });
    var lines = [], curY = null, curH = 0, curLine = [];
    for (var j = 0; j < items.length; j++) {
        var it = items[j];
        if (curY === null || Math.abs(it.y - curY) <= Math.min(curH, it.h) * 0.5) {
            curLine.push(it.text);
            curY = curY === null ? it.y : (curY + it.y) / 2;
            curH = curH === 0 ? it.h : Math.max(curH, it.h);
        } else {
            lines.push(curLine.join(" "));
            curLine = [it.text];
            curY = it.y;
            curH = it.h;
        }
    }
    if (curLine.length > 0) lines.push(curLine.join(" "));
    return lines.join("\n");
}

function run(argv) {
    var reqPath = argv[0];
    var outPath = argv[1];
    var raw = $.NSString.stringWithContentsOfFileEncodingError($(reqPath), $.NSUTF8StringEncoding, null);
    var task = JSON.parse(ObjC.unwrap(raw));
    var resp = {ok: true};
    if (task.mode === "pdf") {
        var url = $.NSURL.fileURLWithPath($(task.path));
        var doc = $.PDFDocument.alloc.initWithURL(url);
        if (!doc || doc.isNil()) {
            resp = {ok: false, error: "无法打开这份 PDF 文件"};
        } else {
            var pages = {};
            var total = doc.pageCount;
            for (var i = 0; i < task.pages.length; i++) {
                var pi = task.pages[i];
                if (pi < 0 || pi >= total) continue;
                var page = doc.pageAtIndex(pi);
                if (!page || page.isNil()) continue;
                var bounds = page.boundsForBox($.kPDFDisplayBoxMediaBox);
                var w = Math.max(200, Math.round(bounds.size.width * 2.5));
                var h = Math.max(200, Math.round(bounds.size.height * 2.5));
                var img = page.thumbnailOfSizeForBox($.NSMakeSize(w, h), $.kPDFDisplayBoxMediaBox);
                if (!img || img.isNil()) { pages[String(pi)] = ""; continue; }
                var cg = img.CGImageForProposedRectContextHints(null, $.NSGraphicsContext.currentContext, $.NSDictionary.dictionary);
                pages[String(pi)] = recognizeCGImage(cg);
            }
            resp.pages = pages;
        }
    } else if (task.mode === "images") {
        var texts = {};
        for (var k = 0; k < task.paths.length; k++) {
            var p = task.paths[k];
            var u = $.NSURL.fileURLWithPath($(p));
            var nsImg = $.NSImage.alloc.initWithContentsOfURL(u);
            if (!nsImg || nsImg.isNil()) {
                texts[p] = null;
                continue;
            }
            var cgImg = nsImg.CGImageForProposedRectContextHints(null, $.NSGraphicsContext.currentContext, $.NSDictionary.dictionary);
            texts[p] = cgImg ? recognizeCGImage(cgImg) : null;
        }
        resp.texts = texts;
    }
    var jsonOut = $(JSON.stringify(resp));
    jsonOut.writeToFileAtomicallyEncodingError($(outPath), true, $.NSUTF8StringEncoding, null);
    return "ok";
}
'''

# -------------------- Windows 10/11 原生 WinRT 离线引擎 --------------------
_WIN_PS_SCRIPT = r'''
param([string]$ReqPath, [string]$OutPath)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapPixelFormat, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Storage.FileAccessMode, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
$null = [Windows.Data.Pdf.PdfDocument, Windows.Data.Pdf, ContentType = WindowsRuntime]
$null = [Windows.Data.Pdf.PdfPageRenderOptions, Windows.Data.Pdf, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await($WinRtTask, $ResultType) {
    $netTask = $asTaskGeneric.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}

$asTaskAction = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction'
})[0]

function AwaitAction($WinRtAction) {
    $netTask = $asTaskAction.Invoke($null, @($WinRtAction))
    $netTask.Wait(-1) | Out-Null
}

$engine = $null
foreach ($tag in @("zh-Hans-CN", "zh-CN", "zh-Hans")) {
    try {
        $lang = New-Object Windows.Globalization.Language($tag)
        if ([Windows.Media.Ocr.OcrEngine]::IsLanguageSupported($lang)) {
            $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
            if ($null -ne $engine) { break }
        }
    } catch {}
}
if ($null -eq $engine) {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
}
if ($null -eq $engine) {
    $errResp = @{ ok = $false; error = "Windows 未安装简体中文离线文字识别语言包" } | ConvertTo-Json -Compress
    [System.IO.File]::WriteAllText($OutPath, $errResp, [System.Text.UTF8Encoding]::new($false))
    exit 0
}

function RecognizeStream($stream) {
    $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bmp = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    if ($bmp.BitmapPixelFormat -ne [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8) {
        $bmp = [Windows.Graphics.Imaging.SoftwareBitmap]::Convert($bmp, [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8)
    }
    $res = Await ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
    $lines = @()
    foreach ($line in $res.Lines) {
        $lines += ($line.Text -replace '\s+', '')
    }
    return ($lines -join "`n")
}

$raw = [System.IO.File]::ReadAllText($ReqPath, [System.Text.UTF8Encoding]::new($false))
$task = $raw | ConvertFrom-Json
$resp = @{ ok = $true }

if ($task.mode -eq "pdf") {
    $sf = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($task.path)) ([Windows.Storage.StorageFile])
    $pdf = Await ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($sf)) ([Windows.Data.Pdf.PdfDocument])
    $pages = @{}
    foreach ($pi in $task.pages) {
        $idx = [uint32]$pi
        if ($idx -ge $pdf.PageCount) { continue }
        $page = $pdf.GetPage($idx)
        $stream = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
        $opts = New-Object Windows.Data.Pdf.PdfPageRenderOptions
        $opts.DestinationWidth = [uint32][Math]::Max(400, [Math]::Round($page.Size.Width * 2.5))
        AwaitAction ($page.RenderToStreamAsync($stream, $opts))
        $stream.Seek(0)
        $pages[[string]$pi] = RecognizeStream $stream
        $stream.Dispose()
        $page.Dispose()
    }
    $resp.pages = $pages
} elseif ($task.mode -eq "images") {
    $texts = @{}
    foreach ($p in $task.paths) {
        try {
            $sf = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($p)) ([Windows.Storage.StorageFile])
            $stream = Await ($sf.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
            $texts[$p] = RecognizeStream $stream
            $stream.Dispose()
        } catch {
            $texts[$p] = $null
        }
    }
    $resp.texts = $texts
}

$jsonOut = $resp | ConvertTo-Json -Depth 5 -Compress
[System.IO.File]::WriteAllText($OutPath, $jsonOut, [System.Text.UTF8Encoding]::new($false))
'''


def _run_mac_vision(payload):
    osascript = '/usr/bin/osascript'
    if not os.path.exists(osascript):
        return None, '未找到 macOS 系统脚本组件'
    with tempfile.TemporaryDirectory() as d:
        dp = Path(d)
        script_f = dp / 'ocr.js'
        req_f = dp / 'req.json'
        out_f = dp / 'out.json'
        script_f.write_text(_MAC_JXA_SCRIPT, encoding='utf-8')
        req_f.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
        r = subprocess.run(
            [osascript, '-l', 'JavaScript', str(script_f), str(req_f), str(out_f)],
            capture_output=True, text=True, encoding='utf-8', timeout=300,
        )
        if r.returncode != 0 or not out_f.exists():
            return None, '系统文字识别调用失败'
        data = json.loads(out_f.read_text(encoding='utf-8'))
        if not data.get('ok'):
            return None, data.get('error') or '系统文字识别未成功'
        return data, None


def _run_win_ocr(payload):
    with tempfile.TemporaryDirectory() as d:
        dp = Path(d)
        script_f = dp / 'ocr.ps1'
        req_f = dp / 'req.json'
        out_f = dp / 'out.json'
        script_f.write_text(_WIN_PS_SCRIPT, encoding='utf-8-sig')
        req_f.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
        r = subprocess.run(
            ['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
             '-File', str(script_f), str(req_f), str(out_f)],
            capture_output=True, text=True, encoding='utf-8', errors='ignore', timeout=300,
        )
        if r.returncode != 0 or not out_f.exists():
            return None, 'Windows 系统文字识别调用失败'
        data = json.loads(out_f.read_text(encoding='utf-8'))
        if not data.get('ok'):
            return None, data.get('error') or 'Windows 文字识别未成功'
        return data, None


def ocr_images_batch(paths):
    """批量离线识别多张图片。返回 ({路径字符串: 清洗后文本或None}, 错误说明或None)。"""
    str_paths = [str(Path(p).resolve()) for p in paths]
    if not str_paths:
        return {}, None

    # 1. 若本机装有 RapidOCR（.heic 除外，OpenCV 默认不解码 heic），优先调用
    engine = _get_rapid_engine()
    if engine is not None and not any(p.lower().endswith('.heic') for p in str_paths):
        out = {}
        for p in str_paths:
            try:
                res, _ = engine(Path(p).read_bytes())
                out[p] = tidy_ocr_text(_rapid_lines_from_result(res))
            except Exception:
                out[p] = None
        return out, None

    # 2. 调用操作系统自带离线文字识别
    payload = {'mode': 'images', 'paths': str_paths}
    if sys.platform == 'darwin':
        data, err = _run_mac_vision(payload)
    elif sys.platform == 'win32':
        data, err = _run_win_ocr(payload)
    else:
        data, err = None, '当前系统无内置离线识别组件，可运行 pip install rapidocr_onnxruntime pypdfium2 开启扫描识别'

    if err or not data:
        return {}, err or '本机离线文字识别不可用'
    raw_texts = data.get('texts') or {}
    return {p: (tidy_ocr_text(raw_texts[p]) if raw_texts.get(p) is not None else None) for p in str_paths}, None


def ocr_image_file(path):
    """离线识别单张图片文件。返回 (文本, 错误说明或None)。"""
    p = str(Path(path).resolve())
    res, err = ocr_images_batch([p])
    if err:
        return None, err
    txt = res.get(p)
    if txt is None:
        return None, '这张图片无法打开或格式损坏'
    if not re.sub(r'\s', '', txt):
        return None, '这张图片里没有识别出文字'
    return txt, None


def ocr_pdf_pages(pdf_path, page_indices):
    """批量离线识别 PDF 中指定的扫描页面（从 0 开始编号）。返回 ({页码int: 文本}, 错误说明或None)。"""
    indices = sorted({int(i) for i in page_indices if int(i) >= 0})
    if not indices:
        return {}, None
    resolved = str(Path(pdf_path).resolve())

    # 1. 若本机同时装了 RapidOCR 与 pypdfium2，优先用 RapidOCR
    engine = _get_rapid_engine()
    if engine is not None:
        try:
            import io
            import pypdfium2 as pdfium  # type: ignore
            doc = pdfium.PdfDocument(resolved)
            out = {}
            for pi in indices:
                if 0 <= pi < len(doc):
                    bmp = doc[pi].render(scale=2.5)
                    pil_img = bmp.to_pil()
                    buf = io.BytesIO()
                    pil_img.save(buf, format='PNG')
                    res, _ = engine(buf.getvalue())
                    out[pi] = tidy_ocr_text(_rapid_lines_from_result(res))
            doc.close()
            return out, None
        except Exception:
            pass

    # 2. 调用操作系统自带 PDF 渲染 + 离线文字识别（零额外组件）
    payload = {'mode': 'pdf', 'path': resolved, 'pages': indices}
    if sys.platform == 'darwin':
        data, err = _run_mac_vision(payload)
    elif sys.platform == 'win32':
        data, err = _run_win_ocr(payload)
    else:
        data, err = None, '这份 PDF 含扫描页，当前系统可运行 pip install rapidocr_onnxruntime pypdfium2 开启离线识别'

    if err or not data:
        return {}, err or '扫描版 PDF 离线识别失败'
    raw_pages = data.get('pages') or {}
    return {pi: tidy_ocr_text(raw_pages.get(str(pi), '')) for pi in indices}, None
