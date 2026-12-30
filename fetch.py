"""Download only the reviewed TI4 inputs. Re-run to resume at file boundaries."""
import argparse
import hashlib
import json
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen


def pins():
    return json.loads(Path(__file__).with_name('sources.json').read_text('utf8'))


def raster_pins():
    return json.loads(Path(__file__).with_name('raster.json').read_text('utf8'))


def fetch(root, raster=False, html=None):
    raw = root / 'raw'
    raw.mkdir(parents=True, exist_ok=True)

    def download(source):
        key = source['source_id']
        dest = raw / key
        expected = source['sha256']
        temp = None
        try:
            if key == 'designer-rulings.html' and html is not None:
                with html.open('rb') as stream:
                    data = stream.read(source['size'] + 1)
                if hashlib.sha256(data).hexdigest() != expected:
                    raise ValueError('operator HTML SHA mismatch')
                with tempfile.NamedTemporaryFile(dir=raw, delete=False) as out:
                    temp = Path(out.name)
                    out.write(data)
                temp.replace(dest)
                (raw / (key + '.receipt')).write_text(json.dumps(dict(origin='operator', sha256=expected)), encoding='utf8')
                return
            if dest.exists():
                with dest.open('rb') as stream:
                    if hashlib.file_digest(stream, 'sha256').hexdigest() == expected:
                        return
            with urlopen(source['url'], timeout=30) as response, tempfile.NamedTemporaryFile(dir=raw, delete=False) as out:
                temp = Path(out.name)
                digest = hashlib.sha256()
                remaining = source['size']
                while chunk := response.read(min(65536, remaining + 1)):
                    remaining -= len(chunk)
                    if remaining < 0:
                        raise ValueError('size changed')
                    digest.update(chunk)
                    out.write(chunk)
                if response.status != 200 or remaining or digest.hexdigest() != expected:
                    raise ValueError('status, length or SHA mismatch')
                receipt = dict(url=response.url, status=response.status, retrieved=datetime.now(timezone.utc).isoformat(), sha256=expected)
            temp.replace(dest)
            (raw / (key + '.receipt')).write_text(json.dumps(receipt), encoding='utf8')
        except (OSError, ValueError) as error:
            print(key, error, flush=True)
            return key
        finally:
            if temp:
                temp.unlink(missing_ok=True)

    with ThreadPoolExecutor(max_workers=4) as pool:
        failures = list(filter(None, pool.map(download, pins() + (raster_pins() if raster else []))))
    print('Unavailable:', len(failures))
    return bool(failures)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--raster', action='store_true', help='Include pinned face sheets and OCR language data')
    parser.add_argument('--html', type=Path, help='Use a lawful local copy of designer-rulings.html instead of requesting it')
    args = parser.parse_args()
    raise SystemExit(fetch(args.data, args.raster, args.html))
