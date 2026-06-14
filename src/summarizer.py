"""LLM-суммаризатор для анализа литературы.

Берёт найденные в базе знаний фрагменты и превращает их в связное осмысленное
резюме по теме с помощью «сильной» LLM.

Провайдер можно задать явно через LLM_PROVIDER:
  * openai   — любой OpenAI-совместимый эндпойнт (Groq, OpenRouter, Gemini, Ollama, ...);

Если LLM_PROVIDER не задан, провайдер определяется автоматически: при наличии
LLM_API_BASE + LLM_API_KEY используется openai-совместимый режим
Так креды «просто работают», даже если забыть выставить LLM_PROVIDER.

Если ключ не настроен или API недоступен — функции бросают исключение с понятным
сообщением (включая код и тело ответа API), чтобы ошибку было легко исправить.
"""

import os
import logging

import httpx

log = logging.getLogger(__name__)


def _env(name, default=None):
    """Возвращает переменную окружения или default, трактуя пустую строку как None."""
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def provider():
    """Текущий провайдер.

    Приоритет: явный LLM_PROVIDER → авто-определение по наличию кредов.
    """
    explicit = _env("LLM_PROVIDER")
    if explicit:
        return explicit.lower()
    # Авто-определение: если заданы OpenAI-совместимые креды — используем их.
    if _env("LLM_API_BASE") and _env("LLM_API_KEY"):
        return "openai"


def is_configured():
    """Готов ли суммаризатор к работе (есть ли необходимые креды)."""
    return bool(_env("LLM_API_KEY") and _env("LLM_API_BASE"))


def provider_label():
    """Человекочитаемое имя текущего провайдера (для интерфейса)."""
    return f"OpenAI-совместимый ({_env('LLM_MODEL', 'не задана модель')})"


# --------------------------------------------------------------------------- #
# Общий HTTP-помощник с понятными ошибками
# --------------------------------------------------------------------------- #
def _post_json(url, headers, payload, *, verify=True):
    """POST с JSON и аккуратным преобразованием ошибок в RuntimeError.

    При ошибке HTTP добавляем код и (укороченное) тело ответа — обычно именно
    там написана причина (неверный ключ, недоступная модель, нет доступа и т.п.).
    """
    timeout = float(_env("LLM_TIMEOUT", "60"))
    try:
        with httpx.Client(timeout=timeout, verify=verify) as client:
            resp = client.post(url, headers=headers, json=payload)
    except httpx.HTTPError as e:
        raise RuntimeError(f"Не удалось соединиться с LLM API ({url}): {e}") from e

    if resp.status_code >= 400:
        body = (resp.text or "").strip().replace("\n", " ")
        if len(body) > 500:
            body = body[:500] + "…"
        hint = ""
        if resp.status_code in (401, 403):
            hint = " Проверьте правильность ключа доступа (LLM_API_KEY)."
        elif resp.status_code == 404:
            hint = " Проверьте LLM_API_BASE и название модели (LLM_MODEL)."
        elif resp.status_code == 429:
            hint = " Превышен лимит запросов — попробуйте позже."
        raise RuntimeError(
            f"LLM API вернул ошибку {resp.status_code}: {body}{hint}"
        )

    try:
        return resp.json()
    except ValueError as e:
        raise RuntimeError(
            f"LLM API вернул не-JSON ответ: {(resp.text or '')[:300]}"
        ) from e


# --------------------------------------------------------------------------- #
# OpenAI-совместимый эндпойнт (Groq, OpenRouter, Gemini, Ollama, ...)
# --------------------------------------------------------------------------- #
def _chat_openai(messages):
    base = (_env("LLM_API_BASE", "") or "").rstrip("/")
    key = _env("LLM_API_KEY")
    if not (base and key):
        raise RuntimeError(
            "Для OpenAI-совместимого режима нужны LLM_API_BASE и LLM_API_KEY "
            "(см. README)."
        )
    model = _env("LLM_MODEL")
    if not model:
        raise RuntimeError(
            "Не задана модель LLM_MODEL (например, llama-3.3-70b-versatile для Groq)."
        )

    payload = {
        "model": model,
        "messages": messages,
        "temperature": float(_env("LLM_TEMPERATURE", "0.3")),
    }
    max_tokens = _env("LLM_MAX_TOKENS")
    if max_tokens:
        payload["max_tokens"] = int(max_tokens)

    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }
    # OpenRouter рекомендует (необязательные) заголовки идентификации приложения.
    referer = _env("LLM_HTTP_REFERER")
    if referer:
        headers["HTTP-Referer"] = referer
    title = _env("LLM_APP_TITLE")
    if title:
        headers["X-Title"] = title

    data = _post_json(base + "/chat/completions", headers, payload)
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as e:
        raise RuntimeError(
            f"Неожиданный формат ответа LLM API: {str(data)[:300]}"
        ) from e
    return (content or "").strip()



def _chat(messages):
    return _chat_openai(messages)


# --------------------------------------------------------------------------- #
# Публичный API
# --------------------------------------------------------------------------- #
_SYSTEM_PROMPT = (
    "Ты — ассистент-суммаризатор для учителя литературы. На основе приведённых "
    "фрагментов из источников составь связное, осмысленное и полезное резюме по "
    "заданной теме на русском языке. Используй все фрагменты, которые хоть как-то "
    "связаны с темой, и объединяй их в единый текст, выделяя главное. Опирайся на "
    "содержание фрагментов и не выдумывай конкретных фактов (имён, дат, цитат), "
    "которых в них нет, но можешь обобщать, делать выводы и связывать сведения "
    "между собой. Всегда старайся дать содержательное резюме по теме на основе "
    "имеющегося материала; НЕ отвечай, что «информации недостаточно» — работай с "
    "тем, что есть. Пиши нейтрально и понятно, одним-двумя абзацами связного "
    "текста. Не перечисляй фрагменты дословно, не добавляй ссылки и не нумеруй "
    "источники — только связное резюме."
)


def summarize(theme_name, chunks):
    """Возвращает связное резюме по теме на основе фрагментов.

    chunks: список словарей вида {"text": str, "source_label": str}.
    Бросает исключение, если LLM не настроен или запрос не удался.
    """
    if not is_configured():
        raise RuntimeError(
            "LLM-суммаризатор не настроен. Укажите ключ доступа в .env (см. README)."
        )
    if not chunks:
        raise ValueError("Нет фрагментов для суммаризации.")

    max_chars = int(_env("LLM_MAX_CHUNK_CHARS", "1500"))
    parts = []
    for i, chunk in enumerate(chunks, 1):
        text = " ".join((chunk.get("text") or "").split())
        if max_chars and len(text) > max_chars:
            text = text[:max_chars] + "…"
        source = chunk.get("source_label") or "источник"
        parts.append(f"[Фрагмент {i}] (из: {source})\n{text}")
    context = "\n\n".join(parts)

    user_prompt = (
        f"Тема: {theme_name}\n\n"
        f"Фрагменты из источников:\n{context}\n\n"
        f"Составь краткое связное резюме по теме «{theme_name}»."
    )
    messages = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]
    return _chat(messages)


def selftest():
    """Быстрая проверка кредов: делает короткий запрос и возвращает ответ модели.

    Бросает исключение с понятным сообщением, если что-то настроено неверно.
    """
    if not is_configured():
        raise RuntimeError(
            "LLM не настроен. Заполните креды в .env (см. README / example.env)."
        )
    messages = [
        {"role": "system", "content": "Ты отвечаешь кратко на русском языке."},
        {"role": "user", "content": "Ответь одним словом: «работает»."},
    ]
    return _chat(messages)
