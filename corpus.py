"""Offline adapter for a TI4 acquisition snapshot. No acquisition code is imported."""
import hashlib
import html
import json
import re
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit


def require(ok, detail):
    if not ok:
        raise ValueError(f'invalid corpus: {detail}')


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def pointer(value, path):
    require(not path or path.startswith('/'), path)
    for key in path.split('/')[1:]:
        key = key.replace('~1', '/').replace('~0', '~')
        if isinstance(value, list):
            require(bool(re.fullmatch('0|[1-9][0-9]*', key)), path)
            key = int(key)
        value = value[key]
    return value


def lines(text, first, last):
    parts = text.splitlines()
    require(1 <= first <= last <= len(parts), (first, last))
    return '\n'.join(parts[first-1:last]).strip()


def edition(doc):
    stem = Path(doc).stem
    if stem.startswith('cards'):
        return 'codex' + stem[5:]
    return {'te': 'thunders_edge', 'tf': 'twilights_fall', 'lrr': 'lrr',
            'guide': 'lore', 'alt': 'alternate'}.get(stem, stem)


GROUPS = {'codex.ordinian': 'codex1', 'codex.affinity': 'codex2',
          'codex.vigil': 'codex3', 'codex.liberation': 'codex4'}
DECK_TYPES = {'agenda': 'agendas', 'action_card': 'action_cards', 'explore': 'explores',
              'public_stage_1_objective': 'public_objectives', 'public_stage_2_objective': 'public_objectives',
              'relic': 'relics', 'technology': 'technologies', 'secret_objective': 'secret_objectives'}
MODE_DECKS = {'tf_genome': 'tf_genomes', 'tf_paradigm': 'tf_paradigms', 'tf_units': 'splice_units',
              'tf_action_deck': 'tf_action_cards', 'techs_tf': 'splice_abilities',
              'agendas_twilights_fall': 'edicts'}
SUPPLEMENT = 'catalog/supplement.json'


