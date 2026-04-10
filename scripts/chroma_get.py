# Chroma upsert and get example

import os
import sys
from chroma_helpers import upsert_docs, upsert_fb2, get_docs, delete_docs
from chroma import get_collection

## Dict upsert check 
DOCS = [
    {"id": "doc1", "text": "ChromaDB is a vector database.", "meta": {"source": "test"}},
    {"id": "doc2", "text": "Teacher helper uses embeddings for search.", "meta": {"source": "test"}},
]

ids = [d["id"] for d in DOCS]

total = upsert_docs(DOCS)
print(f"Upserted. Total docs: {total}")

for doc in get_docs(ids):
    print(f"[{doc['id']}] {doc['text']} | {doc['meta']}")

total = delete_docs(ids)
print(f"Deleted. Total docs: {total}\n")

## FB2 file upsert check
FB2_PATH = sys.argv[1] if len(sys.argv) > 1 else None

if not FB2_PATH:
    sys.exit(0)

print(f"--- FB2 upsert check: {os.path.basename(FB2_PATH)} ---")

source_name = os.path.basename(FB2_PATH)
chapter_count = upsert_fb2(FB2_PATH, source_name)
print(f"Indexed chapters: {chapter_count}")

# Fetch stored entries
col = get_collection()
result = col.get(
    where={"source": source_name},
    include=["documents", "metadatas", "embeddings"],
)

print(f"Stored in Chroma ({len(result['ids'])} entries):")
for id_, doc, meta, emb in zip(
    result["ids"], result["documents"], result["metadatas"], result["embeddings"]
):
    emb_preview = f"[{emb[0]:.4f}, {emb[1]:.4f}, ... ({len(emb)} dims)]"
    print(f"  id       : {id_}")
    print(f"  metadata : {meta}")
    print(f"  text     : ...{doc[10:100]}{'...' if len(doc) > 120 else ''}")
    print(f"  embedding: {emb_preview}")

# Cleanup
if result["ids"]:
    delete_docs(result["ids"])
    print(f"Cleaned up {len(result['ids'])} FB2 entries.")
