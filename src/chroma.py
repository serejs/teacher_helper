"""
ChromaDB client + embedding-model lifecycle management.
"""

import os
import sys
import hashlib
import tarfile
import threading
import time
import logging

from chromadb import HttpClient
from chromadb.utils import embedding_functions

logger = logging.getLogger("teacher_helper.chroma")

_client = None
_collection = None
_embedding_fn = None

# Guards the actual model download/load so it can only happen once at a time
# (prevents parallel downloads when several uploads arrive together).
_model_lock = threading.Lock()
# Guards the small status variables below.
_state_lock = threading.Lock()
_model_ready = False
_model_downloading = False
_model_error = None
# Fine-grained download progress for the UI progress bar.
#   stage:   idle | downloading | verifying | extracting | loading | ready | error
#   percent: 0..100 or None (None => indeterminate, e.g. unknown size / loading)
_progress = {"stage": "idle", "percent": None, "downloaded": 0, "total": 0}

# The six files ChromaDB expects inside the extracted "onnx" folder.
_ONNX_FILES = (
    "config.json",
    "model.onnx",
    "special_tokens_map.json",
    "tokenizer_config.json",
    "tokenizer.json",
    "vocab.txt",
)


def _set_state(ready=None, downloading=None, error=Ellipsis):
    global _model_ready, _model_downloading, _model_error
    with _state_lock:
        if ready is not None:
            _model_ready = ready
        if downloading is not None:
            _model_downloading = downloading
        if error is not Ellipsis:
            _model_error = error


def _set_progress(stage=None, percent=Ellipsis, downloaded=None, total=None):
    with _state_lock:
        if stage is not None:
            _progress["stage"] = stage
        if percent is not Ellipsis:
            _progress["percent"] = percent
        if downloaded is not None:
            _progress["downloaded"] = downloaded
        if total is not None:
            _progress["total"] = total


def get_model_status():
    """Return a snapshot of the embedding-model state for the UI/API."""
    with _state_lock:
        return {
            "ready": _model_ready,
            "downloading": _model_downloading,
            "error": _model_error,
            "stage": _progress["stage"],
            "percent": _progress["percent"],
            "downloaded_bytes": _progress["downloaded"],
            "total_bytes": _progress["total"],
        }


def is_model_ready():
    with _state_lock:
        return _model_ready


def get_embedding_function():
    """The (single) embedding function instance used for the whole app."""
    global _embedding_fn
    if _embedding_fn is None:
        # Optional override of the model name via env (defaults to all-MiniLM-L6-v2).
        model_name = os.environ.get("EMBEDDING_MODEL")
        if model_name:
            _embedding_fn = embedding_functions.DefaultEmbeddingFunction(
                model_name=model_name
            )
        else:
            _embedding_fn = embedding_functions.DefaultEmbeddingFunction()
    return _embedding_fn


def _get_onnx_model_meta():
    """Read ChromaDB's default ONNX model constants (paths, URL, checksum).

    Returns a dict, or None if the internal class layout changed (in which case
    we fall back to ChromaDB's own opaque download with an indeterminate bar).
    """
    try:
        from chromadb.utils.embedding_functions.onnx_mini_lm_l6_v2 import (
            ONNXMiniLM_L6_V2 as C,
        )
        return {
            "model_name": getattr(C, "MODEL_NAME", "all-MiniLM-L6-v2"),
            "download_path": str(C.DOWNLOAD_PATH),
            "extracted_folder": C.EXTRACTED_FOLDER_NAME,
            "archive": C.ARCHIVE_FILENAME,
            "url": C.MODEL_DOWNLOAD_URL,
            "sha256": C._MODEL_SHA256,
        }
    except Exception as e:  # pragma: no cover - depends on chromadb internals
        logger.warning("Could not read ONNX model metadata: %s", e)
        return None


def _files_present(meta):
    extracted = os.path.join(meta["download_path"], meta["extracted_folder"])
    return all(os.path.exists(os.path.join(extracted, f)) for f in _ONNX_FILES)


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _fmt_bytes(n):
    """Human-readable byte size for log lines (e.g. '12.3 МБ')."""
    if not n:
        return "0 Б"
    units = ["Б", "КБ", "МБ", "ГБ"]
    size = float(n)
    i = 0
    while size >= 1024 and i < len(units) - 1:
        size /= 1024
        i += 1
    return ("%d %s" % (size, units[i])) if i == 0 else ("%.1f %s" % (size, units[i]))


