"""Local, owner-scoped, content-only OOXML filling on immutable uploaded copies.

Not an Office renderer. Structural verification is mandatory, and Word exports still
require human visual review. Unsupported layouts are read-only, never reconstructed.
"""
import copy
import hashlib
import io
import json
import math
import re
import sqlite3
import threading
import uuid
import zipfile
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import unquote
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape
import personnel_store as personnel

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / '.local' / 'forms.sqlite3'
FILES = ROOT / '.local' / 'forms'
GUARD = threading.RLock()
MAX_UPLOAD = 15 * 1024 * 1024
MAX_EXPANDED = 40 * 1024 * 1024
NS = {'s': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main',
      'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
FORBIDDEN = re.compile(r'签[名字章字]|签署|签订|审批|批准|负责人|单位公章|盖章|承诺|保证|声明|真实性|真实性负责|说明人|经办人|审核|复核|制表人')
BLANK = re.compile(r'^[\s_＿]*$')
CELL = re.compile(r'<(?P<q>(?:[\w]+:)?c)\b(?P<a>[^>]*?)(?:\s*/>|>(?P<body>[\s\S]*?)</(?P=q)\s*>)')
PARA = re.compile(r'<w:p\b[^>]*?(?:/\s*>|>[\s\S]*?</w:p\s*>)')
RUN = re.compile(r'<w:r\b[^>]*?(?:/\s*>|>[\s\S]*?</w:r\s*>)')
TEXT = re.compile(r'(<w:t\b[^>]*>)([\s\S]*?)(</w:t\s*>)')


def _owner(owner):
    if not isinstance(owner, str) or not owner.strip() or len(owner) > 200:
        raise ValueError('需要当前登录账号')
    return owner


@contextmanager
def _connect():
    Path(DB).parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB, timeout=15)
    try:
        c.execute('CREATE TABLE IF NOT EXISTS form_jobs (id TEXT PRIMARY KEY, owner TEXT NOT NULL, data TEXT NOT NULL)')
        with c:
            yield c
    finally:
        c.close()


def _store(c, job):
    c.execute('INSERT INTO form_jobs VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data',
              (job['id'], job['owner'], json.dumps(job, ensure_ascii=False)))


def _load(c, owner, key):
    if not isinstance(key, str) or not re.fullmatch(r'[0-9a-f]{32}', key):
        raise ValueError('文件标识无效')
    row = c.execute('SELECT data FROM form_jobs WHERE id=? AND owner=?', (key, _owner(owner))).fetchone()
    if not row:
        raise ValueError('文件不存在或不属于当前账号')
    return json.loads(row[0])


def _public(job):
    result = copy.deepcopy(job)
    result.pop('owner', None)
    for target in result['targets']:
        target.pop('_loc', None)
    return result


