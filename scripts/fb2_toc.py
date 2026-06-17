"""Extract table of contents from an FB2 file."""

import sys
import xml.etree.ElementTree as ET


FB2_NS = "http://www.gribuser.ru/xml/fictionbook/2.0"


def get_title_text(section: ET.Element) -> str | None:
    """Return the text of the first <title> child of a section."""
    title = section.find(f"{{{FB2_NS}}}title")
    if title is None:
        return None
    parts = []
    for p in title.iter(f"{{{FB2_NS}}}p"):
        text = "".join(p.itertext()).strip()
        if text:
            parts.append(text)
    return " ".join(parts) if parts else None


def extract_toc(
    element: ET.Element, depth: int = 0, result: list[tuple[int, str]] | None = None
) -> list[tuple[int, str]]:
    """Recursively collect (depth, title) pairs from nested sections."""
    if result is None:
        result = []
    for section in element.findall(f"{{{FB2_NS}}}section"):
        title = get_title_text(section)
        if title:
            result.append((depth, title))
        extract_toc(section, depth + 1, result)
    return result


def main(fb2_path: str) -> None:
    tree = ET.parse(fb2_path)
    root = tree.getroot()

    # Print book title from <description>
    desc = root.find(f"{{{FB2_NS}}}description")
    if desc is not None:
        title_info = desc.find(f"{{{FB2_NS}}}title-info")
        if title_info is not None:
            book_title = title_info.find(f"{{{FB2_NS}}}book-title")
            if book_title is not None and book_title.text:
                print(f"Book: {book_title.text.strip()}")
                print()

    # Collect TOC entries from all <body> elements
    entries: list[tuple[int, str]] = []
    for body in root.findall(f"{{{FB2_NS}}}body"):
        extract_toc(body, depth=0, result=entries)

    if not entries:
        print("No table of contents found (no titled sections).")
        return

    print("Table of Contents:")
    for depth, title in entries:
        indent = "  " * depth
        marker = "—" if depth > 0 else "•"
        print(f"{indent}{marker} {title}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(f"Usage: python {sys.argv[0]} <file.fb2>")
        sys.exit(1)
    main(sys.argv[1])
