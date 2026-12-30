"""Rehydrate citations from reviewed locators, never from saved evidence bodies."""
import hashlib
import html
import json
import re
import subprocess
from functools import lru_cache
from pathlib import Path

if __package__:
    from .corpus import GROUPS, Snapshot, digest, edition, lines, require
    from .fetch import pins, raster_pins
else:
    from corpus import GROUPS, Snapshot, digest, edition, lines, require
    from fetch import pins, raster_pins


class Raw(Snapshot):
    def __init__(self, root):
        self.root = Path(root).resolve(strict=True)
        self.inputs = {}
        self.sources = {}
        self.heavy = (self.root / 'ocr.json').is_file()
        if not self.heavy:
            import warnings
            warnings.warn('No ocr.json: omitting OCR, face-only assets and inspection pointers')
        for source in pins() + (raster_pins() if self.heavy else []):
            key = source['source_id']
            path = 'raw/' + key
            if key == 'designer-rulings.html' and not (self.root / path).exists():
                import warnings
                warnings.warn('designer-rulings.html unavailable; omitting HTML-only reports')
                continue
            require(digest(self.file(path)) == source['sha256'], key)
            self.sources[key] = dict(source, path=path, title=key)
        self.tree = lru_cache(maxsize=64)(lambda key: json.loads(self.raw(key)))
        self.plan = json.loads(Path(__file__).with_name('locators.json').read_text('utf8'))

    def records(self):
        pages = {}
        for row in self.plan['pages']:
            key, n = row['source_id'], row['page']
            if key not in pages:
                path = self.file(self.sources[key]['path'])
                pages[key] = subprocess.check_output(['pdftotext', '-raw', '-enc', 'UTF-8', str(path), '-'], timeout=90).decode().split('\f')
            text = pages[key][n-1]
            require(hashlib.sha256(text.encode()).hexdigest() == row['text_sha256'], (key, n, 'Poppler extraction changed'))
            yield 'page', f'{key}:{n}', edition(key), dict(row, locator=f'PDF p.{n}', text=text)

        def page(row):
            return pages[row['source_id']][int(row['locator'].split()[1][2:])-1]

        for row in self.plan['lrr-supplement']:
            start, end = row['lines']
            loc = f"{row['locator']} lines {start}-{end}"
            yield row['category'], loc, 'lrr', dict(row, locator=loc, text=lines(page(row), start, end))
        for row in self.plan['components']:
            n = row['raw_line']
            result = dict(row, locator=f"{row['locator']} line {n}", text=lines(page(row), n, n))
            if row['expansion'] == 'thunders_edge' and row['category'] == 'galvanize':
                result['conflicting_text'] = lines(pages['te.pdf'][5], 23, 23)
                result['locator'] += '; PDF p.6 line 23'
            yield 'component', row['expansion'] + ':' + row['category'], row['expansion'], result
        models = {}
        for row in self.plan['model-inventory']:
            pid = self.resolve(row)
            group = row['source_group']
            template = self.tree(row['source_id'])
            name = template.get('CardNames', {}).get(row['locator'].split('/')[-1]) or template.get('Name') or pid
            models[pid] = dict(row, provider_id=pid, name=name)
            yield 'model', pid, GROUPS.get(group, group.replace('-', '_')), models[pid]
        faces = {}
        if self.heavy:
            scans = self.load('ocr.json')
            expected = self.plan['faces']
            require(len(scans) == len(expected) + 4, 'OCR count')
            for i, scan in enumerate(scans):
                require(isinstance(scan['text'], str) and 0 <= scan['confidence'] <= 100, 'OCR fields')
                scan['status'] = 'Mechanical OCR; verify original image before quoting'
                if i >= len(expected):
                    loc = f'PDF p.{i-len(expected)+1}'
                    require((scan['source_id'], scan['locator']) == ('codex45.pdf', loc), loc)
                    yield 'ocr', 'technology:' + loc, 'codex45', scan
                    continue
                require(expected[i].items() <= scan.items(), i)
                pid = scan['provider_id']
                model = models[pid]
                grid, pos = scan['grid'], scan['position']
                require(scan['source_id'] in self.sources and 0 <= pos < grid[0]*grid[1], pid)
                scan.update(locator=f'front grid {grid} zero-based cell {pos}', name=model['name'], category=model['category'])
                faces[pid] = scan
                group = model['source_group']
                yield 'ocr', pid, GROUPS.get(group, group.replace('-', '_')), scan
            for item in self.plan['inspection']:
                key, loc = item['source_id'], item['locator']
                if 'provider_id' in item:
                    face = faces[item['provider_id']]
                    require((key, loc) == (face['source_id'], face['locator']), loc)
                yield 'reading', key + ':' + loc, item['context'], dict(
                    item, status='Inspection pointer only; no human reading. Open original and verify locally.',
                    inspection_required=True)
        for row in self.plan['assets']:
            key = row['source_id']
            if key.endswith('.json'):
                value = self.resolve(row)
                if row['category'] == 'legendary_abilities':
                    value = self.tree(key)
                elif row['category'] in ('tf_genomes', 'tf_paradigms'):
                    value = {field: value.get('tf' + field[0].upper() + field[1:]) or value.get(field)
                             for field in ('name', 'title', 'abilityWindow', 'abilityText')} | {'origin': value['id']}
                    row = dict(row, version_note='Derived from mode overrides and shared fields; verify face')
                name = value.get('name') if isinstance(value, dict) else None
                result = dict(row, name=name or row['asset_id'], data=value)
            elif key.endswith('.jpg'):
                if not self.heavy:
                    continue
                face = faces[row['provider_id']]
                require((key, row['locator']) == (face['source_id'], face['locator']), key)
                result = dict(row, data=face, name=face['name'], image_locator=face['locator'])
            else:
                body = page(row) if key.endswith('.pdf') else self.raw(key)
                spans = row['locator'].split('lines ')[1].split(',')
                result = dict(row, text='\n'.join(lines(body, *map(int, span.split('–'))) for span in spans))
            for copy in row.get('copies', []):
                obj = self.resolve(copy)
                require(obj.get('alias', obj.get('id')) == copy['source_alias'], copy['locator'])
            yield 'asset', row['asset_id'], row['expansion'], result
        for row in self.plan['decks']:
            deck = self.resolve(row)
            require(deck['alias'] == row['deck'], row['deck'])
            context = row['source_id'][11:-5].replace('base_game', 'base').replace('thundersedge', 'thunders_edge')
            yield 'deck', row['deck'], context, dict(row, cardIDs=deck['cardIDs'])
        fragments = {key: html.unescape(re.sub('<[^>]+>', '', q + '\n' + a))
                     for key, q, a in re.findall('id="([^"]+)"><div class="q">(.*?)</div><div class="a">(.*?)</div>',
                                                  self.raw('designer-rulings.html') if 'designer-rulings.html' in self.sources else '', re.S)}
        for row in self.plan['rulings']:
            key, loc = row['source_id'], row['locator']
            if key not in self.sources:
                continue
            text = fragments[loc[1:]] if loc.startswith('#') else lines(self.raw(key), *map(int, loc[6:].split('-')))
            context = {'early.txt': 'historical', 'dane.txt': 'pok'}.get(key, 'unscoped')
            yield 'report', row['ruling_id'], context, dict(row, text=text, official=False, author_verified=False)
        body = self.raw('consensus.txt')
        starts = [i for i, line in enumerate(body.splitlines(), 1) if line.startswith('Q:')]
        for start, stop in zip(starts, starts[1:] + [len(body.splitlines())+1]):
            yield 'consensus', str(start), 'unscoped', dict(source_id='consensus.txt', locator=f'lines {start}-{stop-1}',
                                                           text=lines(body, start, stop-1), status='unofficial consensus')
