#!/usr/bin/env python3
from __future__ import annotations

from pathlib import Path


def main() -> int:
    manifest_ids = {p.stem for p in Path('/root/trim-connectors/manifests').glob('*.json')}
    doc_ids = {p.stem for p in Path('/root/trim-connectors/docs/connectors').glob('*.md')}

    missing_docs = sorted(manifest_ids - doc_ids)
    missing_manifests = sorted(doc_ids - manifest_ids)

    if missing_docs:
        print('MISSING_DOCS')
        for item in missing_docs:
            print(item)
    if missing_manifests:
        print('MISSING_MANIFESTS')
        for item in missing_manifests:
            print(item)
    if missing_docs or missing_manifests:
        return 1
    print('DOCS_COVERAGE_OK')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
