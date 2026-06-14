#!/usr/bin/env python3
"""
Скрипт читает конфигурационный JSON-файл, в котором описаны добавляемые файлы, 
темы анализа и все параметры, после чего:

  1. проверяет доступность ChromaDB (heartbeat);
  2. готовит/скачивает модель эмбеддингов (с логом прогресса);
  3. (опционально) очищает коллекцию;
  4. индексирует книги и документы в базу знаний;
  5. запускает анализ по темам;
  6. выводит результаты анализа в лог-файл и в консоль.

Использование:
    python scripts/run_pipeline.py
    python scripts/run_pipeline.py --config scripts/pipeline_example.json
    python scripts/run_pipeline.py --config my.json --log logs/run.log

Формат конфигурации (см. scripts/pipeline_example.json):
{
  "chroma":   {"host": "localhost", "port": 8000, "collection": "teacher_helper_cli"},
  "settings": {"total_chunks": 10, "reset_collection": true,
               "cleanup_after": false, "chunk_preview_chars": 300,
               "log_file": "logs/analysis.log"},
  "books":     [{"path": "books/mid.fb2", "genre": "Справочники"}],
  "documents": [{"path": "uploads/example.pdf", "type": "Методические указания"}],
  "themes":    [{"name": "...", "importance": 30, "keywords": ["...", "..."]}]
}
"""

import os
import sys
import json
import time
import argparse
import logging

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SRC_DIR = os.path.join(PROJECT_ROOT, "src")
sys.path.insert(0, SRC_DIR)

# переменные окружения из .env в корне проекта
try:
    from dotenv import load_dotenv

    load_dotenv(os.path.join(PROJECT_ROOT, ".env"))
except Exception:
    pass

DEFAULT_CONFIG = os.path.join(PROJECT_ROOT, "scripts", "pipeline_example.json")


def resolve(path):
    """Относительные пути в конфиге считаем от корня проекта."""
    return path if os.path.isabs(path) else os.path.join(PROJECT_ROOT, path)


def setup_logging(log_path):
    """Логи уровня INFO — одновременно в консоль и в файл."""
    os.makedirs(os.path.dirname(os.path.abspath(log_path)), exist_ok=True)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")

    stream = logging.StreamHandler(sys.stdout)
    stream.setFormatter(fmt)
    root.addHandler(stream)

    fileh = logging.FileHandler(log_path, mode="w", encoding="utf-8")
    fileh.setFormatter(fmt)
    root.addHandler(fileh)

    return logging.getLogger("pipeline")


# --------------------------------------------------------------------------- #
# Загрузка и валидация конфигурации
# --------------------------------------------------------------------------- #
def load_config(path):
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)

    if not isinstance(cfg, dict):
        raise ValueError("Конфиг должен быть JSON-объектом")

    themes = cfg.get("themes")
    if not isinstance(themes, list) or not themes:
        raise ValueError('В конфиге должен быть непустой массив "themes"')

    for i, t in enumerate(themes):
        for field in ("name", "importance", "keywords"):
            if field not in t:
                raise ValueError(f'themes[{i}]: отсутствует поле "{field}"')
        if not t["keywords"]:
            raise ValueError(f'themes[{i}] ("{t["name"]}"): пустой список keywords')
        if not isinstance(t["importance"], int) or t["importance"] < 1:
            raise ValueError(
                f'themes[{i}] ("{t["name"]}"): importance должен быть целым ≥ 1'
            )

    cfg.setdefault("books", [])
    cfg.setdefault("documents", [])
    cfg.setdefault("settings", {})
    cfg.setdefault("chroma", {})
    return cfg


# --------------------------------------------------------------------------- #
# Шаги конвейера
# --------------------------------------------------------------------------- #
def check_chroma(log):
    import chroma

    col = chroma.get_collection()  # создаёт клиента и коллекцию
    chroma._client.heartbeat()
    log.info(
        "ChromaDB доступна (heartbeat OK). Документов в коллекции сейчас: %d",
        col.count(),
    )
    return col


def ensure_model(log):
    import chroma

    log.info("Подготовка модели эмбеддингов (при первом запуске — скачивание)...")
    chroma.ensure_model_ready()
    if not chroma.is_model_ready():
        status = chroma.get_model_status()
        raise RuntimeError(f"Модель эмбеддингов не готова: {status.get('error')}")
    log.info("Модель эмбеддингов готова.")


def reset_collection(log):
    import chroma

    col = chroma.get_collection()
    existing = col.get()
    ids = existing.get("ids") or []
    if ids:
        col.delete(ids=ids)
        log.info("Коллекция очищена: удалено документов — %d", len(ids))
    else:
        log.info("Коллекция уже пуста — очищать нечего.")


