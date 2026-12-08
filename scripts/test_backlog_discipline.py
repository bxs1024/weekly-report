"""遗漏任务清单（.governance/BACKLOG.md）的纪律检查。

为什么需要这组测试：业主原话「光靠我是记不住的」。清单本身谁都会写，
烂掉的方式是固定的两种，而且都不报错：

  ① 新开一张任务卡，压根不提清单 → 清单越积越厚，永远没人回头看；
  ② 任务卡里写了 `backlog: [B-099]`，但清单里根本没有 B-099 → 看起来像处理过，
     实际是编的编号，比不写更坏（它会让「已登记」这个信号失真）。

所以这里不检查清单内容写得好不好（那是人的判断），只检查**接口没被绕过**：
每张卡都得表态、每个编号都得真实存在、每个条目都得有判定条件。
"""

import os
import re
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TASKS_DIR = REPO_ROOT / '.governance' / 'tasks'
BACKLOG = REPO_ROOT / '.governance' / 'BACKLOG.md'

ID_RE = re.compile(r'^B-\d{3}$')
ROW_RE = re.compile(r'^\|\s*(B-\d{3})\s*\|')


def _front_matter(path):
    """只取 `---` 之间的顶层 `key: value`，够用就行，不引第三方 yaml。"""
    meta = {}
    lines = Path(path).read_text(encoding='utf-8').splitlines()
    if not lines or lines[0].strip() != '---':
        return meta
    for line in lines[1:]:
        if line.strip() == '---':
            break
        if ':' in line and not line.startswith((' ', '\t')):
            key, _, value = line.partition(':')
            meta[key.strip()] = value.strip()
    return meta


def _parse_ids(raw):
    """把 `backlog: [B-001, B-004]` 解析成列表；`[]` 解析成空列表。"""
    raw = (raw or '').strip()
    if not raw.startswith('[') or not raw.endswith(']'):
        return None  # 格式不对，返回 None 好跟「空列表」区分开
    inner = raw[1:-1].strip()
    if not inner:
        return []
    return [x.strip().strip('"\'') for x in inner.split(',') if x.strip()]


def _backlog_ids(path=BACKLOG):
    ids = []
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        m = ROW_RE.match(line)
        if m:
            ids.append(m.group(1))
    return ids


def _check(tasks_dir, backlog_path):
    """返回问题列表。空列表 = 过关。"""
    problems = []
    known = set(_backlog_ids(backlog_path))

    # 清单自身：编号不许重复、每行都得有判定条件（最后一格非空）
    seen = set()
    for line in Path(backlog_path).read_text(encoding='utf-8').splitlines():
        m = ROW_RE.match(line)
        if not m:
            continue
        bid = m.group(1)
        if bid in seen:
            problems.append(f'清单里编号重复：{bid}')
        seen.add(bid)
        cells = [c.strip() for c in line.strip().strip('|').split('|')]
        if len(cells) < 3 or not cells[-1]:
            problems.append(f'{bid} 缺少判定条件（最后一格为空）')

    # 每张任务卡都要表态
    for card in sorted(Path(tasks_dir).glob('*.md')):
        meta = _front_matter(card)
        if 'backlog' not in meta:
            problems.append(f'{card.name} 缺 backlog 字段：'
                            f'新开任务卡必须写 backlog: [...] 或 backlog: []')
            continue
        ids = _parse_ids(meta['backlog'])
        if ids is None:
            problems.append(f'{card.name} 的 backlog 字段格式不对，'
                            f'要写成 backlog: [B-001] 或 backlog: []')
            continue
        for bid in ids:
            if not ID_RE.match(bid):
                problems.append(f'{card.name} 引用了非法编号：{bid}')
            elif bid not in known:
                problems.append(f'{card.name} 引用了清单里不存在的编号：{bid}')
    return problems


# ── 正式检查 ────────────────────────────────────────────────

def test_backlog_discipline_passes():
    problems = _check(TASKS_DIR, BACKLOG)
    assert not problems, '遗漏任务清单纪律不通过：\n  - ' + '\n  - '.join(problems)


def test_backlog_file_exists_and_has_entries():
    assert BACKLOG.exists(), '.governance/BACKLOG.md 不见了'
    ids = _backlog_ids()
    assert len(ids) >= 10, f'清单只剩 {len(ids)} 条，可能被误删'
    assert len(set(ids)) == len(ids), '清单里有重复编号'


def test_all_task_cards_declare_backlog():
    cards = sorted(TASKS_DIR.glob('*.md'))
    assert cards, '一张任务卡都没有，检查等于没跑'
    missing = [c.name for c in cards if 'backlog' not in _front_matter(c)]
    assert not missing, '这些任务卡没写 backlog 字段：' + ', '.join(missing)


# ── 反事实：把接口破掉，检查必须真的报 ──────────────────────

def test_counterfactual_missing_field_is_detected():
    """造一张不写 backlog 的卡，确认真的会被标出来。"""
    with tempfile.TemporaryDirectory() as td:
        card = Path(td) / 'T-9999-01-01-001.md'
        card.write_text('---\nid: T-9999-01-01-001\ngoal: 假卡\n---\n\n正文\n',
                        encoding='utf-8')
        problems = _check(td, BACKLOG)
        assert any('缺 backlog 字段' in p for p in problems), \
            '不写 backlog 字段竟然没被拦下，这道闸是假的'


def test_counterfactual_unknown_id_is_detected():
    """写一个清单里不存在的编号，确认真的会被标出来。"""
    with tempfile.TemporaryDirectory() as td:
        card = Path(td) / 'T-9999-01-01-002.md'
        card.write_text('---\nid: T-9999-01-01-002\nbacklog: [B-999]\n---\n\n正文\n',
                        encoding='utf-8')
        problems = _check(td, BACKLOG)
        assert any('B-999' in p for p in problems), \
            '编造的编号竟然被放过，清单会变成可以随便填的表格'


def test_counterfactual_empty_list_is_allowed():
    """`backlog: []` 是合法表态（本单一条没碰），不能被误判成没写。"""
    with tempfile.TemporaryDirectory() as td:
        card = Path(td) / 'T-9999-01-01-003.md'
        card.write_text('---\nid: T-9999-01-01-003\nbacklog: []\n---\n\n正文\n',
                        encoding='utf-8')
        problems = _check(td, BACKLOG)
        assert not problems, '空列表被误判了：' + '; '.join(problems)


if __name__ == '__main__':
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            try:
                fn()
                print('  PASS', name)
            except AssertionError as exc:
                failed += 1
                print('  FAIL', name)
                print('      ', exc)
    print(f'== test_backlog_discipline.py: {failed} failed')
    sys.exit(1 if failed else 0)
