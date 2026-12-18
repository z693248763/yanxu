"""Isolated, owner-scoped paper digests. No whole-paper RAG or cloud calls here.

The caller supplies an explicitly authorised summarizer(text, skill) -> dict.
Importing this module does not create a database, load keys, or modify old RAG.
"""
from __future__ import annotations

import hashlib
import html.parser
from token_meter import LimitError
import io
import json
import math
import os
import re
import sqlite3
import subprocess
import tempfile
import threading
import time
import uuid
import zipfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / '.local' / 'papers.sqlite3'
FILES = ROOT / '.local' / 'papers'
SKILL = ROOT / 'skills' / 'paper-digest' / 'SKILL.md'
MODEL = ROOT / '.models' / 'multilingual-e5-small'
MAX_FILE_BYTES = 30 * 1024 * 1024
MAX_ZIP_BYTES = 100 * 1024 * 1024
MAX_ZIP_MEMBERS = 2500
MAX_XML_BYTES = 12 * 1024 * 1024
MAX_PAGES = 160
MAX_TEXT_CHARS = 80000
MAX_IMAGE_PIXELS = 20_000_000
MAX_OCR_PAGES = 40
OCR_TOTAL_SECONDS = 120
OCR_PAGE_SECONDS = 25
RETENTION_SECONDS = 30 * 86400
PENDING_SECONDS = 86400
TZ = timezone(timedelta(hours=8))
LOCK = threading.RLock()
ENCODER_LOCK = threading.RLock()
_ENCODER = None


class PaperError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(f'{code}: {message}')


def _clock():
    return time.time()


def _iso(value):
    return datetime.fromtimestamp(value, TZ).isoformat() if value is not None else None


def _scope(owner, project_id=''):
    if not isinstance(owner, str) or not owner.strip() or len(owner) > 200:
        raise PaperError('INVALID_OWNER', '需要已登录的用户标识')
    if not isinstance(project_id, str) or len(project_id) > 200:
        raise PaperError('INVALID_PROJECT', '项目标识不合法')
    return owner, project_id


@contextmanager
def _connect():
    DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(DB), timeout=20)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA foreign_keys=ON')
    con.execute('PRAGMA secure_delete=ON')
    con.executescript('''
        CREATE TABLE IF NOT EXISTS papers (
          id TEXT PRIMARY KEY, owner TEXT NOT NULL, project_id TEXT NOT NULL,
          filename TEXT NOT NULL, sha256 TEXT NOT NULL, bytes INTEGER NOT NULL,
          uploaded_at REAL NOT NULL, purge_after REAL NOT NULL,
          first_success_at REAL, expires_at REAL, status TEXT NOT NULL,
          summary TEXT, parse_info TEXT, error TEXT, vector_status TEXT,
          UNIQUE(owner, project_id, sha256)
        );
        CREATE INDEX IF NOT EXISTS paper_scope ON papers(owner, project_id, uploaded_at);
        CREATE TABLE IF NOT EXISTS digest_chunks (
          id TEXT PRIMARY KEY, paper_id TEXT NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
          field TEXT NOT NULL, text TEXT NOT NULL, sources TEXT NOT NULL,
          vector BLOB, revision TEXT
        );
        CREATE INDEX IF NOT EXISTS digest_paper ON digest_chunks(paper_id);
    ''')
    try:
        with con:
            yield con
    finally:
        con.close()


def _active(row, now=None):
    return (row['expires_at'] or row['purge_after']) > (_clock() if now is None else now)


def _record(con, owner, paper_id, project_id=None):
    _scope(owner, '' if project_id is None else project_id)
    if not isinstance(paper_id, str) or not re.fullmatch(r'[a-f0-9]{32}', paper_id):
        raise PaperError('PAPER_NOT_FOUND', '论文不存在或无权访问')
    row = con.execute('SELECT * FROM papers WHERE id=? AND owner=?', (paper_id, owner)).fetchone()
    if row is None or (project_id is not None and row['project_id'] != project_id):
        raise PaperError('PAPER_NOT_FOUND', '论文不存在或无权访问')
    if not _active(row):
        raise PaperError('PAPER_EXPIRED', '保留期已到，原件与摘要已禁止访问，等待清理')
    return row


def _public(row):
    result = {k: row[k] for k in ('id', 'project_id', 'filename', 'sha256', 'bytes', 'status', 'vector_status')}
    result.update({k: _iso(row[k]) for k in ('uploaded_at', 'first_success_at', 'expires_at')})
    result['purge_after'] = _iso(row['expires_at'] or row['purge_after'])
    for field in ('summary', 'parse_info', 'error'):
        result[field] = json.loads(row[field]) if row[field] else None
    result['reading_status'] = 'uploaded_not_confirmed_read'
    result['summary_review_status'] = 'model_generated_unverified' if result['summary'] else None
    return result


