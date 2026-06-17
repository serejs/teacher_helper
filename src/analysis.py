from chroma import get_collection

TOTAL_CHUNKS = 10

# Минимум фрагментов на тему: даже у малозначимых тем должно быть достаточно
# контекста, иначе LLM-суммаризатор отвечает «информации недостаточно».
MIN_CHUNKS_PER_THEME = 4

_BOOK_WHERE = {"$or": [{"book_id": {"$gte": 0}}, {"kind": "book"}]}
_DOC_WHERE = {"$or": [{"source": "document"}, {"kind": "document"}]}


def _query(collection, query_text, n, where=None):
    """Один поисковый запрос к Chroma; возвращает список пар (text, meta)."""
    if n <= 0:
        return []
    kwargs = dict(
        query_texts=[query_text],
        n_results=n,
        include=['documents', 'metadatas'],
    )
    if where is not None:
        kwargs['where'] = where
    raw = collection.query(**kwargs)
    docs = raw['documents'][0] if raw.get('documents') else []
    metas = raw['metadatas'][0] if raw.get('metadatas') else []
    if len(metas) < len(docs):
        metas = metas + [{}] * (len(docs) - len(metas))
    return list(zip(docs, metas))


def _retrieve(collection, query_text, n):
    """Возвращает до n фрагментов, отдавая приоритет литературе.

    Сначала берём книги (литературу), затем — если бюджет не исчерпан —
    добираем документами РПД. Если фильтрация по метаданным не поддерживается
    (старый Chroma) или ничего не вернула, откатываемся к обычному поиску.
    """
    try:
        pairs = list(_query(collection, query_text, n, _BOOK_WHERE))
    except Exception:
        pairs = []

    if len(pairs) < n:
        try:
            pairs.extend(_query(collection, query_text, n - len(pairs), _DOC_WHERE))
        except Exception:
            pass

    # Фолбэк: фильтры не сработали (нет нужных полей/старый Chroma) — обычный поиск.
    if not pairs:
        pairs = _query(collection, query_text, n)

    return pairs


def _build_query(theme: dict) -> str:
    """Формирует широкий поисковый запрос для семантического поиска.

    Берём не только ключевые слова, но и само название темы — чем больше
    смысловых «зацепок» в запросе, тем выше шанс найти релевантные фрагменты.
    Название и каждое ключевое слово добавляем как отдельные элементы запроса
    (Chroma усредняет эмбеддинги), а также повторяем название для веса.
    """
    parts = []
    name = (theme.get('name') or '').strip()
    if name:
        parts.append(name)
    for kw in theme.get('keywords') or []:
        kw = (kw or '').strip()
        if kw:
            parts.append(kw)
    query = ' '.join(parts).strip()
    return query or name


def analyze_themes(themes_data: list[dict]) -> list[dict]:
    """
    Для каждой темы ищет релевантные фрагменты в Chroma пропорционально важности.

    themes_data: [{name, importance, keywords: [...]}]
    Возвращает: [{name, importance, chunks: [{text, meta}]}]
      где meta — метаданные фрагмента из Chroma (откуда он взят: книга/документ).
    """
    total_importance = sum(t['importance'] for t in themes_data)
    if total_importance == 0:
        return []

    collection = get_collection()

    # Сколько вообще фрагментов есть в базе — чтобы не запрашивать больше,
    # чем существует, но и не занижать выборку искусственно.
    try:
        available = collection.count()
    except Exception:
        available = None

    results = []

    for theme in themes_data:
        weighted = round(theme['importance'] / total_importance * TOTAL_CHUNKS)
        n = max(MIN_CHUNKS_PER_THEME, weighted)
        if available:
            n = min(n, available)
        query_text = _build_query(theme)

        pairs = _retrieve(collection, query_text, n)

        # не показываем дубли (по тексту фрагмента)
        seen = set()
        unique_chunks = []
        for text, meta in pairs:
            if text in seen:
                continue
            seen.add(text)
            unique_chunks.append({'text': text, 'meta': meta or {}})

        results.append({
            'name': theme['name'],
            'importance': theme['importance'],
            'chunks': unique_chunks,
        })

    return results
