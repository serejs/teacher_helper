from chroma import get_collection

TOTAL_CHUNKS = 10


def analyze_themes(themes_data: list[dict]) -> list[dict]:
    """
    Для каждой темы ищет релевантные документы в Chroma пропорционально важности.

    themes_data: [{name, importance, keywords: [...]}]
    Возвращает: [{name, importance, chunks: [str]}]
    """
    total_importance = sum(t['importance'] for t in themes_data)
    if total_importance == 0:
        return []

    collection = get_collection()
    results = []

    for theme in themes_data:
        n = max(1, round(theme['importance'] / total_importance * TOTAL_CHUNKS))
        query_text = ' '.join(theme['keywords'])

        raw = collection.query(query_texts=[query_text], n_results=n)
        chunks = raw['documents'][0] if raw['documents'] else []

        # не показываем дубли
        seen = set()
        unique_chunks = []
        for ch in chunks:
            if ch not in seen:
                seen.add(ch)
                unique_chunks.append(ch)

        results.append({
            'name': theme['name'],
            'importance': theme['importance'],
            'chunks': unique_chunks,
        })

    return results