def _path(paper_id, filename):
    # Never derive filesystem paths from a client-supplied filename.
    if not re.fullmatch(r'[a-f0-9]{32}', paper_id):
        raise PaperError('INVALID_PATH', '非法论文路径')
    return FILES / (paper_id + Path(filename).suffix.lower())


SUPPORTED = {'.pdf', '.docx', '.pptx', '.txt', '.md', '.html', '.htm', '.png', '.jpg', '.jpeg', '.tif', '.tiff'}


def upload(owner, filename, data, project_id=''):
    _scope(owner, project_id)
    if not isinstance(filename, str) or not filename.strip() or len(filename) > 180 or re.search(r'[/\\:\x00-\x1f]', filename):
        raise PaperError('INVALID_FILENAME', '仅接受文件名，不接受路径或URL')
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED:
        raise PaperError('UNSUPPORTED_FORMAT', '支持PDF、DOCX、PPTX、TXT/MD、HTML；图片需OCR')
    if not isinstance(data, bytes) or not data or len(data) > MAX_FILE_BYTES:
        raise PaperError('FILE_SIZE_LIMIT', '文件为空或超过30MB限制')
    # Validate containers before persisting. No macros, external objects or zip bombs.
    if ext in ('.docx', '.pptx'):
        _safe_zip(data, ext)
    if ext == '.pdf':
        _pdf_check(data)
    checksum = hashlib.sha256(data).hexdigest()
    with LOCK, _connect() as con:
        existing = con.execute('SELECT * FROM papers WHERE owner=? AND project_id=? AND sha256=?', (owner, project_id, checksum)).fetchone()
        if existing:
            if not _active(existing):
                raise PaperError('PAPER_EXPIRED', '相同原件已到期，须等待清理后重新上传')
            return _public(existing)
        paper_id = uuid.uuid4().hex
        FILES.mkdir(parents=True, exist_ok=True)
        path = _path(paper_id, filename)
        path.write_bytes(data)
        try:
            now = _clock()
            con.execute('''INSERT INTO papers
              (id,owner,project_id,filename,sha256,bytes,uploaded_at,purge_after,status)
              VALUES (?,?,?,?,?,?,?,?,?)''',
              (paper_id, owner, project_id, filename, checksum, len(data), now, now + PENDING_SECONDS, 'uploaded'))
        except Exception:
            path.unlink(missing_ok=True)
            raise
        return _public(_record(con, owner, paper_id))


def get_paper(owner, paper_id, project_id=None):
    with _connect() as con:
        return _public(_record(con, owner, paper_id, project_id))


def get_file(owner, paper_id, project_id=None):
    with _connect() as con:
        row = _record(con, owner, paper_id, project_id)
        path = _path(row['id'], row['filename'])
        if not path.is_file():
            raise PaperError('PAPER_FILE_MISSING', '论文原件不可用')
        return path, row['filename']


def list_papers(owner, week_start='', project_id=''):
    _scope(owner, project_id)
    start = end = None
    if week_start:
        try:
            start_dt = datetime.strptime(week_start, '%Y-%m-%d').replace(tzinfo=TZ)
        except (ValueError, TypeError):
            raise PaperError('INVALID_WEEK', '自然周日期须为YYYY-MM-DD') from None
        if start_dt.weekday() != 0:
            raise PaperError('INVALID_WEEK', '请选择自然周周一')
        start, end = start_dt.timestamp(), (start_dt + timedelta(days=7)).timestamp()
    with _connect() as con:
        rows = con.execute('SELECT * FROM papers WHERE owner=? AND project_id=? ORDER BY uploaded_at DESC', (owner, project_id))
        now = _clock()
        return [_public(row) for row in rows if _active(row, now) and (start is None or start <= row['uploaded_at'] < end)]


def _safe_xml(data):
    if len(data) > MAX_XML_BYTES:
        raise PaperError('XML_LIMIT', 'Office文档单个XML成员过大，请分拆')
    if re.search(br'<!\s*(?:DOCTYPE|ENTITY)', data, re.I):
        raise PaperError('UNSAFE_XML', '不接受包含DTD或实体定义的文档')
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        raise PaperError('INVALID_DOCUMENT', 'XML文档损坏') from None


