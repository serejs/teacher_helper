from chromadb import HttpClient
from os import environ

_client = None
_collection = None

def get_collection():
    global _client, _collection
    if not _collection:
        _client = HttpClient(
            host=environ.get("CHROMA_HOST", "localhost"),
            port=int(environ.get("CHROMA_PORT", "8000"))
        )
        
        _collection = _client.get_or_create_collection(
            environ.get("CHROMA_COLLECTION", "teacher_helper")
        )
    return _collection
