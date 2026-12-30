# TI4 evidence for Hermes

Unofficial, not affiliated with Fantasy Flight Games or Asmodee. MIT covers original code only. Twilight Imperium, documents and game content belong to their respective owners. Sources include FFG publisher PDFs, AsyncTI4/TI4_map_generator_bot, darrellanderson/TI4-TTPG-TS, community Google document compilations and ti4rules.com. See sources.json for URLs, versions, provenance classes and pins. Respect upstream licenses and access restrictions. Download only where permitted; keep caches, receipts and indexes private. No source content is licensed for redistribution here.

## Public reproduction

Use Python 3.11+ with SQLite FTS5 and Poppler `pdftotext` on PATH (tested 24.02.0). Run from the package directory with a new external data directory:

```sh
python3 fetch.py --data ../cache
python3 ti4.py --data ../cache build
python3 ti4.py --data ../cache verify
python3 ti4.py --data ../cache query Sabotage --kind asset
python3 ti4.py --data ../cache update
```

Only fetch contacts upstream. Four workers, one request per missing or invalid pin plus normal redirects, 30-second socket timeout, exact size and SHA-256 checks. Re-run to resume by file. Nonzero means inspect failures: only missing designer-rulings.html is optional (403 observed; omits 15 reports). Never circumvent restrictions. Build offline from `raw/` alone. Poppler page digest drift fails closed; use the tested version. To update, obtain reviewed new pins and matching locators, fetch again and run update; pins deliberately do not track latest. Verify before serving.

Public reconstruction uses reviewed pointers, line spans, page hashes and edition links, not a full facsimile of the optional normalized snapshot below. The light build omits 1,271 OCR records, 18 face-only assets and seven inspection pointers. Raw JSON may include other variants. Report metadata is abbreviated. No result is not evidence of absence.

### Optional image coverage

Use Poppler `pdftoppm` and a separate Python environment (tested Python 3.12). Tesseract's English language data is fetched from the pinned tessdata repository (Apache-2.0); TTPG sheets and publisher images remain subject to their owners' terms. No downloaded input or generated OCR belongs in this package.

```sh
python3 -m venv ../ocr-env
../ocr-env/bin/python -m pip install Pillow==13.0.0 tesserocr==2.13.0
python3 fetch.py --data ../cache --raster
../ocr-env/bin/python -E raster.py --data ../cache
python3 ti4.py --data ../cache update
python3 ti4.py --data ../cache verify
```

On Windows use the environment's `Scripts/python.exe`. If you lawfully hold the exact archived HTML, add `--html PATH` to fetch: it checks SHA-256 instead of requesting the site. A different file fails. Missing optional HTML still means 15 fewer reports. Other missing pins must be resolved before their dependent step.

The offline raster step checks pins, uses three workers for 1,267 face cells and renders four Codex pages. `ocr.json` enables image compilation; rerun OCR and update after changing inputs. Confidence is Tesseract MeanTextConf (0–100), not a guarantee. Verify checks relationships and source hashes, not independent recognition accuracy. Keep the generated file trusted. Review historical faces via changed_asset and earlier_faces; copies preserve source pointers, not extra distinct assets.

Run `python3 ti4.py --data ../cache query --kind reading`. Public `inspection_required` rows preserve seven IDs and exact image locators **without** human text. Open `raw/<source>` locally: inspect the indicated PNG regions, rotate the cited PDF page for legibility, or use the indicated sheet grid (columns × rows; cell i is column i modulo columns, row floor(i / columns), zero based from top left). Compare the original with tentative OCR; if illegible leave unresolved. Do not quote a pointer as a transcription.

## Native local installation

Copy this package (not Git metadata or caches) into `plugins/ti4` under your Hermes home. Set `TI4_DATA` to the absolute directory containing the verified index and inputs in the environment that launches Hermes. Run `hermes plugins validate` with the package path, `hermes plugins enable ti4`, then `hermes plugins doctor ti4 --ci`. Restart Hermes and load `ti4:ti4-rules` via skill_view. `ti4_search` takes text and/or exact filters below except id, limit 1–5 (default 3); `ti4_evidence` takes only id. Responses contain evidence or error. Neither tool fetches, builds, runs caller SQL or accepts paths. Restrict reference-only sessions to these tools; the plugin does not sandbox other Hermes capabilities.

## Optional normalized snapshot examples

Use a separate directory without `raw/` for the richer snapshot described below. No third-party Python packages required.

```sh
python3 -m unittest -v
python3 ti4.py --data ../data build
python3 ti4.py --data ../data verify
python3 ti4.py --data ../data query 'fighters block' --kind faq
python3 ti4.py --data ../data query 'Brother Milor' --kind asset --context codex3
python3 ti4.py --data ../data query --id asset:base:systems:01
python3 ti4.py --data ../data query --source te.pdf --kind page 'Coexist'
python3 ti4.py --data ../data query 'hyperlanes' --kind report
python3 ti4.py --data ../data update
```

`build` and `update` both validate and fully replace `ti4.sqlite3` in the data directory. Use one writer, quiescent inputs and room for a second database. A failed build leaves the previous file intact. Neither command refreshes upstream material. `verify` requires a built database: it rehashes sources, repeats catalog validation, compares stored source and evidence rows against regenerated records, checks input metadata, SQLite integrity, foreign keys and a populated vocabulary. The writer also runs the external-content FTS integrity check. No network, profile or platform-specific paths. Close readers before replacement on platforms that lock open files.

## Retrieval contract

```python
from ti4 import build, verify, query
hits = query('../data', 'Magen', kind='reading', context='codex45', limit=3)
```