def _safe_zip(data, ext):
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = z.infolist()
        if len(infos) > MAX_ZIP_MEMBERS or sum(i.file_size for i in infos) > MAX_ZIP_BYTES:
            raise PaperError('ZIP_LIMIT', '文档解压规模超过安全限制')
        seen = set()
        for item in infos:
            name = item.filename
            if item.flag_bits & 1 or name in seen or '\\' in name or name.startswith('/') or '..' in name.split('/') or ':' in name:
                raise PaperError('UNSAFE_PACKAGE', '文档含加密、重复或不安全路径成员')
            seen.add(name)
            if item.file_size > 1024 * 1024 and item.file_size > max(1, item.compress_size) * 300:
                raise PaperError('ZIP_LIMIT', '文档压缩比超过安全限制')
            if re.search(r'vbaProject|activeX/|embeddings/|customUI/', name, re.I):
                raise PaperError('ACTIVE_CONTENT', '不接受宏、ActiveX或嵌入对象')
            if name.lower().endswith(('.xml', '.rels')):
                root = _safe_xml(z.read(item))
                for element in root.iter():
                    local = element.tag.rsplit('}', 1)[-1]
                    if local in ('altChunk', 'object', 'oleObj'):
                        raise PaperError('ACTIVE_CONTENT', '不接受动态或嵌入内容')
                    if local == 'Relationship' and element.get('TargetMode', '').lower() == 'external':
                        if not element.get('Type', '').endswith('/hyperlink'):
                            raise PaperError('EXTERNAL_CONTENT', '不接受外部模板或外链对象')
        required = 'word/document.xml' if ext == '.docx' else 'ppt/presentation.xml'
        if '[Content_Types].xml' not in seen or required not in seen:
            raise PaperError('INVALID_DOCUMENT', '不是有效的Office开放XML文档')
        return z
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError):
        raise PaperError('INVALID_DOCUMENT', '文档压缩包无效或已加密') from None


def _pdf_check(data):
    try:
        import fitz
        with fitz.open(stream=data, filetype='pdf') as doc:
            if doc.needs_pass:
                raise PaperError('ENCRYPTED_PDF', '不接受加密PDF，请上传解密原件')
            if len(doc) > MAX_PAGES:
                raise PaperError('PAGE_LIMIT', f'PDF超过{MAX_PAGES}页，请分拆')
            if doc.embfile_count():
                raise PaperError('ACTIVE_CONTENT', '不接受带嵌入附件的PDF')
            if doc.xref_length() > 100000:
                raise PaperError('PDF_OBJECT_LIMIT', 'PDF对象数量超过安全预算')
            for xref in range(1, doc.xref_length()):
                obj = doc.xref_object(xref)
                if re.search(r'/(?:JS|JavaScript|Launch|RichMedia|SubmitForm|ImportData|XFA)\b', obj):
                    raise PaperError('ACTIVE_CONTENT', '不接受包含脚本、启动动作或动态表单的PDF')
    except PaperError:
        raise
    except ImportError:
        raise PaperError('PARSER_UNAVAILABLE', '本地PDF解析器不可用') from None
    except Exception:
        raise PaperError('INVALID_DOCUMENT', 'PDF损坏或无法识别') from None


class _HTMLText(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'noscript', 'svg', 'iframe', 'object'):
            self.skip += 1
        elif tag in ('p', 'br', 'div', 'li', 'h1', 'h2', 'h3', 'tr') and not self.skip:
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'noscript', 'svg', 'iframe', 'object') and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def _plain_text(data):
    for encoding in ('utf-8-sig', 'utf-16', 'gb18030'):
        try:
            text = data.decode(encoding)
            if '\x00' not in text:
                return text
        except UnicodeError:
            continue
    raise PaperError('TEXT_ENCODING', '无法可靠识别文本编码')


def _normal(text):
    return re.sub(r'[^\S\n]+', ' ', text).strip()


def _pdf_blocks(page):
    blocks = [b for b in page.get_text('blocks', sort=True) if len(b) >= 7 and b[6] == 0 and b[4].strip()]
    width = page.rect.width
    left = [b for b in blocks if b[2] < width * .57 and b[0] < width * .4]
    right = [b for b in blocks if b[0] > width * .43]
    if len(left) >= 3 and len(right) >= 3:
        ordered, remaining = [], left + right
        for wide in sorted([b for b in blocks if b not in remaining], key=lambda b: b[1]):
            above = [b for b in remaining if b[1] < wide[1]]
            ordered.extend(sorted(above, key=lambda b: (b[0] > width * .43, b[1])))
            remaining = [b for b in remaining if b not in above]
            ordered.append(wide)
        ordered.extend(sorted(remaining, key=lambda b: (b[0] > width * .43, b[1])))
        return ordered
    return blocks


