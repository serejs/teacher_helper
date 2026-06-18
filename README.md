# Teacher Helper

Веб-приложение для загрузки файлов, индексации текста в векторную базу ChromaDB и семантического поиска по темам (RAG).

## Стек

- **Backend**: Python 3.13, Flask
- **Vector DB**: ChromaDB
- **Frontend**: HTML5 + Jinja2

## Что индексируется

- **Книги (`.fb2`)** — по главам
- **Документы (`.pdf`, `.docx`, `.doc`)** — разбивка на перекрывающиеся чанки

На странице **Анализ** задаются темы (название, важность, ключевые слова). По каждой теме ChromaDB возвращает релевантные фрагменты, LLM формирует краткое резюме со ссылками на источники.

## Быстрый старт

```bash
cp example.env .env
docker compose up --build
```

Приложение доступно по адресу [http://localhost:5000](http://localhost:5000).

## Настройка LLM

Ключ LLM **обязателен** для страницы анализа. Поддерживается любой OpenAI-совместимый эндпойнт. Добавьте в `.env`:

```env
LLM_API_BASE=https://api.groq.com/openai/v1
LLM_API_KEY=gsk_your_key
LLM_MODEL=llama-3.3-70b-versatile
```

Groq рекомендуется, альтернативы - OpenRouter, Google AI Studio, Ollama (локально).

Проверить без запуска UI:

```bash
python scripts/check_llm.py
```

## Локальная разработка (без Docker)

```bash
pip install -r requirements.txt

# Версия образа зафиксирована, чтобы поведение совпадало с docker-compose.yml
docker run -d --name chromadb -p 8000:8000 -e IS_PERSISTENT=TRUE \
  ghcr.io/chroma-core/chroma:1.0.11.dev29

CHROMA_HOST=localhost CHROMA_PORT=8000 CHROMA_COLLECTION=teacher_helper \
  python src/app.py
```

## Структура проекта

```
teacher_helper/
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── example.env
├── scripts/
│   ├── check_llm.py        — проверка LLM-кредов
│   ├── test_chroma.py      — проверка интеграции с ChromaDB
│   └── run_pipeline.py     — headless-запуск всего pipeline
└── src/
    ├── app.py
    ├── chroma.py
    ├── analysis.py
    ├── summarizer.py
    ├── models.py
    ├── static/
    └── templates/
```

## Лицензия

Apache 2.0 — см. [LICENSE](LICENSE).
