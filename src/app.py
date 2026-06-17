from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, send_from_directory, abort
from dotenv import load_dotenv
import os
import logging
import threading
import hashlib
import chroma
from chroma import get_collection
import summarizer

# Логи уровня INFO выводятся в stdout/stderr, поэтому прогресс загрузки модели
# виден в `docker compose logs -f server`.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
from analysis import analyze_themes
from models import (
    genres, books, themes, documents,
    Genre, Book, Theme, Document,
    parse_fb2_chapters, get_fb2_chapter_content, get_genre_name,
    extract_document_text, chunk_text,
)

load_dotenv()

app = Flask(__name__)
app.secret_key = 'your-secret-key-here'

MODEL_LOADING_MSG = (
    'Модель эмбеддингов ещё загружается — добавление в базу знаний временно '
    'недоступно. Подождите немного и повторите.'
)

# Защищает поля прогресса индексации книг при обновлении из фоновых потоков.
_book_index_lock = threading.Lock()
# Сериализует критическую секцию «проверка дубликата + регистрация файла»,
# чтобы два одновременных запроса не создали дубль и не запустили две индексации.
_upload_lock = threading.Lock()


def _file_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@app.context_processor
def inject_model_status():
    """Делает статус модели доступным во всех шаблонах (для баннера)."""
    return {'model_status': chroma.get_model_status()}


@app.route('/model-status')
def model_status():
    """JSON-статус загрузки модели эмбеддингов (для опроса из браузера)."""
    return jsonify(chroma.get_model_status())


