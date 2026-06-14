#!/usr/bin/env python3
"""Быстрая проверка кредов LLM-суммаризатора.

Загружает .env, определяет провайдера и делает один короткий запрос к API.
Полезно, чтобы убедиться, что ключ/модель/эндпойнт настроены верно, не запуская
веб-интерфейс.

Запуск:
    python scripts/check_llm.py                # из корня проекта
    docker compose exec server python scripts/check_llm.py   # внутри контейнера

Коды возврата: 0 — креды работают; 1 — ошибка (печатается причина).
"""

import os
import sys

# Делаем доступным импорт модулей из src/.
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "src"))

try:
    from dotenv import load_dotenv
    # .env в корне проекта (необязательно — переменные могут быть и в окружении).
    load_dotenv(os.path.join(_ROOT, ".env"))
except Exception:
    pass

import summarizer  # noqa: E402


def main():
    prov = summarizer.provider()
    print(f"Провайдер: {summarizer.provider_label()}  (LLM_PROVIDER={prov})")

    if not summarizer.is_configured():
        print(
            "✗ Не настроено"
        )
        return 1

    print("Отправляю тестовый запрос к API…")
    try:
        answer = summarizer.selftest()
    except Exception as e:
        print(f"✗ Ошибка: {e}")
        return 1

    print(f"✓ Креды работают. Ответ модели: {answer!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
