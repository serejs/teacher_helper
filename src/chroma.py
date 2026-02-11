from chromadb import HttpClient
from os import environ


chroma_client = HttpClient(host=environ.get("CHROMA_HOST", 'localhost'), port=environ.get("CHROMA_PORT", "8000"))
collection = chroma_client.get_or_create_collection(environ.get("CHROMA_COLLECTION"))
