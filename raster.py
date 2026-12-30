"""Explicit offline OCR step. Only local, pinned inputs; no model service."""
import argparse
import io
import json
import subprocess
import tempfile
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageOps
import tesserocr as tess

from corpus import digest, require
from fetch import pins, raster_pins


@lru_cache(maxsize=2)
def sheet(path):
    with Image.open(path) as image:
        return image.copy()


def recognize(api, image):
    gray = ImageOps.autocontrast(ImageOps.grayscale(image), cutoff=2)
    if gray.width < 520:
        gray = gray.resize((520, int(gray.height * 520 / gray.width)))
    api.ClearAdaptiveClassifier()
    api.SetImage(gray)
    return dict(text=api.GetUTF8Text(), confidence=api.MeanTextConf())


def batch(job):
    raw, items = job
    with tess.PyTessBaseAPI(path=str(raw), lang='eng', oem=tess.OEM.TESSERACT_ONLY, psm=tess.PSM.AUTO) as api:
        results = []
        for item in items:
            image = sheet(raw / item['source_id'])
            nx, ny = item['grid']
            row, col = divmod(item['position'], nx)
            w, h = image.size
            face = image.crop((col*w//nx, row*h//ny, (col+1)*w//nx, (row+1)*h//ny))
            results.append(dict(item, **recognize(api, face)))
        return results


def scan(raw):
    with tess.PyTessBaseAPI(path=str(raw), lang='eng', oem=tess.OEM.TESSERACT_ONLY, psm=tess.PSM.AUTO) as api:
        for page in range(1, 5):
            data = subprocess.check_output(['pdftoppm', '-png', '-singlefile', '-f', str(page), '-l', str(page),
                                            '-scale-to', '2100', str(raw / 'codex45.pdf')], timeout=90)
            image = Image.open(io.BytesIO(data))
            angles = [90, 270] if page in (2, 4) else [0]
            best = max((dict(rotation=a, **recognize(api, image.rotate(a, expand=True))) for a in angles),
                       key=lambda result: result['confidence'])
            yield dict(source_id='codex45.pdf', locator=f'PDF p.{page}', **best)


def generate(root):
    raw = root / 'raw'
    for pin in raster_pins() + [s for s in pins() if s['source_id'] == 'codex45.pdf']:
        require(digest(raw / pin['source_id']) == pin['sha256'], pin['source_id'])
    faces = json.loads(Path(__file__).with_name('locators.json').read_text('utf8'))['faces']
    with ProcessPoolExecutor(max_workers=3) as pool:
        results = [face for group in pool.map(batch, ((raw, faces[i:i+24]) for i in range(0, len(faces), 24))) for face in group]
    results.extend(scan(raw))
    with tempfile.NamedTemporaryFile('w', dir=root, encoding='utf8', delete=False) as out:
        json.dump(results, out)
    Path(out.name).replace(root / 'ocr.json')
    print('OCR records:', len(results))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', required=True, type=Path)
    generate(parser.parse_args().data)