def _path(key, filename):
    if not re.fullmatch(r'[0-9a-f]{32}', key):
        raise ValueError('文件标识无效')
    return Path(FILES) / key / filename


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def inspect_zip(data, ext):
    if not isinstance(data, bytes) or not data or len(data) > MAX_UPLOAD:
        raise ValueError('文件为空或超过15MB上传上限')
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = z.infolist()
        if not 1 <= len(infos) <= 1000:
            raise ValueError('OOXML文件成员数超限')
        names = set()
        package_names = {info.filename for info in infos}
        total = 0
        entries = {}
        for item in infos:
            name = item.filename
            path = PurePosixPath(name)
            if ('\\' in name or '\x00' in name or ':' in name or path.is_absolute()
                    or '..' in path.parts or name in names):
                raise ValueError('拒绝重复或不安全的压缩包路径')
            names.add(name)
            total += item.file_size
            if item.flag_bits & 1 or item.file_size > 12 * 1024 * 1024 or total > MAX_EXPANDED:
                raise ValueError('压缩包加密或解压大小超限')
            if item.file_size > max(item.compress_size, 1) * 200:
                raise ValueError('压缩比例异常')
            lower = name.lower()
            if any(x in lower for x in ('vbaproject', '/embeddings/', '/activex/', '_xmlsignatures/', 'customui/', 'oleobject', '/externallinks/')):
                raise ValueError('不支持宏、嵌入对象、活动控件或数字签名文件')
            content = z.read(item)
            if lower.endswith(('.xml', '.rels')):
                # Reject UTF-16/other encodings rather than let entity checks be bypassed.
                content.decode('utf-8-sig')
                if b'\x00' in content:
                    raise ValueError('只接受UTF-8编码的Office XML')
                if b'<!DOCTYPE' in content.upper() or b'<!ENTITY' in content.upper():
                    raise ValueError('拒绝DTD和XML实体')
                root = ET.fromstring(content)
                for instruction in root.iter('{' + NS['w'] + '}instrText'):
                    if re.search(r'(?i)\b(DDE(?:AUTO)?|INCLUDETEXT|INCLUDEPICTURE|HYPERLINK|DATABASE|LINK)\b', instruction.text or ''):
                        raise ValueError('不支持可访问外部内容的Word字段')
                if root.find('.//w:altChunk', NS) is not None:
                    raise ValueError('不支持嵌入HTML或替代内容')
                if lower.startswith('xl/worksheets/'):
                    for formula in root.iter('{' + NS['s'] + '}f'):
                        if re.search(r'(?i)\[|\||\b(?:WEBSERVICE|HYPERLINK|RTD|DDE|CALL|REGISTER\.ID)\s*\(', formula.text or ''):
                            raise ValueError('不支持外部或活动工作表公式')
                if lower.endswith('.rels'):
                    for rel in root:
                        target = rel.attrib.get('Target', '')
                        decoded = unquote(target).split('#', 1)[0]
                        if (rel.attrib.get('TargetMode', '').lower() == 'external'
                                or re.match(r'(?i)^[a-z][\w+.-]*:', decoded)
                                or decoded.startswith(('//', '\\')) or '\\' in decoded or ':' in decoded):
                            raise ValueError('不支持外部链接或外部关系')
                        # Resolve internal relationships relative to their source part;
                        # never preserve links that could escape the Office package.
                        base = [] if decoded.startswith('/') else list(PurePosixPath(name).parent.parent.parts)
                        for part in decoded.lstrip('/').split('/'):
                            if part in ('', '.'):
                                continue
                            if part == '..':
                                if not base:
                                    raise ValueError('内部关系不能指向压缩包外的路径')
                                base.pop()
                            else:
                                base.append(part)
                        if '/'.join(base) not in package_names:
                            raise ValueError('内部关系目标缺失，不能安全生成副本')
                if any(x in content.lower() for x in (b'macroenabled', b'vbaProject'.lower(), b'digitalsignature', b'oleobject')):
                    raise ValueError('不支持宏、嵌入对象或数字签名')
            entries[name] = content
        need = 'xl/workbook.xml' if ext == '.xlsx' else 'word/document.xml'
        if '[Content_Types].xml' not in entries or need not in entries:
            raise ValueError('文件内容与扩展名不符')
        return entries
    except (zipfile.BadZipFile, ET.ParseError, RuntimeError, UnicodeError, NotImplementedError) as exc:
        raise ValueError('无法安全解析该Office文件') from exc


def _target(key, label, current, loc, *, writable=True, reason='', limit=80, kind='text'):
    blank = bool(BLANK.fullmatch(current))
    if not blank:
        writable, reason = False, '已有内容，禁止自动覆盖'
    if FORBIDDEN.search(label):
        writable, reason = False, '签字、审批、承诺、印章及其日期只能人工处理'
    return {'target_id': key, 'label': label, 'current': current, 'blank': blank,
            'writable': writable, 'reason': reason, 'max_length': limit,
            'kind': kind, '_loc': loc}


