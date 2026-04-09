from flask import Flask, render_template, request, redirect, url_for, flash, jsonify
from dotenv import load_dotenv
import os
import xml.etree.ElementTree as ET
import time
from datetime import datetime
from chroma import get_collection

load_dotenv()

app = Flask(__name__)
app.secret_key = 'your-secret-key-here'

genres = []
books = []
themes = []
documents = []

class Genre:
    def __init__(self, name, is_main):
        self.id = len(genres) + 1
        self.name = name
        self.is_main = is_main

class Book:
    def __init__(self, filename, genre_id):
        self.id = len(books) + 1
        self.filename = filename
        self.genre_id = genre_id
        self.chapters = []

class Theme:
    def __init__(self, name, importance, keywords):
        self.id = len(themes) + 1
        self.name = name
        self.importance = importance
        self.keywords = [k.strip() for k in keywords.split(',') if k.strip()]

class Document:
    def __init__(self, filename, doc_type):
        self.id = len(documents) + 1
        self.filename = filename
        self.doc_type = doc_type
        self.upload_date = ''

def parse_fb2_chapters(filepath):
    """Извлекает названия глав из FB2 файла, отфильтровывая пустые и короткие главы"""
    chapters = []
    try:
        tree = ET.parse(filepath)
        root = tree.getroot()

        namespace = {'fb': 'http://www.gribuser.ru/xml/fictionbook/2.0'}
        sections = root.findall('.//fb:section', namespace)
        min_content_length = 500

        def section_content(section):
            paragraphs = section.findall('.//fb:p', namespace)
            return ' '.join(''.join(p.itertext()).strip() for p in paragraphs if ''.join(p.itertext()).strip())

        for i, section in enumerate(sections, 1):
            title_elem = section.find('.//fb:title', namespace)
            title_text = ''.join(title_elem.itertext()).strip() if title_elem is not None else None
            if title_text and len(section_content(section)) >= min_content_length:
                chapters.append({'id': i, 'title': title_text})

        if not chapters:
            for i, section in enumerate(sections, 1):
                if len(section_content(section)) >= min_content_length:
                    chapters.append({'id': i, 'title': 'Основной текст'})
                    break

    except Exception:
        pass

    return chapters

def get_fb2_chapter_content(filepath, chapter_id):
    """Извлекает содержимое конкретной главы из FB2 файла"""
    try:
        tree = ET.parse(filepath)
        root = tree.getroot()
        namespace = {'fb': 'http://www.gribuser.ru/xml/fictionbook/2.0'}
        sections = root.findall('.//fb:section', namespace)
    except Exception as e:
        return f"Ошибка при чтении файла: {str(e)}"

    if chapter_id < 1 or chapter_id > len(sections):
        return "Глава не найдена"

    section = sections[chapter_id - 1]
    content = [
        ''.join(para.itertext()).strip()
        for para in section.findall('.//fb:p', namespace)
        if ''.join(para.itertext()).strip()
    ]

    return '\n\n'.join(content) if content else "Содержимое главы не найдено"

def get_genre_name(genre_id):
    """Получение названия жанра по ID"""
    genre = next((g for g in genres if g.id == genre_id), None)
    return genre.name if genre else "Неизвестный тип"

# Инициализация стандартных типов литературы
genres.append(Genre('Методические указания', True))
genres.append(Genre('Справочники', True))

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

@app.route('/add-book', methods=['GET', 'POST'])
def add_book():
    if request.method != 'POST':
        return render_template('add_book.html', genres=genres, books=books, get_genre_name=get_genre_name)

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

    upload_folder = os.path.join(os.path.dirname(__file__), 'uploads')
    os.makedirs(upload_folder, exist_ok=True)
    filepath = os.path.join(upload_folder, filename)
    uploaded_file.save(filepath)

    chapters = parse_fb2_chapters(filepath)
    book = Book(filename, genre_id)
    book.chapters = chapters
    books.append(book)

    loaded = 0
    try:
        collection = get_collection()
        for chapter in chapters:
            content = get_fb2_chapter_content(filepath, chapter['id'])
            if content and content not in ('Глава не найдена', 'Содержимое главы не найдено'):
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
                loaded += 1
        flash(f'Книга "{filename}" успешно добавлена! Загружено глав в базу знаний: {loaded}', 'success')
    except Exception as e:
        flash(f'Книга "{filename}" добавлена, но ошибка при загрузке в ChromaDB: {str(e)}', 'error')

    return redirect(url_for('add_book'))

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
            if importance < 1:
                errors.append('Важность должна быть положительным числом')
        except ValueError:
            errors.append('Важность должна быть натуральным числом')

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

@app.route('/analysis', methods=['GET', 'POST'])
def analysis():
    """Страница анализа текста по темам"""
    if request.method != 'POST':
        return render_template('analysis.html', themes=themes)

    data = request.get_json()
    themes_data = data.get('themes', [])

    print("\n" + "="*70)
    print("АНАЛИЗ ТЕКСТА - РЕЗУЛЬТАТЫ СЕРВЕРА")
    print("="*70)
    print(f"Время анализа: {time.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"Количество загруженных тем: {len(themes_data)}")

    if themes_data:
        print("\nДеталии загруженных тем:")
        for i, theme in enumerate(themes_data, 1):
            print(f"\n  [{i}] Тема: '{theme.get('name')}'")
            print(f"      ID: {theme.get('id')}")
            print(f"      Важность: {theme.get('importance')}/15")
            print(f"      Ключевые слова: {', '.join(theme.get('keywords', []))}")

    result = {
        'status': 'success',
        'message': 'Анализ завершен успешно!',
        'themes_analyzed': len(themes_data),
        'details': f'Обработано {len(themes_data)} тем(ы). Результаты анализа готовы.'
    }

    print(f"\nРезультат анализа отправлен клиенту:")
    print(f"  Статус: {result['status']}")
    print(f"  Сообщение: {result['message']}")
    print(f"  Всего тем обработано: {result['themes_analyzed']}")
    print("="*70 + "\n")

    return jsonify(result)

@app.route('/documents', methods=['GET', 'POST'])
def manage_documents():
    """Управление документами (PDF, DOCX)"""
    if request.method != 'POST':
        return render_template('documents.html', documents=documents)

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

    try:
        upload_folder = os.path.join(os.path.dirname(__file__), 'uploads')
        os.makedirs(upload_folder, exist_ok=True)
        uploaded_file.save(os.path.join(upload_folder, filename))

        doc = Document(filename, doc_type)
        doc.upload_date = datetime.now().strftime('%d.%m.%Y %H:%M')
        documents.append(doc)

        flash(f'Документ "{filename}" успешно загружен!', 'success')
    except Exception as e:
        flash(f'Ошибка при загрузке файла: {str(e)}', 'error')

    return render_template('documents.html', documents=documents)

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

    documents = [d for d in documents if d.id != doc_id]
    flash(f'Документ "{doc.filename}" успешно удален', 'success')
    return redirect(url_for('manage_documents'))

if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
