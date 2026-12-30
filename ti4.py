"""Portable, offline TI4 evidence index. Python 3.11+, SQLite FTS5."""
import argparse
import json
import os
import re
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from pathlib import Path

if __package__:
    from .corpus import SUPPLEMENT, Snapshot, require
else:
    from corpus import SUPPLEMENT, Snapshot, require


def snapshot_for(root):
    if (Path(root) / 'raw').is_dir():
        if __package__:
            from .normalize import Raw
        else:
            from normalize import Raw
        return Raw(root)
    return Snapshot(root)

SCHEMA = 2
SCHEMA_SQL = f'''
PRAGMA foreign_keys=ON;
PRAGMA user_version={SCHEMA};
CREATE TABLE inputs(path TEXT PRIMARY KEY, size INTEGER NOT NULL, modified INTEGER NOT NULL);
CREATE TABLE sources(source TEXT PRIMARY KEY, authority TEXT NOT NULL, version TEXT NOT NULL,
                     url TEXT NOT NULL, sha256 TEXT NOT NULL, title TEXT NOT NULL);
CREATE TABLE evidence(id TEXT UNIQUE NOT NULL, kind TEXT NOT NULL, context TEXT NOT NULL,
                      category TEXT NOT NULL, source TEXT NOT NULL REFERENCES sources,
                      locator TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL, payload TEXT NOT NULL);
CREATE INDEX citations ON evidence(source,locator);
CREATE VIRTUAL TABLE search USING fts5(title, body, content=evidence, tokenize='unicode61');
'''


def strings(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)
    elif isinstance(value, str):
        yield value


def records(snapshot):
    for kind, key, context, row in snapshot.records():
        source = row['source_id']
        meta = snapshot.sources[source]
        require(row.get('version', meta['version']) == meta['version'], key)
        if 'image_locator' in row:
            image = row['data']['source_id']
            row['image_citation'] = {k: snapshot.sources[image][k]
                                     for k in ('source_id', 'authority', 'version', 'url', 'sha256')}
            row['image_citation']['locator'] = row['image_locator']
        category = row.get('category') or row.get('type') or kind
        title = row.get('name') or row.get('topic') or row.get('printed_label') or row.get('deck')
        if kind in ('faq', 'errata'):
            title = row['text'].splitlines()[0]
        title = title or meta['title']
        body = row.get('text') or '\n'.join(strings(row))
        yield (kind + ':' + key, kind, context, category, source, row['locator'], title, body,
               json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(',', ':')))


def sources(snapshot):
    for key, s in snapshot.sources.items():
        yield key, s['authority'], s['version'], s['url'], s['sha256'], s['title']


def check(db):
    require(db.execute('PRAGMA integrity_check').fetchall() == [('ok',)], 'SQLite integrity')
    require(not db.execute('PRAGMA foreign_key_check').fetchall(), 'foreign keys')
    require(db.execute('SELECT 1 FROM search_vocab LIMIT 1').fetchone(), 'empty FTS')
    return dict(db.execute('SELECT kind,count(*) FROM evidence GROUP BY kind'))


def fresh(db, root):
    require(db.execute('PRAGMA user_version').fetchone()[0] == SCHEMA, 'schema; rebuild')
    included = db.execute('SELECT 1 FROM inputs WHERE path=?', (SUPPLEMENT,)).fetchone()
    require(bool(included) == (root / SUPPLEMENT).exists(), 'supplement changed; update')
    for name, size, modified in db.execute('SELECT * FROM inputs'):
        path = (root / name).resolve(strict=True)
        require(path.is_relative_to(root), name)
        stat = path.stat()
        require((stat.st_size, stat.st_mtime_ns) == (size, modified), f'stale {name}; update')


@contextmanager
def reader(root):
    root = Path(root).resolve(strict=True)
    path = root / 'ti4.sqlite3'
    if not path.is_file():
        raise FileNotFoundError(f'{path}: build first')
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA trusted_schema=OFF')
        fresh(db, root)
        yield db


def build(root):
    snapshot = snapshot_for(root)
    fd, name = tempfile.mkstemp(dir=snapshot.root, prefix='.ti4-', suffix='.sqlite3')
    os.close(fd)
    temp = Path(name)
    try:
        with closing(sqlite3.connect(temp)) as db, db:
            db.executescript(SCHEMA_SQL)
            db.executemany('INSERT INTO sources VALUES (?,?,?,?,?,?)', sources(snapshot))
            db.executemany('INSERT INTO evidence VALUES (?,?,?,?,?,?,?,?,?)', records(snapshot))
            db.executemany('INSERT INTO inputs VALUES (?,?,?)',
                           ((k, *v) for k, v in snapshot.inputs.items()))
            db.execute("INSERT INTO search(search) VALUES('rebuild')")
            db.execute("INSERT INTO search(search,rank) VALUES('integrity-check',1)")
            db.execute('CREATE VIRTUAL TABLE search_vocab USING fts5vocab(search, row)')
            counts = check(db)
            fresh(db, snapshot.root)
        temp.replace(snapshot.root / 'ti4.sqlite3')
        return {'sources': len(snapshot.sources), 'counts': counts}
    finally:
        temp.unlink(missing_ok=True)