def _cell_value(cell, strings):
    if cell.attrib.get('t') == 'inlineStr':
        return ''.join(cell.itertext())
    value = cell.find('s:v', NS)
    if value is None:
        return ''
    if cell.attrib.get('t') == 's':
        try:
            return strings[int(value.text or '')]
        except (IndexError, ValueError):
            raise ValueError('共享字符串索引无效')
    return value.text or ''


def _colnum(letters):
    value = 0
    for char in letters:
        value = value * 26 + ord(char) - 64
    return value


def _coords(ref):
    m = re.fullmatch(r'([A-Z]{1,3})([1-9][0-9]{0,6})', ref)
    if not m or _colnum(m[1]) > 16384 or int(m[2]) > 1048576:
        raise ValueError('单元格坐标无效')
    return _colnum(m[1]), int(m[2])


def _xlsx_targets(entries):
    strings = []
    if 'xl/sharedStrings.xml' in entries:
        root = ET.fromstring(entries['xl/sharedStrings.xml'])
        strings = [''.join(si.itertext()) for si in root]
    workbook = ET.fromstring(entries['xl/workbook.xml'])
    properties = workbook.find('s:workbookPr', NS)
    date1904 = properties is not None and properties.attrib.get('date1904', '0').lower() in ('1', 'true')
    date_styles = set()
    if 'xl/styles.xml' in entries:
        styles = ET.fromstring(entries['xl/styles.xml'])
        custom = {int(n.attrib['numFmtId']): n.attrib.get('formatCode', '')
                  for n in styles.findall('s:numFmts/s:numFmt', NS)}
        xfs = styles.find('s:cellXfs', NS)
        for index, xf in enumerate(xfs if xfs is not None else []):
            number = int(xf.attrib.get('numFmtId', '0'))
            pattern = re.sub(r'"[^"]*"|\\.|\[[^\]]*\]', '', custom.get(number, '')).lower()
            if number in set(range(14, 23)) | set(range(27, 37)) | set(range(50, 59)) or re.search(r'[dy]', pattern):
                date_styles.add(index)
    targets = []
    sheet_count = 0
    for member in sorted(entries):
        if not re.fullmatch(r'xl/worksheets/sheet\d+\.xml', member):
            continue
        sheet_count += 1
        if sheet_count > 25:
            raise ValueError('工作表过多，请拆分后处理')
        root = ET.fromstring(entries[member])
        protected = root.find('s:sheetProtection', NS) is not None
        all_cells = root.findall('.//s:sheetData/s:row/s:c', NS)
        cells = {c.attrib['r']: c for c in all_cells}
        if len(all_cells) != len(cells) or len(targets) + len(cells) > 20000:
            raise ValueError('单元格重复或表格过大，请拆分后处理')
        values = {ref: _cell_value(c, strings) for ref, c in cells.items()}
        row_values = {}
        for ref, value in values.items():
            row_values.setdefault(_coords(ref)[1], []).append(value)
        merges = []
        for m in root.findall('s:mergeCells/s:mergeCell', NS):
            a, b = m.attrib['ref'].split(':')
            merges.append((_coords(a), _coords(b), a))
        if len(merges) > 500:
            raise ValueError('合并区域过多，需要专用模板适配器')
        signing_rows = [_coords(ref)[1] for ref, value in values.items() if FORBIDDEN.search(value)]
        for ref, cell in cells.items():
            col, row = _coords(ref)
            letters = re.match(r'[A-Z]+', ref)[0]
            header = ' / '.join(dict.fromkeys(values.get(f'{letters}{r}', '') for r in (1, 2)
                                             if values.get(f'{letters}{r}', '').strip()))
            # A signing/approval label anywhere on the row protects adjacent blank dates too.
            row_words = ' '.join(row_values[row])
            label = f'{member.rsplit("/",1)[-1]} · {ref} · {header}'
            writable, reason = True, ''
            if protected:
                writable, reason = False, '受保护工作表，不能自动修改'
            elif row <= 2:
                writable, reason = False, '表头区域不自动改写'
            elif cell.find('s:f', NS) is not None:
                writable, reason = False, '公式单元格禁止改写'
            elif FORBIDDEN.search(row_words):
                writable, reason = False, '签字/审批所在行及日期需人工处理'
            elif signing_rows and row >= min(signing_rows) and min(signing_rows) > 2:
                writable, reason = False, '签字/审批之后的区域需人工处理，不能推测空白用途'
            elif any(a[0] <= col <= b[0] and a[1] <= row <= b[1] and ref != anchor
                     for a, b, anchor in merges):
                writable, reason = False, '合并区域非锚点，禁止写入'
            kind = ('date' if re.search(r'日期|时间', header) else
                    'number' if re.search(r'金额|费用|票数|张数|数量|\bcount\b', header, re.I) else 'text')
            targets.append(_target(f'{member}:{ref}', label, values[ref],
                                   {'member': member, 'ref': ref,
                                    'date_numeric': int(cell.attrib.get('s', '0')) in date_styles,
                                    'date1904': date1904}, writable=writable,
                                   reason=reason, limit=40 if kind == 'text' else 20, kind=kind))
    if len(targets) > 20000:
        raise ValueError('工作表过大，请拆分后处理')
    return targets, 'xlsx_existing_cells_v1'