def index_books(books_cfg, log):
    """Индексирует главы каждой книги FB2. Возвращает список добавленных id."""
    from models import parse_fb2_chapters, get_fb2_chapter_content
    import chroma

    col = chroma.get_collection()
    added_ids = []

    for bi, item in enumerate(books_cfg, 1):
        path = resolve(item["path"])
        name = os.path.basename(path)
        genre = item.get("genre", "")

        if not os.path.exists(path):
            log.warning('Книга не найдена: "%s" — пропуск', path)
            continue

        chapters = parse_fb2_chapters(path)
        log.info('Книга "%s": найдено подходящих глав — %d', name, len(chapters))

        loaded = 0
        for ch in chapters:
            content = get_fb2_chapter_content(path, ch["id"])
            if content and content not in (
                "Глава не найдена",
                "Содержимое главы не найдено",
            ):
                doc_id = f"cli_book_{bi}_chapter_{ch['id']}"
                col.upsert(
                    ids=[doc_id],
                    documents=[content],
                    metadatas=[{
                        "kind": "book",
                        "source": name,
                        "title": ch["title"],
                        "genre": genre,
                    }],
                )
                added_ids.append(doc_id)
                loaded += 1
        log.info('Книга "%s": загружено глав в базу знаний — %d', name, loaded)

    return added_ids


def index_documents(docs_cfg, log):
    """Индексирует PDF/DOCX-документы по фрагментам. Возвращает список id."""
    from models import extract_document_text, chunk_text
    import chroma

    col = chroma.get_collection()
    added_ids = []

    for di, item in enumerate(docs_cfg, 1):
        path = resolve(item["path"])
        name = os.path.basename(path)
        doc_type = item.get("type", "Другое")

        if not os.path.exists(path):
            log.warning('Документ не найден: "%s" — пропуск', path)
            continue

        try:
            text = extract_document_text(path)
        except Exception as e:
            log.warning('Документ "%s": не удалось извлечь текст: %s', name, e)
            continue

        chunks = chunk_text(text)
        if not chunks:
            log.warning('Документ "%s": текст пуст (скан без текстового слоя?)', name)
            continue

        ids = [f"cli_doc_{di}_chunk_{i}" for i in range(len(chunks))]
        col.upsert(
            ids=ids,
            documents=chunks,
            metadatas=[{
                "kind": "document",
                "source": name,
                "doc_type": doc_type,
                "chunk_id": i,
            } for i in range(len(chunks))],
        )
        added_ids.extend(ids)
        log.info('Документ "%s": загружено фрагментов в базу знаний — %d', name, len(chunks))

    return added_ids


