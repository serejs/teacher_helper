"""
ChromaDB health check.

Usage:
    python scripts/test_chroma.py
    python scripts/test_chroma.py --fb2 <fb2_path>
"""

import os
import sys
import argparse
import json
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from chroma import get_collection
from chroma_helpers import upsert_docs, upsert_fb2, delete_docs

DEFAULT_FB2 = 'lorem-ipsum.fb2'

HOST = os.environ.get('CHROMA_HOST', 'localhost')
PORT = os.environ.get('CHROMA_PORT', '8000')


def check(label, fn, *args):
    try:
        result = fn(*args)
        print(f'  [OK] {label}' + (f': {result}' if result else ''))
        return True
    except Exception as e:
        print(f'  [FAIL] {label}: {e}')
        return False


def test_heartbeat():
    with urllib.request.urlopen(f'http://{HOST}:{PORT}/api/v2/heartbeat', timeout=5) as r:
        data = json.loads(r.read())
        return f"heartbeat={data.get('nanosecond heartbeat', '?')}"


def test_client():
    col = get_collection()
    return f'"{col.name}", docs={col.count()}'


def test_embedding():
    from chromadb.utils.embedding_functions import ONNXMiniLM_L6_V2
    vec = ONNXMiniLM_L6_V2()(['test'])
    assert len(vec[0]) == 384, f'unexpected dim: {len(vec[0])}'
    return f'dim={len(vec[0])}'


def test_upsert_query():
    upsert_docs([{'id': '_test_doc_', 'text': 'test document for health check'}])
    r = get_collection().query(query_texts=['health check'], n_results=1)
    assert r['documents'][0], 'empty query result'
    delete_docs(['_test_doc_'])


def test_fb2(fb2_path):
    from app import parse_fb2_chapters
    chapters = parse_fb2_chapters(fb2_path)
    assert chapters, 'no chapters found'
    source = os.path.basename(fb2_path)
    n = upsert_fb2(fb2_path, source)
    delete_docs([f'{source}_{ch["id"]}' for ch in chapters])
    return f'{n} chapters'


def resolve_fb2(arg):
    if arg:
        return arg
    default = os.path.join(os.path.dirname(__file__), '..', 'src', 'uploads', DEFAULT_FB2)
    return default if os.path.exists(default) else None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--fb2', default=None)
    args = parser.parse_args()

    print()
    results = [
        check('Heartbeat', test_heartbeat),
        check('get_collection()', test_client),
        check('ONNX embedding', test_embedding),
        check('Upsert / query / delete', test_upsert_query),
    ]

    fb2_path = resolve_fb2(args.fb2)
    if fb2_path:
        results.append(check(f'FB2 ({os.path.basename(fb2_path)})', test_fb2, fb2_path))
    else:
        print('  [SKIP] FB2 (specify --fb2 <path>)')

    print(f'\n{sum(results)}/{len(results)} passed\n')
    sys.exit(0 if all(results) else 1)


if __name__ == '__main__':
    main()