def _docx_targets(entries):
    data = entries['word/document.xml'].decode('utf-8')
    paragraphs = list(PARA.finditer(data))
    root = ET.fromstring(entries['word/document.xml'])
    ps = root.findall('.//w:p', NS)
    texts = [''.join(p.itertext()) for p in ps]
    tables = root.findall('.//w:tbl', NS)
    rows = tables[0].findall('w:tr', NS) if len(tables) == 1 else []
    table_shape = (len(rows) == 4 and [len(row.findall('w:tc', NS)) for row in rows] == [1, 1, 1, 1]
                   and [len(row.findall('.//w:p', NS)) for row in rows] == [2, 18, 2, 5])
    known = (len(paragraphs) == len(ps) == 30
             and table_shape
             and '差旅费报销情况说明（非科研项目经费）' == texts[1]
             and texts[3].startswith('项目名称：')
             and texts[5].strip() == '无住宿发票' and texts[7].strip() == '缺失票据'
             and texts[9].strip() == '产生退票费或改签费' and texts[11].strip() == '未使用公务卡'
             and texts[13].strip() == '他人垫付费用' and '真实性负责' in texts[19])
    if not known:
        return [_target(f'word:p{i}', content[:100], content, {}, writable=False,
                        reason='未识别的Word版式，仅供查看；需建立并验证专用模板适配器')
                for i, content in enumerate(texts) if content.strip()], 'docx_readonly'
    groups = [(3, 1, 1, '项目名称', 40), (6, 0, 0, '无住宿发票·人员', 12),
              (6, 2, 5, '无住宿发票·实际原因（必须由用户提供）', 24),
              (6, 7, 10, '无住宿发票·票据说明', 12),
              (8, 0, 6, '缺失票据·人员', 12), (8, 8, 12, '缺失票据·实际原因（必须由用户提供）', 24),
              (8, 14, 17, '缺失票据·票据种类', 12), (8, 19, 22, '缺失票据·费用（必须由用户提供）', 12),
              (10, 0, 0, '退改签·人员', 12), (10, 2, 7, '退改签·实际原因（必须由用户提供）', 24),
              (10, 9, 10, '退改签·费用（必须由用户提供）', 12),
              (12, 0, 5, '未使用公务卡·人员', 12), (12, 7, 21, '未使用公务卡·实际原因（必须由用户提供）', 24),
              (14, 0, 5, '他人垫付·人员', 12), (14, 7, 17, '他人垫付·实际原因（必须由用户提供）', 24),
              (14, 19, 26, '他人垫付·收款人', 12)]
    # Matching a title alone is not an adapter: fixed prose/run positions must match
    # the verified template, or relabelled signature blanks could masquerade as fields.
    expected_prose = {3: '项目名称：', 6: '因无住宿发票，申请报销其他相关费用。',
                      8: '因缺失，特申请报销费用。', 10: '因产生，特申请报销。',
                      12: '因未使用公务卡，特申请报销。', 14: '因将报销款打给垫付人。'}
    for pi, expected in expected_prose.items():
        excluded = {i for p, a, b, _, _ in groups if p == pi for i in range(a, b + 1)}
        fixed = ''.join(''.join(run.itertext()) for i, run in enumerate(ps[pi].findall('w:r', NS))
                        if i not in excluded)
        if fixed != expected:
            return [], 'docx_readonly'
    targets = []
    for pi, start, end, label, limit in groups:
        runs = ps[pi].findall('w:r', NS)
        if len(runs) <= end or any(len(r.findall('w:t', NS)) != 1 for r in runs[start:end + 1]):
            return [], 'docx_readonly'
        current = ''.join(''.join(r.itertext()) for r in runs[start:end + 1])
        targets.append(_target(f'word:p{pi}:r{start}-{end}', label, current,
                               {'member': 'word/document.xml', 'paragraph': pi, 'start': start, 'end': end}, limit=limit))
    for pi in (2, 19, 21, 23, 24, 28):
        targets.append(_target(f'word:p{pi}:protected', texts[pi], texts[pi], {},
                               writable=False, reason='已有单位信息或签字/审批/承诺区域，禁止修改'))
    return targets, 'ccnu_nonresearch_travel_v1'