def run_analysis(themes_cfg, total_chunks, preview_chars, log):
    import analysis

    analysis.TOTAL_CHUNKS = total_chunks
    results = analysis.analyze_themes(themes_cfg)

    total_importance = sum(t["importance"] for t in themes_cfg)
    log.info("=" * 70)
    log.info("РЕЗУЛЬТАТЫ АНАЛИЗА (всего тем: %d, фрагментов на анализ: %d)",
             len(themes_cfg), total_chunks)
    log.info("=" * 70)

    # LLM-суммаризатор подключаем опционально: если ключ не настроен, CLI всё
    # равно отрабатывает и выводит найденные фрагменты (в отличие от веб-анализа,
    # где суммаризатор обязателен).
    try:
        import summarizer
        llm_on = summarizer.is_configured()
    except Exception:
        summarizer = None
        llm_on = False
    if llm_on:
        log.info("LLM-суммаризация включена: %s", summarizer.provider_label())
    else:
        log.info("LLM-суммаризация выключена (ключ не настроен) — выводим фрагменты.")

    for r in results:
        pct = round(r["importance"] / total_importance * 100) if total_importance else 0
        log.info("")
        log.info('Тема: "%s" | важность=%s (%d%%) | найдено фрагментов=%d',
                 r["name"], r["importance"], pct, len(r["chunks"]))
        if not r["chunks"]:
            log.info("    (релевантных фрагментов не найдено)")
            continue

        # Сводим источники фрагментов (книга/документ).
        def _src_label(meta):
            meta = meta or {}
            if meta.get("source") == "document" or meta.get("doc_id") is not None:
                f = meta.get("filename", "Документ")
                t = meta.get("doc_type")
                return f + (f" ({t})" if t else "")
            if meta.get("book_id") is not None:
                f = meta.get("filename", "Книга")
                t = meta.get("title")
                return f + (f" — {t}" if t else "")
            return meta.get("filename") or "источник"

        if llm_on:
            enriched = [{"text": c["text"], "source_label": _src_label(c.get("meta"))}
                        for c in r["chunks"]]
            try:
                summary = summarizer.summarize(r["name"], enriched)
                log.info("    [Резюме]: %s", summary)
            except Exception as e:
                log.warning("    LLM-суммаризация не удалась: %s", e)
            srcs = []
            for c in r["chunks"]:
                lbl = _src_label(c.get("meta"))
                if lbl not in srcs:
                    srcs.append(lbl)
            log.info("    [Источники]: %s", "; ".join(srcs))
        else:
            for i, chunk in enumerate(r["chunks"], 1):
                raw = chunk["text"] if isinstance(chunk, dict) else (chunk or "")
                text = " ".join(raw.split())
                if preview_chars and len(text) > preview_chars:
                    text = text[:preview_chars] + f"… [+{len(raw) - preview_chars} симв.]"
                log.info("    %d. (%s) %s", i, _src_label(
                    chunk.get("meta") if isinstance(chunk, dict) else {}), text)

    return results


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Headless-проверка RAG-конвейера по конфигурационному файлу."
    )
    parser.add_argument("--config", default=DEFAULT_CONFIG,
                        help="Путь к JSON-конфигу (по умолчанию scripts/pipeline_example.json)")
    parser.add_argument("--log", default=None,
                        help="Куда писать лог (переопределяет settings.log_file)")
    args = parser.parse_args(argv)

    config_path = resolve(args.config)
    try:
        cfg = load_config(config_path)
    except (OSError, ValueError, json.JSONDecodeError) as e:
        print(f"Ошибка загрузки конфига: {e}", file=sys.stderr)
        return 2

    settings = cfg["settings"]
    log_path = resolve(args.log or settings.get("log_file", "logs/analysis.log"))
    log = setup_logging(log_path)

    # Параметры подключения к ChromaDB — через переменные окружения,
    # которые читает src/chroma.py.
    ch = cfg["chroma"]
    if ch.get("host"):
        os.environ["CHROMA_HOST"] = str(ch["host"])
    if ch.get("port"):
        os.environ["CHROMA_PORT"] = str(ch["port"])
    if ch.get("collection"):
        os.environ["CHROMA_COLLECTION"] = str(ch["collection"])
    if ch.get("embedding_model"):
        os.environ["EMBEDDING_MODEL"] = str(ch["embedding_model"])

    total_chunks = int(settings.get("total_chunks", 10))
    preview_chars = int(settings.get("chunk_preview_chars", 300))

    log.info("Конфиг: %s", config_path)
    log.info("Лог: %s", log_path)
    log.info("ChromaDB: host=%s port=%s collection=%s",
             os.environ.get("CHROMA_HOST", "localhost"),
             os.environ.get("CHROMA_PORT", "8000"),
             os.environ.get("CHROMA_COLLECTION", "teacher_helper"))

    started = time.time()
    try:
        # 1. ChromaDB доступна?
        check_chroma(log)
        # 2. Модель эмбеддингов готова (скачиваем при необходимости).
        ensure_model(log)
        # 3. Очистка коллекции (по желанию).
        if settings.get("reset_collection", False):
            reset_collection(log)
        # 4. Индексация.
        book_ids = index_books(cfg["books"], log)
        doc_ids = index_documents(cfg["documents"], log)
        total_indexed = len(book_ids) + len(doc_ids)
        log.info("Итого проиндексировано элементов: %d (главы книг: %d, фрагменты документов: %d)",
                 total_indexed, len(book_ids), len(doc_ids))

        if total_indexed == 0:
            log.error("Нечего анализировать: ни один файл не был проиндексирован.")
            return 1

        # 5. Анализ.
        results = run_analysis(cfg["themes"], total_chunks, preview_chars, log)

        # 6. Очистка после прогона (по желанию).
        if settings.get("cleanup_after", False):
            import chroma
            chroma.get_collection().delete(ids=book_ids + doc_ids)
            log.info("Очистка после прогона: удалено элементов — %d", total_indexed)

        empty = sum(1 for r in results if not r["chunks"])
        log.info("=" * 70)
        log.info("ГОТОВО за %.1f c. Тем обработано: %d, без результатов: %d",
                 time.time() - started, len(results), empty)
        return 0

    except Exception as e:
        log.exception("СБОЙ конвейера: %s", e)
        log.error("Подсказка: убедитесь, что ChromaDB запущена "
                  "(docker compose up chromadb -d) и доступен хост модели "
                  "chroma-onnx-models.s3.amazonaws.com.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