class Snapshot:
    def __init__(self, root):
        self.root = Path(root).resolve(strict=True)
        self.inputs = {}
        self.audit = self.load('catalog/audit.json')
        manifest = self.rows('corpus/manifest')
        self.sources = {s['source_id']: s for s in manifest}
        require(len(self.sources) == len(manifest) == self.audit['sources'], 'manifest count')
        self.transcriptions = []
        self.conflicts = {}
        if (self.root / SUPPLEMENT).exists():
            supplement = self.load(SUPPLEMENT)
            self.transcriptions = supplement['transcriptions']
            self.conflicts = supplement.get('component_conflicts', {})
            for source in supplement['sources']:
                require(source['source_id'] not in self.sources, source['source_id'])
                self.sources[source['source_id']] = source
        for key, s in self.sources.items():
            url = urlsplit(s['url'])
            require(key and s['authority'] and s['version'] and url.scheme in ('http', 'https')
                    and url.hostname and s.get('status') in (200, None), key)
            path = self.file(s['path'])
            require(path.stat().st_size == s['size'] and digest(path) == s['sha256'], key)
        self.tree = lru_cache(maxsize=64)(lambda key: json.loads(self.raw(key)))

    def file(self, name):
        path = (self.root / name).resolve(strict=True)
        require(path.is_relative_to(self.root), name)
        stat = path.stat()
        self.inputs[name] = (stat.st_size, stat.st_mtime_ns)
        return path

    def load(self, name):
        return json.loads(self.file(name).read_text('utf-8'))

    def rows(self, name):
        if '/' not in name:
            name = 'catalog/' + name
        with self.file(name + '.jsonl').open(encoding='utf-8') as stream:
            return [json.loads(line) for line in stream]

    def raw(self, key):
        return self.file(self.sources[key]['path']).read_text('utf-8-sig')

    def resolve(self, row):
        return pointer(self.tree(row['source_id']), row['locator'])

    def records(self):
        audit = self.audit
        pages = {}
        for r in self.rows('pages'):
            key, loc = r['source_id'], r['locator']
            require(loc == f"PDF p.{r['page']}" and (key, loc) not in pages, loc)
            text = self.file(r['path']).read_bytes()
            require(text.decode() == r['text'] and hashlib.sha256(text).hexdigest() == r['text_sha256'], r['path'])
            pages[key, loc] = r['text']
            yield 'page', f"{key}:{r['page']}", edition(key), r
        pdfs = {k for k, s in self.sources.items() if k.endswith('.pdf') and s['authority'] == 'publisher'}
        require(len(pages) == audit['publisher_pages'] and len(pdfs) == audit['publisher_pdfs']
                and pdfs == {k for k, _ in pages}, 'PDF coverage')
        for key in pdfs:
            for i in range(1, 1 + sum(k == key for k, _ in pages)):
                require((key, f'PDF p.{i}') in pages, key)

        supplements = self.rows('lrr-supplement')
        require(Counter(r['category'] for r in supplements) == audit['lrr'], 'LRR coverage')
        for r in supplements:
            start, end = r['lines']
            require(lines(pages[r['source_id'], r['locator']], start, end) == r['text'], r['lines'])
            r['locator'] += f' lines {start}-{end}'
            yield r['category'], r['locator'], 'lrr', r
        components = self.rows('components')
        require(Counter(r['expansion'] for r in components) == audit['physical_lines'], 'inventory')
        for r in components:
            n = r['raw_line']
            require(r['expected'] == r['observed'] and r['printed_label'] in
                    lines(pages[r['source_id'], r['locator']], n, n), r['category'])
            r['locator'] += f' line {n}'
            component = r['expansion'] + ':' + r['category']
            if component in self.conflicts:
                conflict = self.conflicts[component]
                loc, line = f"PDF p.{conflict['page']}", conflict['line']
                excerpt = lines(pages[r['source_id'], loc], line, line)
                require(conflict['label'] in excerpt, component)
                r['conflicting_text'] = excerpt
                r['status'] = 'inventory matches model; conflicting setup quantity unresolved'
                r['locator'] += f'; {loc} line {line}'
            yield 'component', component, r['expansion'], r

        inventory = self.rows('model-inventory')
        models = {r['provider_id']: r for r in inventory}
        require(len(models) == len(inventory) == audit['models'], 'model IDs')
        faces = self.rows('ocr-faces')
        require(len(faces) == audit['card_faces'], 'face count')
        ocr = {r['provider_id']: r for r in faces}
        require(len(ocr) == len(faces) and ocr.keys() <= models.keys(), 'face IDs')
        for pid, r in models.items():
            require(self.resolve(r) == pid, pid)
            group = GROUPS.get(r['source_group'], r['source_group'].replace('-', '_'))
            yield 'model', pid, group, r
            if pid in ocr:
                face = ocr[pid]
                grid, pos = r['grid'], r['position']
                require((face['source_id'], face['position'], face['grid']) == (r['front'], pos, grid)
                        and 0 <= pos < grid[0]*grid[1] and face['text'].strip(), pid)
                face.update(locator=f'front grid {grid} zero-based cell {pos}', name=r['name'], category=r['category'])
                yield 'ocr', pid, group, face
        for i in range(1, 5):
            scan, = self.rows(f'technology-scan-{i}')
            require((scan['source_id'], scan['locator']) in pages, scan['locator'])
            yield 'ocr', 'technology:' + scan['locator'], 'codex45', scan

        assets = self.rows('assets')
        by_id = {a['asset_id']: a for a in assets}
        counts = self.load('catalog/counts.json')
        require(len(by_id) == len(assets) == counts['distinct'] == audit['distinct_assets'], 'asset IDs')
        require(Counter((a['expansion'], a['category']) for a in assets) ==
                {(e, c): n for e, cats in counts['by_expansion'].items() for c, n in cats.items()}, 'asset coverage')
        for link in self.rows('editions'):
            before, after = by_id[link['original_asset']], by_id[link['changed_asset']]
            require(before['changed_asset'] == after['asset_id'] and link['earlier'] in models, link)
            after.setdefault('earlier_faces', []).append(link)
        for link in self.rows('title-crosswalk'):
            require(len(link['model_ids']) == len(link['asset_ids']) == link['count'] and
                    set(link['model_ids']) <= models.keys(), link['search_key'])
            for aid in set(link['asset_ids']):
                by_id[aid].setdefault('title_matches', []).append(link)
        removed = set(self.load('catalog/integration.json')['pok_removed_agendas'])
        require(removed == {k for k, a in by_id.items() if a.get('removed_when')}, 'agenda removals')
        aliases = defaultdict(set)
        for aid, a in by_id.items():
            key, loc = a['source_id'], a['locator']
            if key.endswith('.json'):
                value = self.resolve(a)
                data = a['data']
                if a['category'] in ('tf_genomes', 'tf_paradigms'):
                    require(data['origin'] == value['id'] and all(v in value.values() for v in data.values()), aid)
                elif 'variants' in data:
                    require(all(v in value for v in data['variants']), aid)
                elif isinstance(value, str):
                    if a['category'] == 'legendary_abilities':
                        require(value == a['name'] and data == self.tree(key), aid)
                    else:
                        require(value == a['provider_id'], aid)
                else:
                    require(value == data, aid)
            elif loc.startswith('front grid'):
                face = ocr[a['provider_id']]
                require((key, loc) == (face['source_id'], face['locator']), aid)
            else:
                page, _, ranges = loc.partition('lines ')
                text = pages[key, page.strip()] if page else self.raw(key)
                require(ranges, loc)
                for span in ranges.split(','):
                    excerpt = lines(text, *map(int, span.split('–')))
                    require(excerpt and a['data'].get('text', excerpt).strip() == excerpt, aid)
            if 'confidence' in a['data']:
                face = ocr[a['provider_id']]
                require(all(face[k] == v for k, v in a['data'].items()), aid)
                a['image_locator'] = face['locator']
            aliases[a['category']].add(a.get('source_alias') or aid.split(':', 2)[2])
            for copy in a.get('copies', []):
                item = self.resolve(copy)
                require(item.get('alias', item.get('id')) == copy['source_alias'], aid)
                aliases[a['category']].add(copy['source_alias'])
            yield 'asset', aid, a['expansion'], a
        abilities = {ability for a in assets if a['category'] in ('factions', 'alternate_faction_sheets')
                     for faction in a['data'].get('variants', [a['data']]) for ability in faction['abilities']}
        require(abilities == aliases['abilities'], 'faction abilities')
        for r in self.transcriptions:
            key, loc = r['source_id'], r['locator']
            require(r['source_sha256'] == self.sources[key]['sha256'] and loc and r['text'], key)
            if key.endswith('.pdf'):
                require((key, loc) in pages, loc)
            if 'provider_id' in r:
                face = ocr[r['provider_id']]
                require((key, loc) == (face['source_id'], face['locator']), loc)
            yield 'reading', key + ':' + loc, r['context'], r
        decks = self.rows('decks')
        require(len(decks) == audit['decks'] and sum(r['count'] for r in decks) == audit['deck_references'], 'decks')
        for r in decks:
            deck = self.resolve(r)
            ids = r['cardIDs']
            category = MODE_DECKS.get(r['deck']) or DECK_TYPES[r['type']]
            missing = set(ids) - aliases[category]
            require(deck['alias'] == r['deck'] and deck['cardIDs'] == ids and len(ids) == r['count']
                    and len(set(ids)) == r['distinct_ids'] and not missing, (r['deck'], missing))
            yield 'deck', r['deck'], r['source_id'][11:-5].replace('base_game','base').replace('thundersedge','thunders_edge'), r

        reports = self.rows('provenance/rulings')
        require(Counter(r['source_id'] for r in reports) == audit['rulings']['by_source'], 'ruling coverage')
        texts = {r['source_id']: self.raw(r['source_id']) for r in reports}
        fragments = {key: html.unescape(re.sub('<[^>]+>', '', question + '\n' + answer))
                     for key, question, answer in re.findall(
                         'id="([^"]+)"><div class="q">(.*?)</div><div class="a">(.*?)</div>',
                         texts.get('designer-rulings.html', ''), re.S)}
        accounted = set()
        for r in reports:
            key, loc = r['source_id'], r['locator']
            require(not r['official'] and not r['author_verified'] and r['attribution'] and r['status'], r['ruling_id'])
            if loc.startswith('#'):
                require(fragments[loc[1:]] == r['text'], loc)
                accounted.add(loc[1:])
            else:
                require(lines(texts[key], *map(int, loc.removeprefix('lines ').split('-'))) == r['text'].strip(), loc)
            for witness in r.get('parallel_witnesses', []):
                fragment = witness['locator'].removeprefix('#')
                require(witness['source_id'] == 'designer-rulings.html' and fragment in fragments, fragment)
                accounted.add(fragment)
            yield 'report', r['ruling_id'], {'early.txt':'historical','dane.txt':'pok'}.get(key,'unscoped'), r
        require(accounted == fragments.keys(), 'unaccounted HTML witnesses')
        if 'consensus.txt' in self.sources:
            text = self.raw('consensus.txt')
            starts = [i for i, line in enumerate(text.splitlines(), 1) if line.startswith('Q:')]
            for start, stop in zip(starts, starts[1:] + [len(text.splitlines())+1]):
                yield 'consensus', str(start), 'unscoped', dict(source_id='consensus.txt',
                    locator=f'lines {start}-{stop-1}', text=lines(text, start, stop-1), status='unofficial consensus')