def upload(owner, filename, data):
    _owner(owner)
    if not isinstance(filename, str) or len(filename) > 240 or '\x00' in filename:
        raise ValueError('文件名无效')
    filename = filename.replace('\\', '/').rsplit('/', 1)[-1]
    ext = Path(filename).suffix.lower()
    if ext not in ('.xlsx', '.docx'):
        raise ValueError('首版仅支持无宏的.xlsx和.docx；其他格式暂不自动填报')
    entries = inspect_zip(data, ext)
    try:
        targets, adapter = _xlsx_targets(entries) if ext == '.xlsx' else _docx_targets(entries)
    except (KeyError, IndexError, TypeError, OverflowError) as exc:
        raise ValueError('Office模板结构无效，需要人工核对') from exc
    key = uuid.uuid4().hex
    now = datetime.now(timezone.utc).isoformat()
    job = {'id': key, 'owner': owner, 'filename': filename, 'extension': ext, 'adapter': adapter,
           'status': 'preview', 'created_at': now, 'updated_at': now, 'targets': targets,
           'original_sha256': _sha(data), 'output_sha256': None, 'patch_count': 0,
           'verification': {'original_preserved': True, 'visual_review_required': ext == '.docx',
                            'structural_verified': False, 'layout_guaranteed': False},
           'notice': '只在副本填入已确认的空白字段；不调用模型，不代签、不审批、不编造原因或金额。'
                     + (' Word输出必须人工逐页核对分页和版式。' if ext == '.docx' else '')}
    with GUARD, _connect() as c:
        path = _path(key, 'original' + ext)
        path.parent.mkdir(parents=True, exist_ok=False)
        path.write_bytes(data)
        _store(c, job)
    return _public(job)


def get_job(owner, key):
    with GUARD, _connect() as c:
        return _public(_load(c, owner, key))


def _value(value, target):
    kind = target['kind']
    if kind == 'number':
        if isinstance(value, bool):
            raise ValueError('金额/数量必须是用户核实的有限数字')
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            raise ValueError('金额/数量必须是用户核实的有限数字')
        if not math.isfinite(number) or abs(number) > 1e12:
            raise ValueError('金额/数量超出允许范围')
        return format(number, '.15g'), 'n'
    if not isinstance(value, str) or not value.strip() or len(value) > target['max_length']:
        raise ValueError('填写内容为空或过长；不能调整版式容纳长内容')
    if any(ord(ch) < 32 for ch in value) or any(ch in value for ch in ('\x7f', '\u2028', '\u2029')):
        raise ValueError('不允许换行或控制字符，不能改变表格结构')
    if value.lstrip().startswith(('=', '+', '-', '@')):
        raise ValueError('不允许公式或可执行单元格内容')
    if kind == 'date':
        try:
            day = date.fromisoformat(value)
        except ValueError:
            raise ValueError('日期请使用YYYY-MM-DD')
        # General/text styles must not display an unexplained serial number.
        if not target['_loc'].get('date_numeric'):
            return value, 'text'
        epoch = date(1904, 1, 1) if target['_loc'].get('date1904') else date(1899, 12, 30)
        return str((day - epoch).days), 'n'
    return value, 'text'