def _ocr_image(png_data, deadline):
    """Hidden, process-local Windows OCR. No installation, network or policy edits."""
    powershell = Path(os.environ.get('SystemRoot', 'C:/Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    helper = ROOT / 'scripts' / 'paper_windows_ocr.ps1'
    if os.name != 'nt' or not powershell.is_file() or not helper.is_file():
        raise PaperError('OCR_UNAVAILABLE', '本机未配置可用的本地OCR，不能完整识别扫描内容')
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise PaperError('OCR_TIMEOUT', '本地OCR总时间预算耗尽；没有调用模型或生成部分摘要')
    with tempfile.TemporaryDirectory(prefix='paper-ocr-') as directory:
        path = Path(directory) / 'page.png'
        path.write_bytes(png_data)
        command = [str(powershell), '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'RemoteSigned',
                   '-File', str(helper), '-ImagePath', str(path)]
        try:
            result = subprocess.run(command, capture_output=True, timeout=min(OCR_PAGE_SECONDS, remaining),
                                    creationflags=subprocess.CREATE_NO_WINDOW)
        except subprocess.TimeoutExpired:
            raise PaperError('OCR_TIMEOUT', '本地OCR超时；没有生成部分摘要') from None
        except OSError:
            raise PaperError('OCR_UNAVAILABLE', '本地OCR无法启动；未生成摘要') from None
        if result.returncode:
            raise PaperError('OCR_UNAVAILABLE', '本地OCR引擎、语言包或脚本执行环境不可用；未生成摘要')
        try:
            value = json.loads(result.stdout.decode('utf-8-sig').strip())
            text = _normal(value['text'])
            # WinRT inserts spaces between Chinese glyphs; join only CJK glyphs,
            # never guess corrections to numbers, Latin abbreviations or formulas.
            text = re.sub(r'(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])', '', text)
            text = re.sub(r'\s+([，。；：！？、）])', r'\1', text)
        except (UnicodeError, ValueError, TypeError, KeyError):
            raise PaperError('OCR_FAILED', '本地OCR未返回可靠结果') from None
    compact = re.sub(r'\s+', '', text)
    readable = re.sub(r'[^A-Za-z0-9\u3400-\u9fff]', '', compact)
    if len(compact) < 25 or len(readable) / max(1, len(compact)) < .65 or len(set(readable.lower())) < 6:
        raise PaperError('OCR_LOW_QUALITY', 'OCR文字不足或乱码比例过高，需更清晰原件；未生成部分摘要')
    if len(text) > MAX_TEXT_CHARS:
        raise PaperError('TEXT_BUDGET_EXCEEDED', 'OCR文字超过概述预算，未截断，请分拆')
    return {'text': text, 'engine': 'windows_media_ocr', 'language': str(value.get('language', 'unknown'))[:40]}


def _image_pages(data):
    try:
        from PIL import Image, ImageOps
        with Image.open(io.BytesIO(data)) as image:
            pages = getattr(image, 'n_frames', 1)
            if pages > MAX_OCR_PAGES:
                raise PaperError('OCR_PAGE_LIMIT', f'多页图片超过{MAX_OCR_PAGES}页，请分拆')
            for frame in range(pages):
                image.seek(frame)
                if image.width * image.height > MAX_IMAGE_PIXELS:
                    raise PaperError('IMAGE_PIXEL_LIMIT', '单张图片超过2000万像素，请缩小后上传')
                page = ImageOps.exif_transpose(image.copy()).convert('RGB')
                page.thumbnail((2400, 2400))
                output = io.BytesIO()
                page.save(output, format='PNG')
                yield output.getvalue()
    except PaperError:
        raise
    except ImportError:
        raise PaperError('PARSER_UNAVAILABLE', '本地图片解析器不可用') from None
    except Exception:
        raise PaperError('INVALID_IMAGE', '图片损坏、压缩异常或格式无法可靠识别') from None


def _extract(data, ext):
    units, warnings, missing = [], [], []
    info = {'format': ext.lstrip('.'), 'extraction': 'native_text', 'warnings': warnings, 'missing_locations': missing}
    ocr_pages, ocr_languages = [], set()
    deadline = time.monotonic() + OCR_TOTAL_SECONDS

    def ocr(png_data, location):
        if len(ocr_pages) >= MAX_OCR_PAGES:
            raise PaperError('OCR_PAGE_LIMIT', f'需OCR页数超过{MAX_OCR_PAGES}页；请分拆，不生成部分摘要')
        try:
            result = _ocr_image(png_data, deadline)
        except PaperError as exc:
            raise PaperError(exc.code, str(exc).split(': ', 1)[-1] + f'（位置：{location}）') from None
        ocr_pages.append(location)
        ocr_languages.add(result['language'])
        return result['text']

    if ext in ('.png', '.jpg', '.jpeg', '.tif', '.tiff'):
        for number, png_data in enumerate(_image_pages(data), 1):
            location = f'p{number}'
            units.append((location, ocr(png_data, location)))
        info['pages'] = len(units)
    elif ext == '.pdf':
        _pdf_check(data)
        import fitz
        with fitz.open(stream=data, filetype='pdf') as doc:
            info['pages'] = len(doc)
            info['blank_pages'] = []
            for number, page in enumerate(doc, 1):
                text = _normal('\n'.join(b[4] for b in _pdf_blocks(page)))
                images = bool(page.get_images())
                if len(re.sub(r'\s+', '', text)) < 25 and (images or page.get_drawings()):
                    scale = min(2.0, 2400 / max(page.rect.width, page.rect.height))
                    png_data = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False).tobytes('png')
                    text = '\n'.join(t for t in (text, ocr(png_data, f'p{number}')) if t)
                if text:
                    units.append((f'p{number}', text))
                else:
                    info['blank_pages'].append(f'p{number}')
            warnings.append('PDF图像、公式、复杂表格与双栏顺序仍需人工核验；未宣称已理解图像内容')
    elif ext in ('.docx', '.pptx'):
        with _safe_zip(data, ext) as z:
            if ext == '.docx':
                root = _safe_xml(z.read('word/document.xml'))
                paragraphs = root.findall('.//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p')
                for i, paragraph in enumerate(paragraphs, 1):
                    text = _normal(''.join(el.text or '' for el in paragraph.iter() if el.tag.endswith('}t')))
                    if text:
                        units.append((f'paragraph{i}', text))
                for name in ('word/footnotes.xml', 'word/endnotes.xml'):
                    if name in z.namelist():
                        tree = _safe_xml(z.read(name))
                        text = _normal(' '.join(el.text or '' for el in tree.iter() if el.tag.endswith('}t')))
                        if text:
                            units.append(('footnotes' if 'footnotes' in name else 'endnotes', text))
                warnings.append('DOCX位置以段落号标记；插图、公式和复杂表格需核验')
            else:
                # presentation.xml establishes display order, not the slide filenames.
                ns = {'p': 'http://schemas.openxmlformats.org/presentationml/2006/main'}
                root = _safe_xml(z.read('ppt/presentation.xml'))
                rels = _safe_xml(z.read('ppt/_rels/presentation.xml.rels'))
                targets = {r.get('Id'): r.get('Target') for r in rels if r.get('Type', '').endswith('/slide')}
                slides = root.findall('.//p:sldId', ns)
                if len(slides) > MAX_PAGES:
                    raise PaperError('PAGE_LIMIT', f'幻灯片超过{MAX_PAGES}页，请分拆')
                info['pages'] = len(slides)
                for i, slide in enumerate(slides, 1):
                    rid = slide.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
                    target = targets.get(rid, '')
                    if not re.fullmatch(r'slides/slide\d+\.xml', target):
                        raise PaperError('INVALID_DOCUMENT', '幻灯片关系损坏或路径不安全')
                    tree = _safe_xml(z.read('ppt/' + target))
                    text = _normal('\n'.join(el.text or '' for el in tree.iter() if el.tag.endswith('}t')))
                    if text:
                        units.append((f'slide{i}', text))
                    elif any(el.tag.endswith(('}pic', '}graphicFrame')) for el in tree.iter()):
                        missing.append(f'slide{i}')
                warnings.append('PPTX图片、图表和公式需人工核验；只解析可见文字')
    else:
        text = _plain_text(data)
        if ext in ('.html', '.htm'):
            parser = _HTMLText()
            parser.feed(text)
            text = ''.join(parser.parts)
        for number, line in enumerate(text.splitlines(), 1):
            text_line = _normal(line)
            if text_line:
                units.append((f'line{number}', text_line))
    if missing:
        raise PaperError('INCOMPLETE_EXTRACTION', '部分页面仅为未识别的图像/图表，不生成貌似完整的摘要：' + ','.join(missing[:20]))
    if ocr_pages:
        info['extraction'] = 'local_ocr' if len(ocr_pages) == len(units) else 'native_text_and_local_ocr'
        info['ocr_pages'] = ocr_pages
        info['ocr_engine'] = 'windows_media_ocr'
        info['ocr_languages'] = sorted(ocr_languages)
        warnings.append('本地OCR不提供可靠的逐字置信度；已覆盖所列页面，但错字、顺序、图表和公式必须人工核验')
    if not units or sum(len(text) for _, text in units) < 40:
        raise PaperError('EMPTY_EXTRACTION', '原件可提取文字不足，请提供文字版或启用OCR')
    text = '\n\n'.join(f'[{location}]\n{body}' for location, body in units)
    if len(text) > MAX_TEXT_CHARS:
        raise PaperError('TEXT_BUDGET_EXCEEDED', '全文超过本次概述预算；未截断、未调用模型，请分拆后上传')
    info['characters'] = sum(len(body) for _, body in units)
    info['locations'] = [location for location, _ in units]
    return text, info


def _validate_summary(value, locations):
    if not isinstance(value, dict):
        raise PaperError('INVALID_SUMMARY', '模型必须返回结构化JSON对象')
    title = value.get('title', '')
    if not isinstance(title, str) or not title.strip() or len(title) > 500:
        raise PaperError('INVALID_SUMMARY', '摘要标题缺失或过长')
    allowed = set(locations)
    count = 0

    def claims(items):
        nonlocal count
        if not isinstance(items, list) or len(items) > 12:
            raise PaperError('INVALID_SUMMARY', '概述字段须为不超过12条的数组')
        result = []
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get('text'), str) or not item['text'].strip() or len(item['text']) > 1500:
                raise PaperError('INVALID_SUMMARY', '摘要条目内容缺失或过长')
            sources = item.get('sources')
            if not isinstance(sources, list) or not sources or len(sources) > 10 or any(not isinstance(s, str) or s not in allowed for s in sources):
                raise PaperError('INVALID_CITATION', '每条概述必须引用原件中存在的位置标签')
            result.append({'text': item['text'].strip(), 'sources': list(dict.fromkeys(sources))})
            count += 1
        return result

    result = {'title': title.strip()}
    for name in ('objective', 'methods', 'results'):
        result[name] = claims(value.get(name))
    limitations = value.get('limitations')
    if not isinstance(limitations, dict):
        raise PaperError('INVALID_SUMMARY', '必须区分作者自述局限和模型分析')
    result['limitations'] = {name: claims(limitations.get(name)) for name in ('author_stated', 'model_inferred')}
    if not count or not any(result[name] for name in ('objective', 'methods', 'results')):
        raise PaperError('INVALID_SUMMARY', '空概述不能计为成功')
    missing = value.get('missing_fields', [])
    if not isinstance(missing, list) or any(not isinstance(s, str) or len(s) > 300 for s in missing) or len(missing) > 12:
        raise PaperError('INVALID_SUMMARY', 'missing_fields字段格式不正确')
    result['missing_fields'] = missing
    for name in ('objective', 'methods', 'results'):
        if not result[name] and name not in result['missing_fields']:
            result['missing_fields'].append(name)
    if len(json.dumps(result, ensure_ascii=False)) > 24000:
        raise PaperError('INVALID_SUMMARY', '概述超过24,000字符，不应变相保存全文')
    return result


