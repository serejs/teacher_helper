import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from chroma import get_collection


def upsert_docs(docs: list[dict]) -> int:
    """docs: list of {"id", "text", "meta"} dicts. Returns new total count."""
    col = get_collection()
    metadatas = [d.get("meta") or None for d in docs]
    col.upsert(
        ids=[d["id"] for d in docs],
        documents=[d["text"] for d in docs],
        **({"metadatas": metadatas} if any(metadatas) else {}),
    )
    return col.count()


def upsert_fb2(filepath: str, source_name: str | None = None) -> int:
    """Index all chapters of an FB2 file. Returns number of indexed chapters."""
    from app import parse_fb2_chapters, get_fb2_chapter_content

    col = get_collection()
    source = source_name or os.path.basename(filepath)
    chapters = parse_fb2_chapters(filepath)

    col.upsert(
        ids=[f"{source}_{ch['id']}" for ch in chapters],
        documents=[get_fb2_chapter_content(filepath, ch["id"]) for ch in chapters],
        metadatas=[{"title": ch["title"], "source": source} for ch in chapters],
    )
    return len(chapters)


def get_docs(ids: list[str]) -> list[dict]:
    """Fetch docs by ids. Returns list of {"id", "text", "meta"} dicts."""
    col = get_collection()
    result = col.get(ids=ids, include=["documents", "metadatas"])
    return [
        {"id": id_, "text": doc, "meta": meta}
        for id_, doc, meta in zip(result["ids"], result["documents"], result["metadatas"])
    ]


def delete_docs(ids: list[str]) -> int:
    """Delete docs by ids. Returns new total count."""
    col = get_collection()
    col.delete(ids=ids)
    return col.count()