def _replace_cells(xml, replacements):
    hits = set()
    def replace(match):
        attrs = match['a']
        ref = re.search(r'\br\s*=\s*[\"\']([^\"\']+)[\"\']', attrs)
        if not ref or ref[1] not in replacements:
            return match[0]
        if ref[1] in hits:
            raise ValueError('单元格坐标重复')
        hits.add(ref[1])
        value, kind = replacements[ref[1]]
        attrs = re.sub(r'\s+t\s*=\s*([\"\']).*?\1', '', attrs)
        q = match['q']
        prefix = q[:-1]
        if kind == 'n':
            return f'<{q}{attrs}><{prefix}v>{escape(value)}</{prefix}v></{q}>'
        return (f'<{q}{attrs} t="inlineStr"><{prefix}is><{prefix}t xml:space="preserve">'
                f'{escape(value)}</{prefix}t></{prefix}is></{q}>')
    result = CELL.sub(replace, xml)
    if hits != set(replacements):
        raise ValueError('目标单元格不再存在，未生成结果')
    return result


def _replace_runs(xml, replacements):
    paragraphs = list(PARA.finditer(xml))
    changes = []
    for pi, specs in replacements.items():
        paragraph = paragraphs[pi]
        runs = list(RUN.finditer(paragraph[0]))
        patches = []
        for start, end, value in specs:
            for i in range(start, end + 1):
                run = runs[i]
                texts = list(TEXT.finditer(run[0]))
                if len(texts) != 1:
                    raise ValueError('Word空白格式已变化，不能安全填报')
                t = texts[0]
                patches.append((run.start() + t.start(2), run.start() + t.end(2), escape(value) if i == start else ''))
        content = paragraph[0]
        for start, end, value in sorted(patches, reverse=True):
            content = content[:start] + value + content[end:]
        changes.append((paragraph.start(), paragraph.end(), content))
    for start, end, value in sorted(changes, reverse=True):
        xml = xml[:start] + value + xml[end:]
    return xml


def _normalized(xml, ext, selected):
    """Only selected content/type may differ. Attributes/styles/runs stay identical."""
    root = ET.fromstring(xml)
    if ext == '.xlsx':
        for cell in root.findall('.//s:sheetData/s:row/s:c', NS):
            if cell.attrib['r'] in selected:
                cell.attrib.pop('t', None)
                for child in list(cell):
                    if child.tag not in ('{' + NS['s'] + '}v', '{' + NS['s'] + '}is'):
                        raise ValueError('目标含有非普通内容，禁止改写')
                    cell.remove(child)
    else:
        paragraphs = root.findall('.//w:p', NS)
        for pi, specs in selected.items():
            runs = paragraphs[pi].findall('w:r', NS)
            for start, end, _ in specs:
                for run in runs[start:end + 1]:
                    for text in run.findall('w:t', NS):
                        text.text = None
    return ET.tostring(root, encoding='unicode')