class _LocalEncoder:
    """No shared cache: only digest vectors live in this module's SQLite DB."""
    def __init__(self):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer
        self.np = np
        self.tokenizer = Tokenizer.from_file(str(MODEL / 'tokenizer.json'))
        self.tokenizer.no_truncation()
        self.tokenizer.enable_padding(pad_id=0, pad_token='<pad>')
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.model = ort.InferenceSession(str(MODEL / 'onnx' / 'model_quantized.onnx'), sess_options=options, providers=['CPUExecutionProvider'])
        self.names = {item.name for item in self.model.get_inputs()}
        self.revision = json.loads((MODEL / 'manifest.json').read_text(encoding='utf-8'))['revision']

    def count(self, text):
        return len(self.tokenizer.encode(text).ids)

    def encode(self, texts, prefix='passage: '):
        np = self.np
        output = []
        for start in range(0, len(texts), 8):
            encoded = self.tokenizer.encode_batch([prefix + t for t in texts[start:start + 8]])
            if any(len(e.ids) > 512 for e in encoded):
                raise PaperError('EMBEDDING_LIMIT', '摘要向量输入超过512 tokens；未静默截断')
            data = {'input_ids': np.array([e.ids for e in encoded], dtype=np.int64),
                    'attention_mask': np.array([e.attention_mask for e in encoded], dtype=np.int64),
                    'token_type_ids': np.array([e.type_ids for e in encoded], dtype=np.int64)}
            hidden = self.model.run(None, {k: v for k, v in data.items() if k in self.names})[0]
            mask = data['attention_mask'][..., None]
            pooled = (hidden * mask).sum(axis=1) / mask.sum(axis=1)
            pooled /= np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-12)
            output.extend(v.astype(np.float32) for v in pooled)
        return output


