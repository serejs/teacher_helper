import xml.etree.ElementTree as ET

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
