import xml.etree.ElementTree as ET
import os
from datetime import datetime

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
        self.file_hash = None
        self.index_status = 'pending'
        self.index_total = 0
        self.index_done = 0
        self.index_loaded = 0
        self.index_error = None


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
        self.upload_date = datetime.now().strftime('%Y-%m-%d %H:%M')
        self.chunks_count = 0
        self.file_hash = None
        self.index_status = 'pending'
        self.index_stage = 'pending'
        self.index_total = 0
        self.index_done = 0
        self.index_error = None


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


def extract_pdf_text(filepath):
    """Извлекает текст из PDF-файла постранично."""
    from pypdf import PdfReader

    reader = PdfReader(filepath)
    pages = []
    for page in reader.pages:
        text = (page.extract_text() or '').strip()
        if text:
            pages.append(text)
    return '\n\n'.join(pages)


def extract_docx_text(filepath):
    """Извлекает текст из DOCX-файла (параграфы и таблицы)."""
    from docx import Document as DocxDocument

    doc = DocxDocument(filepath)
    parts = []
    for para in doc.paragraphs:
        text = para.text.strip()
        if text:
            parts.append(text)
    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append(' | '.join(cells))
    return '\n\n'.join(parts)


def extract_document_text(filepath):
    """Извлекает текст из поддерживаемого документа (PDF/DOCX/DOC)."""
    ext = filepath.lower().rsplit('.', 1)[-1] if '.' in filepath else ''
    if ext == 'pdf':
        return extract_pdf_text(filepath)
    if ext in ('docx', 'doc'):
        return extract_docx_text(filepath)
    raise ValueError(f'Неподдерживаемый формат файла: .{ext}')


def chunk_text(text, chunk_size=1000, overlap=150):
    """Разбивает текст на перекрывающиеся фрагменты для индексации в RAG.

    Разбиение идёт по абзацам, чтобы не рвать предложения; крупные абзацы
    дробятся по размеру с перекрытием для сохранения контекста.
    """
    text = (text or '').strip()
    if not text:
        return []

    paragraphs = [p.strip() for p in text.split('\n\n') if p.strip()]
    chunks = []
    current = ''

    def split_large(block):
        pieces = []
        start = 0
        while start < len(block):
            end = start + chunk_size
            pieces.append(block[start:end].strip())
            start = end - overlap if end - overlap > start else end
        return [p for p in pieces if p]

    for para in paragraphs:
        if len(para) > chunk_size:
            if current:
                chunks.append(current)
                current = ''
            chunks.extend(split_large(para))
            continue

        if not current:
            current = para
        elif len(current) + len(para) + 2 <= chunk_size:
            current += '\n\n' + para
        else:
            chunks.append(current)
            current = para

    if current:
        chunks.append(current)

    return chunks


def get_genre_name(genre_id):
    """Получение названия жанра по ID"""
    genre = next((g for g in genres if g.id == genre_id), None)
    return genre.name if genre else "Неизвестный тип"


# Инициализация стандартных типов литературы
genres.append(Genre('Методические указания', True))
genres.append(Genre('Справочники', True))