def _get_encoder():
    global _ENCODER
    if _ENCODER is None:
        _ENCODER = _LocalEncoder()
    return _ENCODER


def _summary_claims(summary):
    for field in ('objective', 'methods', 'results'):
        for claim in summary[field]:
            yield field, claim
    for field in ('author_stated', 'model_inferred'):
        for claim in summary['limitations'][field]:
            yield 'limitations.' + field, claim


def _make_chunks(paper_id, summary):
    chunks = []
    encoder = None
    try:
        with ENCODER_LOCK:
            encoder = _get_encoder()
    except Exception:
        pass
    for field, claim in _summary_claims(summary):
        # Explicitly only digest claims, not source paragraphs. Split even a long claim.
        remaining = summary['title'][:150] + ' | ' + field + ' | ' + claim['text']
        while remaining:
            length = min(len(remaining), 550)
            if encoder:
                try:
                    with ENCODER_LOCK:
                        while length > 1 and encoder.count('passage: ' + remaining[:length]) > 440:
                            length //= 2
                except Exception:
                    encoder = None
            piece, remaining = remaining[:length], remaining[length:]
            chunks.append({'id': uuid.uuid4().hex, 'field': field, 'text': piece,
                           'sources': claim['sources'], 'vector': None, 'revision': None})
    status = 'lexical_degraded'
    if encoder:
        try:
            with ENCODER_LOCK:
                vectors = encoder.encode([c['text'] for c in chunks])
            if len(vectors) != len(chunks):
                raise ValueError('incomplete digest embeddings')
            for chunk, vector in zip(chunks, vectors):
                chunk.update(vector=vector.tobytes(), revision=encoder.revision)
            status = 'local_vector'
        except Exception:
            for chunk in chunks:
                chunk.update(vector=None, revision=None)
    return chunks, status


