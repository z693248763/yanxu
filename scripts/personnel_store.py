"""Local-only personnel SQL store. Synthetic fixtures are never formal-fill data.

No model/network integration lives here. Sensitive identifiers are TEXT, never numbers.
Only the explicit seed CLI creates synthetic rows, and it never replaces existing data.
"""
from datetime import datetime, timezone
from contextlib import contextmanager
from pathlib import Path
import sqlite3
import threading

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / '.local' / 'personnel.sqlite3'
GUARD = threading.RLock()
FIELDS = ('name', 'student_id', 'national_id', 'gender', 'grade', 'native_place', 'bank_card')


def _owner(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 200:
        raise ValueError('需要当前登录账号')
    return value


@contextmanager
def connect():
    Path(DB).parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB, timeout=15)
    c.row_factory = sqlite3.Row
    try:
        c.execute('PRAGMA foreign_keys=ON')
        c.execute('''CREATE TABLE IF NOT EXISTS personnel (
        account_id TEXT PRIMARY KEY, name TEXT NOT NULL, student_id TEXT NOT NULL UNIQUE,
        national_id TEXT NOT NULL, gender TEXT NOT NULL, grade TEXT NOT NULL,
        native_place TEXT NOT NULL, bank_card TEXT NOT NULL,
        is_synthetic INTEGER NOT NULL CHECK(is_synthetic IN (0,1)),
        source TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)''')
        with c:
            yield c
    finally:
        c.close()


class MissingPersonnel(ValueError):pass

def _get(owner):
    with GUARD, connect() as c:
        row = c.execute('SELECT * FROM personnel WHERE account_id=?', (_owner(owner),)).fetchone()
    if row is None:
        raise MissingPersonnel('当前账号尚未建立人员资料')
    result = dict(row)
    result['is_synthetic'] = bool(result['is_synthetic'])
    return result


def masked_self(owner):
    result = _get(owner)
    for field in ('national_id', 'bank_card'):
        value = result[field]
        result[field] = ('测试标识·' if result['is_synthetic'] else '****') + value[-4:]
    result['formal_fill_allowed'] = not result['is_synthetic']
    return result


def get_for_fill(owner, test_mode=False):
    result = _get(owner)
    if result['is_synthetic'] and test_mode is not True:
        raise ValueError('虚拟人员资料仅允许显式测试模式，不能用于正式填报')
    return result
