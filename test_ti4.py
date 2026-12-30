import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import ti4
from corpus import pointer


def fixture(root):
    def put(path, data):
        dest = root / path
        dest.parent.mkdir(exist_ok=True)
        dest.write_bytes(data.encode())

    def rows(name, *data):
        put(name + '.jsonl', ''.join(json.dumps(row) + '\n' for row in data))

    def source(key, body, authority):
        put('corpus/' + key, body)
        return dict(source_id=key, path='corpus/' + key, title=key, version='test edition',
                    url='https://example.org/' + key, authority=authority, size=len(body.encode()),
                    sha256=hashlib.sha256(body.encode()).hexdigest(), status=200)

    data = {'name': 'Glass Ship', 'aliases': ['Silversail']}
    rows('corpus/manifest', source('ship.json', json.dumps(data), 'community'),
         source('book.pdf', 'synthetic source', 'publisher'), source('history.txt', 'Glass ship sank', 'collection'))
    put('catalog/audit.json', json.dumps(dict(sources=3, publisher_pages=4, publisher_pdfs=1,
        lrr={'errata': 1}, physical_lines={}, models=0, card_faces=0, distinct_assets=1,
        decks=0, deck_references=0, rulings={'by_source': {'history.txt': 1}})))
    put('catalog/counts.json', json.dumps(dict(distinct=1, by_expansion={'base': {'units': 1}})))
    put('catalog/integration.json', '{"pok_removed_agendas":[]}')
    rows('catalog/assets', dict(asset_id='base:units:ship', name=data['name'], data=data,
         category='units', expansion='base', source_id='ship.json', version='test edition', locator=''))
    for name in ('components', 'decks', 'editions', 'title-crosswalk', 'model-inventory', 'ocr-faces'):
        rows('catalog/' + name)
    pages = []
    for i in range(1, 5):
        text = f'Page {i}\nGlass ship floats.'
        path = f'catalog/{i}.txt'
        put(path, text)
        page = dict(source_id='book.pdf', locator=f'PDF p.{i}', text=text)
        rows(f'catalog/technology-scan-{i}', page)
        pages.append(dict(page, page=i, path=path, text_sha256=hashlib.sha256(text.encode()).hexdigest()))
    rows('catalog/pages', *pages)
    rows('catalog/lrr-supplement', dict(source_id='book.pdf', locator='PDF p.1', lines=[2, 2],
         category='errata', text='Glass ship floats.'))
    rows('provenance/rulings', dict(source_id='history.txt', locator='lines 1-1', ruling_id='old',
         text='Glass ship sank', status='superseded', official=False, author_verified=False, attribution='reported'))


class IndexTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'data #1'
        self.root.mkdir()
        self.db = self.root / 'ti4.sqlite3'
        fixture(self.root)

    def test_distinct_citations_and_aliases(self):
        ti4.build(self.root)
        self.assertEqual(ti4.verify(self.root)['counts']['report'], 1)
        alias, = ti4.query(self.root, 'Silversail', context='base')
        self.assertEqual(alias['id'], 'asset:base:units:ship')
        self.assertEqual(alias['record']['locator'], '')
        report, = ti4.query(self.root, 'glass ship', kind='report')
        self.assertEqual(report['record']['status'], 'superseded')
        self.assertFalse(report['record']['author_verified'])
        rule, = ti4.query(self.root, 'glass ship', authority='publisher', kind='errata')
        self.assertEqual((rule['url'], rule['locator']), ('https://example.org/book.pdf', 'PDF p.1 lines 2-2'))
        self.assertEqual(ti4.query(self.root, 'ship', version='wrong'), [])

    def test_missing_stale_and_failed_replacement(self):
        with self.assertRaises(FileNotFoundError):
            ti4.query(self.root, 'ship')
        self.assertFalse(self.db.exists())
        ti4.build(self.root)
        before = self.db.read_bytes()
        (self.root / 'corpus/ship.json').write_bytes(b'{}')
        with self.assertRaises(ValueError):
            ti4.query(self.root, 'ship')
        with self.assertRaises(ValueError):
            ti4.build(self.root)
        self.assertEqual(self.db.read_bytes(), before)

    def test_invalid_derived_text_cannot_replace_good_index(self):
        ti4.build(self.root)
        original = self.db.read_bytes()
        path = self.root / 'catalog/lrr-supplement.jsonl'
        path.write_text(path.read_text().replace('floats', 'sinks'))
        with self.assertRaises(ValueError):
            ti4.build(self.root)
        self.assertEqual(self.db.read_bytes(), original)

    def test_query_is_read_only_and_literal(self):
        ti4.build(self.root)
        with ti4.reader(self.root) as db, self.assertRaises(sqlite3.OperationalError):
            db.execute('DELETE FROM evidence')
        self.assertEqual(ti4.query(self.root, 'Glass OR missing'), [])
        self.assertEqual(ti4.query(self.root, kind="asset' OR 1=1 --"), [])
        for limit in (0, -1, 101):
            with self.assertRaises(ValueError):
                ti4.query(self.root, 'glass', limit=limit)

    def test_pointer_boundaries(self):
        data = {'a/b': [{'~': 'needle'}]}
        self.assertEqual(pointer(data, '/a~1b/0/~0'), 'needle')
        with self.assertRaises(ValueError):
            pointer(data, '/a~1b/-1')