def fill(owner, key, patches, confirmed, test_mode=False):
    if confirmed is not True:
        raise ValueError('请先逐项确认填写内容，才会在副本写入')
    if not isinstance(patches, list) or not 1 <= len(patches) <= 300:
        raise ValueError('请提供1—300个已确认空白字段')
    with GUARD, _connect() as c:
        job = _load(c, owner, key)
        if job['status'] == 'filled':
            raise ValueError('该文件已生成副本；请重新上传原模板，不能覆盖已填内容')
        raw = _path(key, 'original' + job['extension']).read_bytes()
        if _sha(raw) != job['original_sha256']:
            raise ValueError('原始文件校验失败')
        entries = inspect_zip(raw, job['extension'])
        byid = {target['target_id']: target for target in job['targets']}
        chosen = set()
        replacements = {}
        used_synthetic = False
        for patch in patches:
            if not isinstance(patch, dict):
                raise ValueError('填写项格式无效')
            target = byid.get(patch.get('target_id'))
            if not target or not target['writable'] or not target['blank']:
                raise ValueError('目标不可填写；签字、审批、承诺、已有内容和未知布局禁止修改')
            if target['target_id'] in chosen:
                raise ValueError('同一目标不能重复提交')
            chosen.add(target['target_id'])
            if 'personnel_field' in patch:
                field = patch['personnel_field']
                if field not in personnel.FIELDS or 'value' in patch:
                    raise ValueError('请选择有效的本地人员字段，不能混合来源')
                record = personnel.get_for_fill(owner, test_mode=test_mode)
                value = record[field]
                used_synthetic = used_synthetic or record['is_synthetic']
            else:
                value = patch.get('value')
                if isinstance(value, str) and re.search(r'TEST-(?:ID|BANK)-|（虚拟）', value, re.I):
                    if test_mode is not True:
                        raise ValueError('明确标记的虚拟资料不能用于正式填报')
                    used_synthetic = True
            value, kind = _value(value, target)
            loc = target['_loc']
            selected = replacements.setdefault(loc['member'], {})
            if job['extension'] == '.xlsx':
                selected[loc['ref']] = (value, kind)
            else:
                selected.setdefault(loc['paragraph'], []).append((loc['start'], loc['end'], value))
        updated = dict(entries)
        for member, selected in replacements.items():
            xml = entries[member].decode('utf-8')
            result = (_replace_cells(xml, selected) if job['extension'] == '.xlsx'
                      else _replace_runs(xml, selected))
            out = result.encode('utf-8')
            if _normalized(entries[member], job['extension'], selected) != _normalized(out, job['extension'], selected):
                raise ValueError('结构校验未通过：未生成下载文件')
            updated[member] = out
        output = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(raw)) as original, zipfile.ZipFile(output, 'w') as dest:
            for info in original.infolist():
                dest.writestr(copy.copy(info), updated[info.filename])
            dest.comment = original.comment
        content = output.getvalue()
        verified = inspect_zip(content, job['extension'])
        unchanged = [name for name in entries if name not in replacements]
        if any(entries[name] != verified[name] for name in unchanged):
            raise ValueError('非目标文件内容发生变化，未生成结果')
        path = _path(key, 'filled' + job['extension'])
        path.write_bytes(content)
        job.update(status='filled', output_sha256=_sha(content), patch_count=len(chosen),
                   updated_at=datetime.now(timezone.utc).isoformat(), is_test_output=used_synthetic,
                   verification={'original_preserved': True, 'structural_verified': True,
                                 'non_target_entries_identical': True, 'unchanged_entry_count': len(unchanged),
                                 'styles_unchanged': True, 'formulas_unchanged': True,
                                 'visual_review_required': job['extension'] == '.docx', 'layout_guaranteed': False})
        job['filled_targets'] = sorted(chosen)
        _store(c, job)
        return _public(job)


def get_download(owner, key):
    with GUARD, _connect() as c:
        job = _load(c, owner, key)
        if job['status'] != 'filled':
            raise ValueError('尚未生成已确认填报副本')
        path = _path(key, 'filled' + job['extension'])
        if not path.is_file() or _sha(path.read_bytes()) != job['output_sha256']:
            raise ValueError('下载文件校验失败')
        prefix = '仅测试_' if job.get('is_test_output') else '待人工复核_'
        return path, prefix + job['filename']