def verify(root):
    snapshot = snapshot_for(root)
    with reader(root) as db:
        counts = check(db)
        for table, expected in [('sources', sources(snapshot)), ('evidence', records(snapshot))]:
            actual = db.execute(f'SELECT * FROM {table} ORDER BY rowid')
            for row in expected:
                require(actual.fetchone() == row, row[0])
            require(actual.fetchone() is None, table)
        require(dict((p, (s, t)) for p, s, t in db.execute('SELECT * FROM inputs')) == snapshot.inputs, 'inputs')
        return {'sources': len(snapshot.sources), 'counts': counts}


FILTERS = {'kind': 'e.kind', 'context': 'e.context', 'category': 'e.category',
           'source': 'e.source', 'version': 's.version', 'authority': 's.authority', 'id': 'e.id'}


def faq_terms(text):
    # Retain both halves of compounds and the joined spelling when PDF wrapping splits a word.
    text = text.casefold().replace('\u00ad', '')
    words = set(re.findall(r'[^\W_]+', text))
    words.update(a + b for a, b in re.findall(r'(\w+)[-‐‑]\s*(\w+)', text))
    return words


def ranked_faq(rows, text, limit):
    # Small publisher set: rank alternative wording without changing the installed database.
    with closing(sqlite3.connect(':memory:')) as index:
        index.execute('CREATE VIRTUAL TABLE faq USING fts5(words, tokenize="porter unicode61")')
        index.executemany('INSERT INTO faq(rowid, words) VALUES (?,?)', (
            (i, ' '.join(sorted(faq_terms(json.loads(row['payload'])['text'])))) for i, row in enumerate(rows)))
        terms = faq_terms(text) - set('a an and are as at be by can do does for from how i if in is it of on or the to when with'.split())
        if not terms:
            return []
        match = ' OR '.join(f'"{term}"' for term in sorted(terms))
        return [rows[i] for i, in index.execute(
            'SELECT rowid FROM faq WHERE faq MATCH ? ORDER BY rank, rowid LIMIT ?', (match, limit))]


def query(root, text='', *, limit=10, **filters):
    """Literal AND search, ranked FAQ terms, or exact field lookup."""
    if type(limit) is not int or not 1 <= limit <= 100 or not filters.keys() <= FILTERS.keys():
        raise ValueError('invalid limit or field')
    sql = '''SELECT e.id,e.kind,e.context,e.category,e.title,e.source,s.title AS source_title,
                    s.authority,s.version,s.url,s.sha256,e.locator,e.payload
             FROM evidence e JOIN sources s USING(source)'''
    clauses, params = [], []
    order = 'e.id'
    focused = text and filters.get('kind') == 'faq'
    if text:
        tokens = re.findall(r'[^\W_]+', text)
        if not tokens or len(tokens) > 32 or len(text) > 512:
            raise ValueError('use 1–32 words, at most 512 characters')
        if not focused:
            sql += ' JOIN search ON search.rowid=e.rowid'
            clauses.append('search MATCH ?')
            params.append(' AND '.join(f'"{t}"' for t in tokens))
            order = 'bm25(search, 6, 1), e.id'
    for key, value in filters.items():
        if not isinstance(value, str) or not value:
            raise ValueError('empty filter')
        clauses.append(FILTERS[key] + '=?')
        params.append(value)
    if not clauses:
        raise ValueError('supply words or an exact filter')
    sql += ' WHERE ' + ' AND '.join(clauses) + ' ORDER BY ' + order + ' LIMIT ?'
    with reader(root) as db:
        db.row_factory = sqlite3.Row
        hits = []
        rows = db.execute(sql, (*params, -1 if focused else limit))
        if focused:
            rows = ranked_faq(rows.fetchall(), text, limit)
        for row in rows:
            hit = dict(row)
            hit['record'] = json.loads(hit.pop('payload'))
            if hit['locator'] == '':
                hit['locator'] = 'JSON root (empty pointer)'
            hits.append(hit)
        return hits


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, required=True)
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('build', 'update', 'verify'):
        commands.add_parser(name)
    lookup = commands.add_parser('query')
    lookup.add_argument('text', nargs='?', default='')
    for field in FILTERS:
        lookup.add_argument('--' + field)
    lookup.add_argument('--limit', type=int, default=10)
    args = parser.parse_args()
    try:
        if args.command == 'query':
            result = query(args.data, args.text, limit=args.limit,
                           **{k: vars(args)[k] for k in FILTERS if vars(args)[k] is not None})
        else:
            result = (verify if args.command == 'verify' else build)(args.data)
        print(json.dumps(result, ensure_ascii=False))
    except (OSError, sqlite3.Error, ValueError, KeyError, IndexError, TypeError) as exc:
        parser.exit(1, f'{args.command}: {exc}\n')


if __name__ == '__main__':
    main()
