"""
Analysis pipeline test for FB2 files.

Themes are loaded from a JSON file in the format:
    
Usage: python scripts/test_analysis_fb2.py <dir_with_fb2_files> <themes.json>
"""

import os
import sys
import argparse
import glob
import json

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from models import parse_fb2_chapters
from chroma_helpers import upsert_fb2, delete_docs
from analysis import analyze_themes


def load_themes(themes_path: str) -> list[dict]:
    with open(themes_path, encoding='utf-8') as f:
        data = json.load(f)

    if not isinstance(data, list) or not data:
        raise ValueError('Themes file must be a non-empty JSON array')

    for i, t in enumerate(data):
        if 'name' not in t:
            raise ValueError(f'Theme #{i}: missing "name"')
        if 'importance' not in t:
            raise ValueError(f'Theme #{i} ("{t["name"]}"): missing "importance"')
        if 'keywords' not in t or not t['keywords']:
            raise ValueError(f'Theme #{i} ("{t["name"]}"): missing or empty "keywords"')

    return data


def test_file(fb2_path: str, themes_data: list[dict]) -> bool:
    source = os.path.basename(fb2_path)
    print(f'\n{"=" * 60}')
    print(f'File: {source}')

    chapters = parse_fb2_chapters(fb2_path)
    if not chapters:
        print('  [SKIP] No chapters found')
        return True

    print(f'  Chapters found: {len(chapters)}')
    # for ch in chapters:
        # print(f'    [{ch["id"]}] {ch["title"]}')

    try:
        n = upsert_fb2(fb2_path, source)
        print(f'  Indexed chapters: {n}')
    except Exception as e:
        print(f'  [FAIL] upsert_fb2: {e}')
        return False

    print(f'\n  Running analyze_themes with {len(themes_data)} theme(s)...')
    try:
        results = analyze_themes(themes_data)
        for r in results:
            chunks_preview = [
                f'      • {chunk[:80].replace(chr(10), " ")}...'
                for chunk in r['chunks']
            ]
            chunks_str = '\n'.join(chunks_preview) if chunks_preview else '      (no chunks)'
            print(f'  Theme "{r["name"]}" (importance={r["importance"]}, chunks={len(r["chunks"])}):\n{chunks_str}')
    except Exception as e:
        print(f'  [FAIL] analyze_themes: {e}')
        _cleanup(source, chapters)
        return False

    _cleanup(source, chapters)

    print(f'\n  [OK] {source}')
    return True


def _cleanup(source: str, chapters: list[dict]) -> None:
    ids = [f'{source}_{ch["id"]}' for ch in chapters]
    try:
        remaining = delete_docs(ids)
        print(f'  Cleaned up {len(ids)} doc(s), collection now has {remaining}')
    except Exception as e:
        print(f'  [WARN] cleanup failed: {e}')


def main():
    parser = argparse.ArgumentParser(description='Test analysis pipeline on a directory of FB2 files')
    parser.add_argument('directory', help='Directory containing .fb2 files')
    parser.add_argument('themes', help='JSON file with themes (name, importance, keywords)')
    args = parser.parse_args()

    if not os.path.isdir(args.directory):
        print(f'Error: "{args.directory}" is not a directory')
        sys.exit(1)

    try:
        themes_data = load_themes(args.themes)
    except (OSError, ValueError, json.JSONDecodeError) as e:
        print(f'Error loading themes file: {e}')
        sys.exit(1)

    print(f'Themes loaded: {len(themes_data)}')
    for t in themes_data:
        total_importance = sum(x['importance'] for x in themes_data)
        pct = round(t['importance'] / total_importance * 100) if total_importance else 0
        print(f'  • {t["name"]} ({pct}%) — keywords: {", ".join(t["keywords"])}')

    files = sorted(glob.glob(os.path.join(args.directory, '*.fb2')))
    if not files:
        print(f'\nNo .fb2 files found in "{args.directory}"')
        sys.exit(1)

    print(f'\nFound {len(files)} FB2 file(s) in "{args.directory}"')

    results = [test_file(f, themes_data) for f in files]

    passed = sum(results)
    total = len(results)
    print(f'\n{"=" * 60}')
    print(f'Result: {passed}/{total} passed')
    sys.exit(0 if passed == total else 1)


if __name__ == '__main__':
    main()
