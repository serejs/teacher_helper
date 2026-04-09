"""
Health check script for the Flask + ChromaDB integration.

Usage:
    # Start ChromaDB in Docker:
    docker compose up chromadb -d

    # Run the script:
    CHROMA_HOST=localhost CHROMA_PORT=8000 CHROMA_COLLECTION=teacher_helper python scripts/test_chroma.py

    # Or specify an FB2 file to test indexing:
    python scripts/test_chroma.py --fb2 <fb2_path>
"""

import os
import sys
import argparse

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

PASS = 'PASS'
FAIL = 'FAIL'

DEFAULT_FB2 = 'lorem-ipsum.fb2'

def check(label, fn):
    try:
        result = fn()
        print(f'  [{PASS}] {label}' + (f': {result}' if result else ''))
        return True
    except Exception as e:
        print(f'  [{FAIL}] {label}: {e}')
        return False


def main():
    parser = argparse.ArgumentParser(description='Test ChromaDB integration')
    parser.add_argument('--fb2', help='Path to .fb2 file for indexing test', default=None)
    args = parser.parse_args()

    results = []
    print('\n=== Teacher Helper — ChromaDB Integration Test ===\n')

    # 1. Heartbeat via REST
    import urllib.request
    import json

    host = os.environ.get('CHROMA_HOST', 'localhost')
    port = os.environ.get('CHROMA_PORT', '8000')
    base_url = f'http://{host}:{port}'

    def test_heartbeat():
        with urllib.request.urlopen(f'{base_url}/api/v2/heartbeat', timeout=5) as r:
            data = json.loads(r.read())
            return f"heartbeat={data.get('nanosecond heartbeat', '?')}"

    results.append(check('ChromaDB heartbeat (REST)', test_heartbeat))

    # 2. Python client connection
    def test_client():
        from chroma import get_collection
        col = get_collection()
        return f'collection="{col.name}", docs={col.count()}'

    results.append(check('Python client get_collection()', test_client))

    # 3. ONNX embedding model
    def test_embedding():
        from chromadb.utils.embedding_functions import ONNXMiniLM_L6_V2
        ef = ONNXMiniLM_L6_V2()
        vec = ef(['test'])
        assert len(vec[0]) == 384, f'unexpected dim: {len(vec[0])}'
        return f'dim={len(vec[0])}'

    results.append(check('ONNX embedding model (all-MiniLM-L6-v2)', test_embedding))

    # 4. Upsert and query
    def test_upsert_query():
        from chroma import get_collection
        col = get_collection()
        col.upsert(ids=['_test_doc_'], documents=['test document for health check'])
        results_q = col.query(query_texts=['health check'], n_results=1)
        assert results_q['documents'][0], 'empty query result'
        col.delete(ids=['_test_doc_'])
        return 'upsert → query → delete OK'

    results.append(check('Upsert / query / delete', test_upsert_query))

    # 5. FB2 parsing and indexing (optional)
    fb2_path = args.fb2
    if not fb2_path:
        default = os.path.join(os.path.dirname(__file__), '..', 'src', 'uploads', DEFAULT_FB2)
        if os.path.exists(default):
            fb2_path = default

    if fb2_path:
        def test_fb2():
            from app import parse_fb2_chapters, get_fb2_chapter_content
            from chroma import get_collection
            chapters = parse_fb2_chapters(fb2_path)
            assert chapters, 'no chapters found'
            content = get_fb2_chapter_content(fb2_path, chapters[0]['id'])
            assert len(content) > 50, 'chapter content too short'
            col = get_collection()
            col.upsert(
                ids=[f'_test_chapter_{chapters[0]["id"]}_'],
                documents=[content],
                metadatas=[{'title': chapters[0]['title'], 'source': os.path.basename(fb2_path)}]
            )
            col.delete(ids=[f'_test_chapter_{chapters[0]["id"]}_'])
            return f'{len(chapters)} chapter(s) parsed, indexed and cleaned up'

        results.append(check(f'FB2 parsing + indexing ({os.path.basename(fb2_path)})', test_fb2))
    else:
        print(f'  [SKIP] FB2 test (file not found, specify --fb2 <path>)')

    # Summary
    passed = sum(results)
    total = len(results)

    print(f'\n{"=" * 50}')
    print(f'  Result: {passed}/{total} — SOME CHECKS PASSED')
    print('=' * 50 + '\n')

    sys.exit(0 if passed == total else 1)


if __name__ == '__main__':
    main()
