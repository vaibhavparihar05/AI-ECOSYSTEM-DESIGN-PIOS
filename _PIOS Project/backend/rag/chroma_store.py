import chromadb

from backend.app_settings import settings


def get_chroma_client():
    return chromadb.PersistentClient(path=settings.CHROMA_PERSIST_DIR)

