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
        
        # Определяем namespace FB2
        namespace = {'fb': 'http://www.gribuser.ru/xml/fictionbook/2.0'}
        
        # Ищем все секции (главы)
        sections = root.findall('.//fb:section', namespace)
        
        min_content_length = 500  # Минимальная длина содержимого главы
        
        for i, section in enumerate(sections, 1):
            # Пытаемся найти заголовок
            title_elem = section.find('.//fb:title', namespace)
            title_text = None
            
            if title_elem is not None:
                title_text = ''.join(title_elem.itertext()).strip()
            
            # Получаем содержимое главы
            paragraphs = section.findall('.//fb:p', namespace)
            content_text = ' '.join(''.join(p.itertext()).strip() for p in paragraphs if ''.join(p.itertext()).strip())
            content_length = len(content_text)
            
            # Добавляем главу только если у неё есть название и достаточно содержимого
            if title_text and content_length >= min_content_length:
                chapters.append({'id': i, 'title': title_text})
        
        # Если нет глав с названиями, ищем по первой секции с содержимым
        if not chapters:
            for i, section in enumerate(sections, 1):
                paragraphs = section.findall('.//fb:p', namespace)
                content_text = ' '.join(''.join(p.itertext()).strip() for p in paragraphs if ''.join(p.itertext()).strip())
                if len(content_text) >= min_content_length:
                    chapters.append({'id': i, 'title': 'Основной текст'})
                    break
            
    except Exception as e:
        # В случае ошибки не добавляем ничего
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

    # Определяем namespace FB2
    if chapter_id < 1 or chapter_id > len(sections):
        return "Глава не найдена"
    
    # Получаем все параграфы
    section = sections[chapter_id - 1]
    paragraphs = section.findall('.//fb:p', namespace)
    
    content = []
    for para in paragraphs:
        para_text = ''.join(para.itertext()).strip()
        if para_text:
            content.append(para_text)
    
    if not content:
        return "Содержимое главы не найдено"
        
    return '\n\n'.join(content)

def get_genre_name(genre_id):
    """Получение названия жанра по ID"""
    for genre in genres:
        if genre.id == genre_id:
            return genre.name
    return "Неизвестный тип"

# Инициализация стандартных типов литературы
genres.append(Genre('Методические указания', True))
genres.append(Genre('Справочники', True))