def _failure(con, owner, paper_id, code, message, incomplete=False):
    con.execute('UPDATE papers SET status=?, error=? WHERE id=? AND owner=?',
                ('incomplete' if incomplete else 'failed', json.dumps({'code': code, 'message': message}, ensure_ascii=False), paper_id, owner))
    return _public(_record(con, owner, paper_id))


def summarize(owner, paper_id, summarizer_callback, confirmed_cloud=False, project_id=None):
    if confirmed_cloud is not True:
        raise PaperError('CLOUD_CONFIRMATION_REQUIRED', '原件提取文字将发往已配置模型，须明确确认后才能概述')
    if not callable(summarizer_callback):
        raise PaperError('INVALID_SUMMARIZER', '需要概述回调函数')
    # No plaintext extraction cache is ever persisted, on success or failure.
    with LOCK, _connect() as con:
        row = _record(con, owner, paper_id, project_id)
        if row['status'] == 'processing':
            raise PaperError('PAPER_BUSY', '论文正在解析，请稍候')
        path = _path(row['id'], row['filename'])
        if not path.is_file():
            raise PaperError('PAPER_FILE_MISSING', '论文原件不可用')
        try:
            text, info = _extract(path.read_bytes(), path.suffix)
        except PaperError as exc:
            return _failure(con, owner, paper_id, exc.code, str(exc).split(': ', 1)[-1], incomplete=True)
        except Exception:
            return _failure(con, owner, paper_id, 'PARSER_FAILED', '解析失败，未调用模型；请检查文档格式', incomplete=True)
        con.execute('UPDATE papers SET status=?, error=NULL, parse_info=? WHERE id=?', ('processing', json.dumps(info, ensure_ascii=False), paper_id))
        con.commit()
    try:
        skill = SKILL.read_text(encoding='utf-8-sig')
        result = _validate_summary(summarizer_callback(text, skill), info['locations'])
        chunks, vector_status = _make_chunks(paper_id, result)
    except PaperError as exc:
        error = (exc.code, str(exc).split(': ', 1)[-1])
    except LimitError as exc:
        error = ('MODEL_LIMIT', str(exc))
    except Exception:
        error = ('MODEL_SUMMARY_FAILED', '模型未完成可靠概述；未保存供应商错误正文或不完整输出')
    else:
        error = None
    with LOCK, _connect() as con:
        row = _record(con, owner, paper_id, project_id)  # expiry cannot be bypassed by a slow callback
        if error:
            return _failure(con, owner, paper_id, *error)
        now = _clock()
        first = row['first_success_at'] if row['first_success_at'] is not None else now
        expiry = row['expires_at'] if row['expires_at'] is not None else first + RETENTION_SECONDS
        con.execute('DELETE FROM digest_chunks WHERE paper_id=?', (paper_id,))
        for chunk in chunks:
            con.execute('INSERT INTO digest_chunks VALUES (?,?,?,?,?,?,?)',
                        (chunk['id'], paper_id, chunk['field'], chunk['text'], json.dumps(chunk['sources']), chunk['vector'], chunk['revision']))
        con.execute('''UPDATE papers SET status='summarized',summary=?,error=NULL,
          first_success_at=?,expires_at=?,purge_after=?,vector_status=? WHERE id=? AND owner=?''',
          (json.dumps(result, ensure_ascii=False), first, expiry, expiry, vector_status, paper_id, owner))
        return _public(_record(con, owner, paper_id))