@app.route('/load', methods=['POST'])
def load_data():
    """Добавление в коллекцию нового элемента"""
    try:
        title: str = request.form.get('title')
        text: str = request.form.get('body')
        get_collection().upsert(ids=[title], documents=[text])
        return jsonify({'status': 'ok'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/query', methods=['GET'])
def query_data():
    kw = request.args.getlist('kw')
    queries = request.args.getlist('query')
    ratios = [int(r) for r in request.args.getlist('ratio')]
    collection = get_collection()
    collection.query(query_texts=kw)["ids"]
    docs = collection.query(query_texts=queries, n_results=max(ratios))["documents"]
    res = [docs[i][j] for i, ratio in enumerate(ratios) for j in range(ratio)]
    return jsonify({'result': '\n\n'.join(res)})


@app.route('/')
def index():
    """Возвращение основной страницы фронтенда"""
    return redirect(url_for('add_genre'))


@app.route('/add-genre', methods=['GET', 'POST'])
def add_genre():
    """Добавление нового типа или возврат страница"""
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        is_main = 'is_main' in request.form
        if name:
            genres.append(Genre(name, is_main))
            flash(f'Тип "{name}" успешно добавлен!', 'success')
        else:
            flash('Название типа литературы не может быть пустым', 'error')

    return render_template('add_genre.html', genres=genres)


@app.route('/genre/<int:genre_id>/delete', methods=['POST'])
def delete_genre(genre_id):
    """Удаление типа литературы (запрещено, если есть книги этого типа)"""
    genre = next((g for g in genres if g.id == genre_id), None)
    if genre is None:
        flash('Тип литературы не найден', 'error')
        return redirect(url_for('add_genre'))

    linked = [b for b in books if b.genre_id == genre_id]
    if linked:
        flash(
            f'Нельзя удалить тип "{genre.name}": к нему привязаны книги ({len(linked)}). '
            f'Сначала удалите эти книги.',
            'error'
        )
        return redirect(url_for('add_genre'))

    # Мутируем список на месте, чтобы models.get_genre_name видел изменения
    genres[:] = [g for g in genres if g.id != genre_id]
    flash(f'Тип литературы "{genre.name}" успешно удалён', 'success')
    return redirect(url_for('add_genre'))


@app.route('/add-book', methods=['GET', 'POST'])
def add_book():
    if request.method != 'POST':
        return render_template('add_book.html', genres=genres, books=books, get_genre_name=get_genre_name)

    # Пока модель эмбеддингов не готова — ничего не добавляем, чтобы не плодить
    # параллельные скачивания и не падать с ошибкой во время загрузки модели.
    if not chroma.is_model_ready():
        flash(MODEL_LOADING_MSG, 'error')
        return redirect(url_for('add_book'))

    uploaded_file = request.files.get('file')
    genre_id = request.form.get('genre_id')

    if not uploaded_file or not uploaded_file.filename or not genre_id:
        flash('Выберите файл и тип литературы', 'error')
        return redirect(url_for('add_book'))

    filename = uploaded_file.filename

    if not filename.lower().endswith('.fb2'):
        flash('Файл должен иметь расширение .fb2', 'error')
        return redirect(url_for('add_book'))

    genre_id = int(genre_id)
    if not any(g.id == genre_id for g in genres):
        flash('Выбран несуществующий тип литературы', 'error')
        return redirect(url_for('add_book'))

    # Читаем файл один раз: и для хеша (дубликаты), и для сохранения на диск.
    data = uploaded_file.read()
    file_hash = _file_sha256(data)

    # Критическая секция: проверяем занятость/дубликаты и регистрируем книгу
    # атомарно, чтобы два одновременных запроса не создали дубль. Сразу ставим
    # статус 'indexing', поэтому следующая загрузка будет заблокирована, пока
    # эта книга не доиндексируется.
    with _upload_lock:
        busy = next(
            (b for b in books if b.index_status in ('pending', 'indexing')), None
        )
        if busy is not None:
            flash(
                f'Дождитесь завершения индексации книги «{busy.filename}» — '
                f'добавление новой книги пока недоступно.',
                'error'
            )
            return redirect(url_for('add_book'))

        dup = next(
            (b for b in books
             if b.file_hash == file_hash or b.filename.lower() == filename.lower()),
            None
        )
        if dup is not None:
            same = 'с тем же содержимым' if dup.file_hash == file_hash else 'с таким же именем'
            flash(
                f'Книга {same} уже добавлена («{dup.filename}»). '
                f'Повторная загрузка одинаковых файлов запрещена.',
                'error'
            )
            return redirect(url_for('add_book'))

        book = Book(filename, genre_id)
        book.file_hash = file_hash
        book.index_status = 'indexing'  # «занято» — блокирует параллельные загрузки
        books.append(book)

    # Сохраняем файл и разбираем главы уже вне блокировки. При любой ошибке
    # снимаем статус «занято», иначе книга навсегда заблокирует загрузки.
    try:
        upload_folder = os.path.join(os.path.dirname(__file__), 'uploads')
        os.makedirs(upload_folder, exist_ok=True)
        filepath = os.path.join(upload_folder, filename)
        with open(filepath, 'wb') as fh:
            fh.write(data)

        chapters = parse_fb2_chapters(filepath)
        book.chapters = chapters
        book.index_total = len(chapters)
    except Exception as e:
        with _book_index_lock:
            book.index_status = 'error'
            book.index_error = str(e)
        flash(f'Ошибка при добавлении книги "{filename}": {str(e)}', 'error')
        return redirect(url_for('add_book'))

    # Индексируем главы в фоне, чтобы на странице сразу показать прогресс-бар,
    # а не «висеть» на одном долгом запросе.
    if chapters:
        _start_book_indexing(book, filepath, filename, genre_id)
        flash(
            f'Книга "{filename}" добавлена. Идёт загрузка глав в базу знаний '
            f'(всего глав: {len(chapters)}) — следите за прогрессом ниже.',
            'success'
        )
    else:
        # Глав нет — снимаем статус «занято», иначе загрузки останутся заблокированы.
        with _book_index_lock:
            book.index_status = 'done'
        flash(
            f'Книга "{filename}" добавлена, но подходящих глав для индексации не найдено.',
            'error'
        )

    return redirect(url_for('add_book'))


def _start_book_indexing(book, filepath, filename, genre_id):
    """Запускает индексацию глав книги в ChromaDB в фоновом потоке."""

    def _run():
        try:
            collection = get_collection()
            for chapter in book.chapters:
                content = get_fb2_chapter_content(filepath, chapter['id'])
                if content and content not in (
                    'Глава не найдена', 'Содержимое главы не найдено'
                ):
                    doc_id = f"book_{book.id}_chapter_{chapter['id']}"
                    collection.upsert(
                        ids=[doc_id],
                        documents=[content],
                        metadatas=[{
                            'book_id': book.id,
                            'chapter_id': chapter['id'],
                            'title': chapter['title'],
                            'filename': filename,
                            'genre_id': genre_id,
                        }]
                    )
                    with _book_index_lock:
                        book.index_loaded += 1
                with _book_index_lock:
                    book.index_done += 1
            with _book_index_lock:
                book.index_status = 'done'
            app.logger.info(
                'Книга "%s" проиндексирована: %d/%d глав загружено в базу знаний.',
                filename, book.index_loaded, book.index_total,
            )
        except Exception as e:
            with _book_index_lock:
                book.index_status = 'error'
                book.index_error = str(e)
            app.logger.warning('Ошибка индексации книги "%s": %s', filename, e)

    threading.Thread(
        target=_run, name=f"index-book-{book.id}", daemon=True
    ).start()


@app.route('/book/<int:book_id>/index-status')
def book_index_status(book_id):
    """JSON-статус индексации книги (для прогресс-бара на фронте)."""
    book = next((b for b in books if b.id == book_id), None)
    if book is None:
        return jsonify({'status': 'not_found'}), 404

    with _book_index_lock:
        total = book.index_total
        done = book.index_done
        status = book.index_status
        loaded = book.index_loaded
        error = book.index_error

    if total:
        percent = int(done * 100 / total)
    else:
        percent = 100 if status == 'done' else 0

    return jsonify({
        'status': status,
        'total': total,
        'done': done,
        'loaded': loaded,
        'percent': percent,
        'error': error,
    })


@app.route('/book/<int:book_id>')
def view_book(book_id):
    """Просмотр глав книги"""
    book = next((b for b in books if b.id == book_id), None)
    if not book:
        flash('Книга не найдена', 'error')
        return redirect(url_for('add_book'))
    return render_template('book_chapters.html', book=book, get_genre_name=get_genre_name)


@app.route('/book/<int:book_id>/chapter/<int:chapter_id>')
def view_chapter(book_id, chapter_id):
    """API для получения содержимого главы"""
    book = next((b for b in books if b.id == book_id), None)
    if not book:
        return {'error': 'Книга не найдена'}, 404

    upload_folder = os.path.join(os.path.dirname(__file__), 'uploads')
    filepath = os.path.join(upload_folder, book.filename)
    content = get_fb2_chapter_content(filepath, chapter_id)
    return {'title': 'Chapter', 'content': content}


@app.route('/book/<int:book_id>/delete', methods=['POST'])
def delete_book(book_id):
    """Удаление книги: файл, главы в ChromaDB и запись из списка"""
    book = next((b for b in books if b.id == book_id), None)
    if book is None:
        flash('Книга не найдена', 'error')
        return redirect(url_for('add_book'))

    # Удаляем загруженный файл
    try:
        filepath = os.path.join(os.path.dirname(__file__), 'uploads', book.filename)
        if os.path.exists(filepath):
            os.remove(filepath)
    except Exception:
        pass

    # Удаляем проиндексированные главы книги из ChromaDB
    try:
        get_collection().delete(where={'book_id': book.id})
    except Exception:
        pass

    books[:] = [b for b in books if b.id != book_id]
    flash(f'Книга "{book.filename}" успешно удалена', 'success')
    return redirect(url_for('add_book'))


@app.route('/themes', methods=['GET', 'POST'])
def manage_themes():
    """Управление темами для обработки текста"""
    if request.method != 'POST':
        return render_template('themes.html', themes=themes)

    name = request.form.get('name', '').strip()
    importance_raw = request.form.get('importance', '').strip()
    keywords = request.form.get('keywords', '').strip()

    errors = []

    if not name:
        errors.append('Название темы не может быть пустым')
    elif any(t.name == name for t in themes):
        errors.append(f'Тема "{name}" уже существует')

    importance = None
    if not importance_raw:
        errors.append('Важность не может быть пустой')
    else:
        try:
            importance = int(importance_raw)
        except ValueError:
            errors.append('Важность должна быть натуральным числом')
        else:
            if importance < 1:
                errors.append('Важность должна быть положительным числом')

    if not keywords:
        errors.append('Необходимо указать хотя бы одно ключевое слово')

    if errors:
        for error in errors:
            flash(error, 'error')
        return render_template('themes.html', themes=themes)

    themes.append(Theme(name, importance, keywords))
    flash(f'Тема "{name}" успешно добавлена!', 'success')
    return redirect(url_for('manage_themes'))


@app.route('/theme/<int:theme_id>/delete', methods=['POST'])
def delete_theme(theme_id):
    """Удаление темы"""
    global themes
    theme = next((t for t in themes if t.id == theme_id), None)

    if theme is None:
        flash('Тема не найдена', 'error')
    else:
        themes = [t for t in themes if t.id != theme_id]
        flash(f'Тема "{theme.name}" успешно удалена', 'success')

    return redirect(url_for('manage_themes'))


def _source_from_meta(meta):
    """Строит описание источника фрагмента (название + ссылка) по метаданным."""
    meta = meta or {}
    # Документ (PDF/DOCX)
    if meta.get('source') == 'document' or meta.get('doc_id') is not None:
        doc_id = meta.get('doc_id')
        fname = meta.get('filename', 'Документ')
        dtype = meta.get('doc_type')
        label = fname + (f" ({dtype})" if dtype else "")
        url = url_for('download_document', doc_id=doc_id) if doc_id is not None else None
        return {'type': 'document', 'id': doc_id, 'label': label, 'url': url}
    # Книга (FB2)
    if meta.get('book_id') is not None:
        book_id = meta.get('book_id')
        fname = meta.get('filename', 'Книга')
        title = meta.get('title')
        label = fname + (f" — {title}" if title else "")
        url = url_for('view_book', book_id=book_id) if book_id is not None else None
        return {'type': 'book', 'id': book_id, 'label': label, 'url': url}
    # На всякий случай
    return {'type': 'other', 'id': None,
            'label': meta.get('filename') or 'Источник', 'url': None}


@app.route('/analysis', methods=['GET', 'POST'])
def analysis():
    """Страница анализа текста по темам.

    Находит релевантные фрагменты в базе знаний и формирует по каждой теме
    осмысленное резюме с помощью LLM-суммаризатора, добавляя список источников,
    откуда взята информация.
    """
    if request.method != 'POST':
        return render_template('analysis.html', themes=themes)

    if not chroma.is_model_ready():
        return jsonify({'status': 'error', 'message': MODEL_LOADING_MSG}), 503

    # Суммаризатор обязателен: без настроенного ключа возвращаем понятную ошибку.
    if not summarizer.is_configured():
        return jsonify({
            'status': 'error',
            'message': (
                'LLM-суммаризатор не настроен.'
            ),
        }), 503

    data = request.get_json()
    themes_data = data.get('themes', [])

    app.logger.info('Анализ: %d тем, провайдер LLM — %s',
                    len(themes_data), summarizer.provider_label())

    try:
        retrieved = analyze_themes(themes_data)
    except Exception as e:
        return jsonify({'status': 'error',
                        'message': f'Ошибка поиска в базе знаний: {e}'}), 500

    out = []
    for theme in retrieved:
        chunks = theme['chunks']

        # Собираем уникальные источники и подготавливаем фрагменты для LLM.
        sources = []
        seen = set()
        enriched = []
        for ch in chunks:
            src = _source_from_meta(ch.get('meta'))
            key = (src['type'], src['id'], src['label'])
            if key not in seen:
                seen.add(key)
                sources.append(src)
            enriched.append({'text': ch['text'], 'source_label': src['label']})

        if not enriched:
            out.append({
                'name': theme['name'],
                'importance': theme['importance'],
                'summary': None,
                'sources': [],
                'found': 0,
            })
            continue

        try:
            summary = summarizer.summarize(theme['name'], enriched)
        except Exception as e:
            app.logger.warning('Ошибка LLM-суммаризации темы "%s": %s',
                               theme['name'], e)
            return jsonify({
                'status': 'error',
                'message': f'Ошибка обращения к LLM: {e}',
            }), 502

        out.append({
            'name': theme['name'],
            'importance': theme['importance'],
            'summary': summary,
            'sources': sources,
            'found': len(enriched),
        })

    return jsonify({
        'status': 'success',
        'provider': summarizer.provider_label(),
        'results': out,
    })


@app.route('/documents', methods=['GET', 'POST'])
def manage_documents():
    """Управление документами (PDF, DOCX)"""
    if request.method != 'POST':
        return render_template('documents.html', documents=documents)

    # Не принимаем документы, пока модель эмбеддингов не готова.
    if not chroma.is_model_ready():
        flash(MODEL_LOADING_MSG, 'error')
        return redirect(url_for('manage_documents'))

    uploaded_file = request.files.get('file')
    doc_type = request.form.get('doc_type', 'Другое')

    if not uploaded_file or not uploaded_file.filename:
        flash('Выберите файл', 'error')
        return render_template('documents.html', documents=documents)

    filename = uploaded_file.filename
    file_ext = filename.lower().rsplit('.', 1)[-1] if '.' in filename else ''

    if file_ext not in {'pdf', 'docx', 'doc'}:
        flash('Файл должен быть PDF или DOCX', 'error')
        return redirect(url_for('manage_documents'))

    # Читаем файл один раз: для хеша (дубликаты) и для сохранения.
    data = uploaded_file.read()
    file_hash = _file_sha256(data)

    # следующая загрузка блокируется, пока этот документ не доиндексируется.
    with _upload_lock:
        busy = next(
            (d for d in documents if d.index_status in ('pending', 'indexing')), None
        )
        if busy is not None:
            flash(
                f'Дождитесь завершения индексации документа «{busy.filename}» — '
                f'загрузка нового документа пока недоступна.',
                'error'
            )
            return redirect(url_for('manage_documents'))

        dup = next(
            (d for d in documents
             if d.file_hash == file_hash or d.filename.lower() == filename.lower()),
            None
        )
        if dup is not None:
            same = 'с тем же содержимым' if dup.file_hash == file_hash else 'с таким же именем'
            flash(
                f'Документ {same} уже добавлен («{dup.filename}»). '
                f'Повторная загрузка одинаковых файлов запрещена.',
                'error'
            )
            return redirect(url_for('manage_documents'))

        doc = Document(filename, doc_type)
        doc.file_hash = file_hash
        doc.index_status = 'indexing'  # «занято» — блокирует параллельные загрузки
        doc.index_stage = 'extracting'
        documents.append(doc)

    try:
        upload_folder = os.path.join(os.path.dirname(__file__), 'uploads')
        os.makedirs(upload_folder, exist_ok=True)
        filepath = os.path.join(upload_folder, filename)
        with open(filepath, 'wb') as fh:
            fh.write(data)
    except Exception as e:
        documents[:] = [d for d in documents if d.id != doc.id]
        flash(f'Ошибка при загрузке файла: {str(e)}', 'error')
        return render_template('documents.html', documents=documents)

    # Извлечение текста и индексация идут в фоне — на странице сразу
    # показывается прогресс-бар (особенно важно для больших PDF/DOCX).
    _start_document_indexing(doc, filepath, filename, doc_type)
    flash(
        f'Документ "{filename}" загружается в базу знаний — '
        f'следите за прогрессом ниже.',
        'success'
    )
    return redirect(url_for('manage_documents'))


def _start_document_indexing(doc, filepath, filename, doc_type):
    """Извлекает текст и индексирует документ во фоновом потоке, по батчам,
    обновляя прогресс (важно для крупных файлов)."""

    def _run():
        try:
            with _book_index_lock:
                doc.index_stage = 'extracting'
            text = extract_document_text(filepath)
            chunks = chunk_text(text)

            if not chunks:
                with _book_index_lock:
                    doc.index_status = 'error'
                    doc.index_stage = 'error'
                    doc.index_error = (
                        'Не удалось извлечь текст (возможно, это скан без '
                        'текстового слоя).'
                    )
                app.logger.warning('Документ "%s": текст не извлечён.', filename)
                return

            with _book_index_lock:
                doc.index_total = len(chunks)
                doc.index_done = 0
                doc.index_stage = 'indexing'

            collection = get_collection()
            batch_size = 16
            done = 0
            for start in range(0, len(chunks), batch_size):
                part = chunks[start:start + batch_size]
                ids = [f"doc_{doc.id}_chunk_{i}" for i in range(start, start + len(part))]
                metadatas = [{
                    'doc_id': doc.id,
                    'chunk_id': i,
                    'filename': filename,
                    'doc_type': doc_type,
                    'source': 'document',
                } for i in range(start, start + len(part))]
                collection.upsert(ids=ids, documents=part, metadatas=metadatas)
                done += len(part)
                with _book_index_lock:
                    doc.index_done = done

            with _book_index_lock:
                doc.index_status = 'done'
                doc.index_stage = 'done'
                doc.chunks_count = len(chunks)
            app.logger.info(
                'Документ "%s" проиндексирован: фрагментов в базе знаний — %d.',
                filename, len(chunks),
            )
        except Exception as e:
            with _book_index_lock:
                doc.index_status = 'error'
                doc.index_stage = 'error'
                doc.index_error = str(e)
            app.logger.warning('Ошибка индексации документа "%s": %s', filename, e)

    threading.Thread(
        target=_run, name=f"index-doc-{doc.id}", daemon=True
    ).start()


@app.route('/document/<int:doc_id>/index-status')
def document_index_status(doc_id):
    """JSON-статус индексации документа (для прогресс-бара на фронте)."""
    doc = next((d for d in documents if d.id == doc_id), None)
    if doc is None:
        return jsonify({'status': 'not_found'}), 404

    with _book_index_lock:
        status = doc.index_status
        stage = doc.index_stage
        total = doc.index_total
        done = doc.index_done
        chunks = doc.chunks_count
        error = doc.index_error

    if stage == 'indexing' and total:
        percent = int(done * 100 / total)
    elif status == 'done':
        percent = 100
    else:
        percent = None  # извлечение текста — прогресс неизвестен

    return jsonify({
        'status': status,
        'stage': stage,
        'total': total,
        'done': done,
        'chunks': chunks,
        'percent': percent,
        'error': error,
    })


@app.route('/document/<int:doc_id>/download')
def download_document(doc_id):
    """Скачивание ранее загруженного документа"""
    doc = next((d for d in documents if d.id == doc_id), None)
    if doc is None:
        abort(404)

    upload_folder = os.path.join(os.path.dirname(__file__), 'uploads')
    filepath = os.path.join(upload_folder, doc.filename)
    if not os.path.exists(filepath):
        flash('Файл документа не найден на сервере', 'error')
        return redirect(url_for('manage_documents'))

    return send_from_directory(
        upload_folder, doc.filename,
        as_attachment=True, download_name=doc.filename
    )


@app.route('/document/<int:doc_id>/delete', methods=['POST'])
def delete_document(doc_id):
    """Удаление документа"""
    global documents
    doc = next((d for d in documents if d.id == doc_id), None)

    if doc is None:
        flash('Документ не найден', 'error')
        return redirect(url_for('manage_documents'))

    try:
        filepath = os.path.join(os.path.dirname(__file__), 'uploads', doc.filename)
        if os.path.exists(filepath):
            os.remove(filepath)
    except Exception:
        pass

    # Удаляем проиндексированные фрагменты документа из ChromaDB
    try:
        get_collection().delete(where={'doc_id': doc.id})
    except Exception:
        pass

    documents = [d for d in documents if d.id != doc_id]
    flash(f'Документ "{doc.filename}" успешно удален', 'success')
    return redirect(url_for('manage_documents'))


if __name__ == '__main__':
    debug = os.environ.get('FLASK_DEBUG', '1') not in ('0', 'false', 'False')
    # Скачиваем/прогреваем модель эмбеддингов ДО первого запроса, в фоне.
    # При debug=True Werkzeug запускает два процесса (наблюдатель + рабочий);
    # прогрев нужен только в рабочем процессе (WERKZEUG_RUN_MAIN == 'true'),
    # иначе модель начала бы скачиваться дважды.
    if not debug or os.environ.get('WERKZEUG_RUN_MAIN') == 'true':
        chroma.warm_up_in_background()
    app.run(debug=debug, host='0.0.0.0', port=5000)