# API Routes for backend functionality
@app.route('/load', methods=['POST'])
def load_data():
    try:
        title: str = request.form.get('title')
        text: str = request.form.get('body')
        get_collection().upsert(
            ids=[title],
            documents=[text]
        )
        return jsonify({'status': 'ok'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/query', methods=['GET'])
def query_data():
    kw = request.args.getlist('kw')
    queries = request.args.getlist('query')
    ratios = [int(r) for r in request.args.getlist('ratio')]
    collection = get_collection()
    ids = collection.query(query_texts=kw)["ids"]
    docs = collection.query(
        query_texts=queries,
        n_results=max(ratios)
    )["documents"]
    res = []
    for i in range(len(ratios)):
        for j in range(ratios[i]):
            res.append(docs[i][j])
    return jsonify({'result': '\n\n'.join(res)})

# Frontend Routes for UI
@app.route('/')
def index():
    return redirect(url_for('add_genre'))

@app.route('/add-genre', methods=['GET', 'POST'])
def add_genre():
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
    if request.method == 'POST':
        # Получаем файл из формы
        uploaded_file = request.files.get('file')
        genre_id = request.form.get('genre_id')
        
        if uploaded_file and uploaded_file.filename != '' and genre_id:
            # Получаем имя файла
            filename = uploaded_file.filename
            
            # Проверяем расширение файла
            if not filename.lower().endswith('.fb2'):
                flash('Файл должен иметь расширение .fb2', 'error')
                return redirect(url_for('add_book'))
            
            try:
                genre_id = int(genre_id)
                # Проверяем существование жанра
                if any(g.id == genre_id for g in genres):
                    # Сохраняем файл временно для парсинга
                    upload_folder = os.path.join(os.path.dirname(__file__), 'uploads')
                    os.makedirs(upload_folder, exist_ok=True)
                    filepath = os.path.join(upload_folder, filename)
                    uploaded_file.save(filepath)
                    
                    # Парсим главы из FB2 файла
                    chapters = parse_fb2_chapters(filepath)
                    
                    # Создаем книгу
                    book = Book(filename, genre_id)
                    book.chapters = chapters
                    books.append(book)

                    # Загружаем главы в ChromaDB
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
                else:
                    flash('Выбран несуществующий тип литературы', 'error')
            except ValueError:
                flash('Некорректный тип литературы', 'error')
        else:
            flash('Выберите файл и тип литературы', 'error')
    
    return render_template('add_book.html', genres=genres, books=books, get_genre_name=get_genre_name)

@app.route('/book/<int:book_id>')
def view_book(book_id):
    """Просмотр глав книги"""
    book = None
    for b in books:
        if b.id == book_id:
            book = b
            break
    
    if book is None:
        flash('Книга не найдена', 'error')
        return redirect(url_for('add_book'))
    
    return render_template('book_chapters.html', book=book, get_genre_name=get_genre_name)

@app.route('/book/<int:book_id>/chapter/<int:chapter_id>')
def view_chapter(book_id, chapter_id):
    """API для получения содержимого главы"""
    book = None
    for b in books:
        if b.id == book_id:
            book = b
            break
    
    if book is None:
        return {'error': 'Книга не найдена'}, 404
    
    # Получаем путь к файлу
    upload_folder = os.path.join(os.path.dirname(__file__), 'uploads')
    filepath = os.path.join(upload_folder, book.filename)
    
    # Получаем содержимое главы
    content = get_fb2_chapter_content(filepath, chapter_id)
    
    return {'title': 'Chapter', 'content': content}

@app.route('/themes', methods=['GET', 'POST'])
def manage_themes():
    """Управление темами для обработки текста"""
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        importance = request.form.get('importance', '').strip()
        keywords = request.form.get('keywords', '').strip()
        
        errors = []
        
        # Валидация названия
        if not name:
            errors.append('Название темы не может быть пустым')
        elif any(t.name == name for t in themes):
            errors.append(f'Тема "{name}" уже существует')
        
        # Валидация важности
        if not importance:
            errors.append('Важность не может быть пустой')
        else:
            try:
                importance = int(importance)
                if importance < 1:
                    errors.append('Важность должна быть положительным числом')
            except ValueError:
                errors.append('Важность должна быть натуральным числом')
        
        # Валидация ключевых слов
        if not keywords:
            errors.append('Необходимо указать хотя бы одно ключевое слово')
        
        # Если ошибок нет, добавляем тему
        if not errors:
            try:
                importance = int(importance)
                theme = Theme(name, importance, keywords)
                themes.append(theme)
                flash(f'Тема "{name}" успешно добавлена!', 'success')
                return redirect(url_for('manage_themes'))
            except Exception as e:
                flash(f'Ошибка при добавлении темы: {str(e)}', 'error')
        else:
            for error in errors:
                flash(error, 'error')
    
    return render_template('themes.html', themes=themes)

@app.route('/theme/<int:theme_id>/delete', methods=['POST'])
def delete_theme(theme_id):
    """Удаление темы"""
    global themes
    theme = None
    for t in themes:
        if t.id == theme_id:
            theme = t
            break
    
    if theme is None:
        flash('Тема не найдена', 'error')
    else:
        theme_name = theme.name
        themes = [t for t in themes if t.id != theme_id]
        flash(f'Тема "{theme_name}" успешно удалена', 'success')
    
    return redirect(url_for('manage_themes'))

@app.route('/analysis', methods=['GET', 'POST'])
def analysis():
    """Страница анализа текста по темам"""
    if request.method == 'POST':
        # Получаем данные тем из POST запроса
        data = request.get_json()
        themes_data = data.get('themes', [])
        
        # Выводим результаты анализа в консоль сервера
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
        
        # Возвращаем результат анализа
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
    
    return render_template('analysis.html', themes=themes)

@app.route('/documents', methods=['GET', 'POST'])
def manage_documents():
    """Управление документами (PDF, DOCX)"""
    if request.method == 'POST':
        # Получаем файл из формы
        uploaded_file = request.files.get('file')
        doc_type = request.form.get('doc_type', 'Другое')
        
        if uploaded_file and uploaded_file.filename != '':
            filename = uploaded_file.filename
            
            # Проверяем расширение файла
            allowed_extensions = {'pdf', 'docx', 'doc'}
            file_ext = filename.lower().split('.')[-1] if '.' in filename else ''
            
            if file_ext not in allowed_extensions:
                flash('Файл должен быть PDF или DOCX', 'error')
                return redirect(url_for('manage_documents'))
            
            try:
                # Сохраняем файл
                upload_folder = os.path.join(os.path.dirname(__file__), 'uploads')
                os.makedirs(upload_folder, exist_ok=True)
                filepath = os.path.join(upload_folder, filename)
                uploaded_file.save(filepath)
                
                # Создаем документ
                doc = Document(filename, doc_type)
                doc.upload_date = datetime.now().strftime('%d.%m.%Y %H:%M')
                documents.append(doc)
                
                flash(f'Документ "{filename}" успешно загружен!', 'success')
            except Exception as e:
                flash(f'Ошибка при загрузке файла: {str(e)}', 'error')
        else:
            flash('Выберите файл', 'error')
    
    return render_template('documents.html', documents=documents)

@app.route('/document/<int:doc_id>/delete', methods=['POST'])
def delete_document(doc_id):
    """Удаление документа"""
    global documents
    doc = None
    for d in documents:
        if d.id == doc_id:
            doc = d
            break
    
    if doc is None:
        flash('Документ не найден', 'error')
    else:
        doc_name = doc.filename
        # Удаляем файл
        try:
            upload_folder = os.path.join(os.path.dirname(__file__), 'uploads')
            filepath = os.path.join(upload_folder, doc_name)
            if os.path.exists(filepath):
                os.remove(filepath)
        except:
            pass
        # Удаляем из списка
        documents = [d for d in documents if d.id != doc_id]
        flash(f'Документ "{doc_name}" успешно удален', 'success')
    
    return redirect(url_for('manage_documents'))

if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