def _terms(text):
    text = text.lower()
    words = re.findall(r'[a-z0-9_]+', text)
    for part in re.findall(r'[\u3400-\u9fff]+', text):
        words.extend(part[i:i + 2] for i in range(max(1, len(part) - 1)))
    return set(words)


def search(owner, query, top_k=4, project_id=''):
    _scope(owner, project_id)
    if not isinstance(query, str) or not query.strip() or len(query) > 2000:
        raise PaperError('INVALID_QUERY', '检索词为空或超过2000字符')
    if type(top_k) is not int or not 1 <= top_k <= 12:
        raise PaperError('INVALID_TOP_K', 'top_k须为1到12')
    with _connect() as con:
        now = _clock()
        rows = list(con.execute('''SELECT c.*,p.filename,p.summary,p.expires_at FROM digest_chunks c
          JOIN papers p ON p.id=c.paper_id WHERE p.owner=? AND p.project_id=?
          AND p.expires_at>? AND p.status='summarized' ''', (owner, project_id, now)))
    mode, degraded, scored = 'lexical', True, []
    qterms = _terms(query)
    for row in rows:
        terms = _terms(row['text'])
        score = len(qterms & terms) / math.sqrt(max(1, len(qterms)) * max(1, len(terms)))
        if score > 0:
            scored.append((score, row))
    try:
        with ENCODER_LOCK:
            encoder = _get_encoder()
            if encoder.count('query: ' + query) > 512:
                raise PaperError('EMBEDDING_LIMIT', '检索词超过本地向量预算，降级为词法检索')
            vector = encoder.encode([query], prefix='query: ')[0]
            compatible = [r for r in rows if r['vector'] is not None and r['revision'] == encoder.revision]
            if rows and len(compatible) != len(rows):
                raise PaperError('VECTOR_REBUILD_REQUIRED', '摘要向量缺失或版本不匹配，降级为词法检索')
            scored = [(float(vector @ encoder.np.frombuffer(r['vector'], dtype=encoder.np.float32)), r) for r in compatible]
            mode, degraded = 'vector', False
    except Exception:
        pass
    results = []
    for score, row in sorted(scored, key=lambda x: x[0], reverse=True)[:top_k]:
        if row['expires_at'] <= _clock():
            continue
        results.append({'chunk_id': row['id'], 'paper_id': row['paper_id'], 'field': row['field'], 'text': row['text'],
                        'sources': json.loads(row['sources']), 'filename': row['filename'],
                        'title': json.loads(row['summary'])['title'], 'score': round(score, 5),
                        'expires_at': _iso(row['expires_at']), 'content_origin': 'paper_digest_only',
                        'review_status': 'model_generated_unverified'})
    return {'mode': mode, 'degraded': degraded, 'items': results, 'scope': 'paper_digest_only',
            'warning': '向量不可用，当前为摘要词法检索；不是语义向量检索' if degraded else None}


def cleanup(dry_run=False):
    """Call from a background timer. Read paths independently deny expired data."""
    with LOCK, _connect() as con:
        rows = list(con.execute('SELECT * FROM papers WHERE COALESCE(expires_at,purge_after)<=?', (_clock(),)))
        purged, errors = [], []
        for row in rows:
            if not dry_run:
                try:
                    _path(row['id'], row['filename']).unlink(missing_ok=True)
                    con.execute('DELETE FROM papers WHERE id=?', (row['id'],))
                except OSError:
                    # Remove searchable content even if an original is locked by another process.
                    con.execute('DELETE FROM digest_chunks WHERE paper_id=?', (row['id'],))
                    con.execute("UPDATE papers SET summary=NULL,parse_info=NULL,error=NULL,status='expired' WHERE id=?", (row['id'],))
                    errors.append(row['id'])
                    continue
            purged.append(row['id'])
        return {'dry_run': bool(dry_run), 'expired_count': len(rows), 'purged': purged, 'retry_required': errors,
                'retention_days': 30, 'pending_hours': 24}


def recover_interrupted():
    """Explicit server-start hook; importing the module deliberately has no side effects."""
    with LOCK, _connect() as con:
        result = con.execute("UPDATE papers SET status='failed',error=? WHERE status='processing'",
                             (json.dumps({'code': 'INTERRUPTED', 'message': '服务重启中断了解析，可重新概述'}, ensure_ascii=False),))
        return result.rowcount