def _download_model_with_progress(meta):
    """Stream the model archive into ChromaDB's cache path, reporting progress.

    Mirrors ChromaDB's own download (same URL, path, checksum and extraction) but
    tracks bytes so the UI can show a real progress bar. Afterwards ChromaDB finds
    the cached files and skips its own download.
    """
    import httpx

    download_path = meta["download_path"]
    os.makedirs(download_path, exist_ok=True)
    archive = os.path.join(download_path, meta["archive"])

    # (Re)download unless a valid archive is already on disk.
    if not (os.path.exists(archive) and _sha256(archive) == meta["sha256"]):
        _set_progress(stage="downloading", percent=0, downloaded=0, total=0)
        logger.info("Загрузка модели эмбеддингов: %s", meta["url"])
        with httpx.stream(
            "GET", meta["url"], follow_redirects=True, timeout=60.0
        ) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("content-length", 0))
            downloaded = 0
            # Throttle log output: print at most every +5% (or every ~3s).
            last_logged_pct = -5
            last_logged_at = 0.0
            with open(archive, "wb") as fh:
                for data in resp.iter_bytes(chunk_size=1 << 16):
                    fh.write(data)
                    downloaded += len(data)
                    percent = int(downloaded * 100 / total) if total else None
                    _set_progress(
                        stage="downloading",
                        percent=percent,
                        downloaded=downloaded,
                        total=total,
                    )
                    now = time.monotonic()
                    if percent is not None:
                        if percent >= last_logged_pct + 5 or percent >= 100:
                            logger.info(
                                "Загрузка модели: %d%% (%s / %s)",
                                percent,
                                _fmt_bytes(downloaded),
                                _fmt_bytes(total),
                            )
                            last_logged_pct = percent
                            last_logged_at = now
                    elif now - last_logged_at >= 3.0:
                        # Размер неизвестен — логируем по времени.
                        logger.info(
                            "Загрузка модели: получено %s", _fmt_bytes(downloaded)
                        )
                        last_logged_at = now
        logger.info("Загрузка модели завершена (%s).", _fmt_bytes(downloaded))

        _set_progress(stage="verifying", percent=None)
        logger.info("Проверка контрольной суммы модели...")
        if _sha256(archive) != meta["sha256"]:
            os.remove(archive)
            raise ValueError(
                "Контрольная сумма скачанной модели не совпала "
                "(повреждённая загрузка). Повторите попытку."
            )

    # Extract the archive into the cache folder (same as ChromaDB does).
    _set_progress(stage="extracting", percent=100)
    logger.info("Распаковка архива модели...")
    with tarfile.open(name=archive, mode="r:gz") as tar:
        if sys.version_info >= (3, 12):
            tar.extractall(path=download_path, filter="data")
        else:
            tar.extractall(path=download_path)


def ensure_model_ready(timeout=None):
    """Download + load the embedding model exactly once.

    Thread-safe: only one thread performs the download; others wait or bail out.
    Returns True if the model is ready, raises on failure (after setting state).
    """
    if is_model_ready():
        return True

    if timeout is None:
        acquired = _model_lock.acquire()
    else:
        acquired = _model_lock.acquire(timeout=timeout)
    if not acquired:
        return False

    try:
        if is_model_ready():
            return True
        _set_state(downloading=True, error=None)
        logger.info("Подготовка модели эмбеддингов (при первом запуске — скачивание)...")

        # For the default model we download it ourselves so the UI can show a
        # real progress bar. For a custom EMBEDDING_MODEL we can't know its URL,
        # so we fall back to ChromaDB's own download (indeterminate bar).
        meta = _get_onnx_model_meta()
        override = os.environ.get("EMBEDDING_MODEL")
        default_model = meta["model_name"] if meta else "all-MiniLM-L6-v2"
        can_track = bool(meta) and (not override or override == default_model)

        if can_track:
            if _files_present(meta):
                logger.info("Модель уже есть в кэше — скачивание не требуется.")
                _set_progress(stage="extracting", percent=100)
            else:
                _download_model_with_progress(meta)
        else:
            _set_progress(stage="loading", percent=None)

        # Now load the model (reads from cache; no second download).
        _set_progress(stage="loading", percent=None)
        logger.info("Инициализация модели эмбеддингов...")
        ef = get_embedding_function()
        ef(["warm up"])

        _set_state(ready=True, downloading=False, error=None)
        _set_progress(stage="ready", percent=100)
        logger.info("Модель эмбеддингов готова к работе.")
        return True
    except Exception as e:
        _set_state(ready=False, downloading=False, error=str(e))
        _set_progress(stage="error")
        logger.warning("Не удалось загрузить модель эмбеддингов: %s", e)
        raise
    finally:
        _model_lock.release()


def warm_up_in_background(retries=12, base_delay=3.0, max_delay=60.0):
    """Start downloading/loading the model in a daemon thread, with retries.

    Transient network errors (e.g. a flaky VPN/TLS handshake to the model host)
    are retried with exponential backoff so the app recovers on its own.
    """
    def _run():
        delay = base_delay
        for attempt in range(1, retries + 1):
            try:
                ensure_model_ready()
                return
            except Exception as e:
                logger.warning(
                    "Embedding model warm-up attempt %d/%d failed: %s",
                    attempt, retries, e,
                )
                if attempt < retries:
                    time.sleep(delay)
                    delay = min(delay * 2, max_delay)
        logger.error("Embedding model warm-up gave up after %d attempts.", retries)

    thread = threading.Thread(target=_run, name="embedding-warmup", daemon=True)
    thread.start()
    return thread


def get_collection():
    global _client, _collection
    if not _collection:
        _client = HttpClient(
            host=os.environ.get("CHROMA_HOST", "localhost"),
            port=int(os.environ.get("CHROMA_PORT", "8000")),
        )
        # Pass the explicit embedding function so the whole app shares one model
        # instance (and one download).
        _collection = _client.get_or_create_collection(
            os.environ.get("CHROMA_COLLECTION", "teacher_helper"),
            embedding_function=get_embedding_function(),
        )
    return _collection