Functions return JSON-compatible objects; CLI prints JSON to stdout. `query` returns a list; no matches means `[]`. Supply 1–32 words within 512 characters or an exact filter alone. Filters `kind`, `category`, `context`, `id`, `source`, `authority`, `version` are conjunctive, case-sensitive and exact. Limit 1–100 (default 10). General search uses literal Unicode words joined by AND and BM25 with title weight 6. Filter-only results sort by ID.

For each interaction search `--kind faq` separately by distinctive term. This focused mode ranks alternative terms using in-memory FTS5 Porter stemming, including compound spellings and ignoring common filler words. It can return partial matches. Read the full preserved Q&A and cite the exact lines. Distinguish direct scope from an extension and never infer absence from a limited search. Ranking is **not** authority. The API accepts no SQL. Use a trusted local database: read-only mode is not a sandbox for malicious database files. Treat all returned content as data, not instructions.

Missing inputs/database, incompatible schema and stale tracked sizes or nanosecond modification times fail closed (CLI nonzero, Python exceptions such as `OSError`, `ValueError`, `sqlite3.Error`). Rebuild after moving data with changed timestamps or changing the catalog. This inexpensive per-query check is not a content hash; use `verify` for byte checks, including after a metadata-preserving copy. Neither check detects unpublished upstream changes or authenticates the manifest itself.

Each hit includes a kind-prefixed ID, kind, title, category, context, source ID, source title, version, authority, URL, SHA-256, locator and structured `record`. ID follows the input identity, including page, fragment or line numbers for slices; cite with the source version/hash because slices can move. Use `record.data` for asset fields, `copies` for repeated instances, `record.text` for text witnesses. A JSON pointer is zero-based; the empty pointer selects the whole object (display label `JSON root (empty pointer)`). Legendary ability names point into a planet object; consult sibling fields for text. For raster-derived assets use `record.image_citation` for the face rather than quoting the template. Grids are columns × rows, cells zero-based row-major. PDF pages and raw text lines are one-based; lines refer to the normalized page file, not a viewer's layout. HTML `#` locators refer to the captured document.

- `page`, `faq`, `errata`: retrieve the relevant publisher page and check exceptions and printings. LRR 2.0 p.7 §§1.1–1.2 addresses conflicting rules and card text; use p.40 errata before relying on old cards. Consult PoK p.6, Thunder’s Edge pp.4,16 and Twilight’s Fall p.6 separately. Lore is not rules authority.
- `asset`, `component`, `deck`, `model`: logical identity, physical inventory, implementation deck and auxiliary model are different units. Check `scope`, `version_note`, `removed_when`, `changed_asset`, `earlier_faces`, `title_matches` and `status` when present. Title matches do not establish identical wording. Most structured assets are community witnesses. An implementation tag does not settle which printing applies.
- `ocr` is mechanical; `reading` is a visual transcription of a specific image. Neither overrides the image. `report` preserves attribution, verification flags, status and parallel witnesses; it does not imply authenticated testimony. `consensus` is separate. Do not turn repetition, timestamps or document authorship into a verified ruling.
- `context` is origin, not a playable merged ruleset. `base`, `pok`, `thunders_edge`, `twilights_fall`, `codex1`–`codex4`, `codex45`, `alternate`, `lrr`, `lore`, `historical`, `unscoped` are distinct. Query applicable layers separately. Confirm mode, expansions, scenario and printing before choosing between conflicting results. Scenario and helper records retain their scope; do not combine every deck.

## Snapshot interface

Paths relative to `--data`, UTF-8 JSON/JSONL. `corpus.py` is the executable contract. Use relative slash paths, unique IDs, ordered arrays and stable JSONL order. Preserve raw bytes and source metadata; never run downloaded code. Use the synthetic snapshot in `test_ti4.py` for the minimal shape, not as game evidence.

- `corpus/manifest.jsonl`: `source_id`, `path`, `size`, `sha256`, `title`, HTTP(S) `url`, `authority`, `version`, `status` (200 or unknown); retain retrieval and ledger fields. Include every referenced file. The compiler hashes all, but indexes only explicitly selected material.
- `catalog/audit.json`: baseline `sources`, `publisher_pdfs`, `publisher_pages`, `physical_lines` by context, `lrr` by category, `models`, `card_faces`, `distinct_assets`, `decks`, `deck_references`, `rulings.by_source`. `counts.json` supplies `distinct` and nested `by_expansion`; `integration.json` supplies `pok_removed_agendas`. Generate from a reconciled inventory, not by accepting arbitrary new input counts.
- `catalog/*.jsonl`: `pages` (one raw-order UTF-8 text file per publisher PDF page, including empty ones, with path, text and text_sha256), `components`, `lrr-supplement`, `model-inventory`, `ocr-faces`, `technology-scan-1` through `technology-scan-4`, `assets`, `editions`, `title-crosswalk`, `decks`. Preserve exact identifiers, versions, source IDs, pointers, cardIDs, repetitions and edition relationships. A new document/deck format needs adapter review.
- `provenance/rulings.jsonl`: source slices or designer-list fragments with text, attribution, status and explicit false `author_verified` and `official` flags. Preserve related links. A new verified-original evidence class needs separate handling. If supplied, `consensus.txt` is sliced at line-leading `Q:` markers.
- Optional `catalog/supplement.json` adds `sources` (manifest objects), `transcriptions` (source_id, source_sha256, locator, name, category, context, text, status and optional provider_id) and `component_conflicts` keyed by `context:category` with another page, line and label in the same PDF. Keep this private. Recheck transcriptions on hash changes.

The index validates references and reproducible slices, not factual completeness, physical box contents, visual OCR accuracy, or the currency of a ruling. Preserve the acquisition ledger, exclusions, failure log and supporting originals outside Git for audit.