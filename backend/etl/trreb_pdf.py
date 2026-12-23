"""Read positioned text from TRREB reports without rendering PDF images."""
from dataclasses import dataclass
from pathlib import Path

# The 2026 reports use single glyphs for Stouffville, Dufferin and Innisfil.
LIGATURES = str.maketrans({'\ufb00': 'ff', '\ufb01': 'fi'})


@dataclass
class ReportPage:
    width: float
    height: float
    chars: list[dict]

    def crop(self, box):
        """Keep glyphs intersecting a heading band, preserving paint order."""
        left, top, right, bottom = box
        return ReportPage(self.width, self.height, [
            c for c in self.chars
            if c['x0'] < right and c['x1'] > left and c['top'] < bottom and c['bottom'] > top
        ])

    def extract_text(self):
        """Read the horizontal headings and the clean single-layer tables.

        The reviewed reports have less than three points of variation inside
        a line or word. Overprinted tables use the unsorted glyphs directly.
        """
        lines = []
        for glyph in sorted(self.chars, key=lambda c: c['top']):
            if not lines or glyph['top'] - lines[-1][0]['top'] > 3:
                lines.append([])
            lines[-1].append(glyph)
        result = []
        for line in lines:
            letters = []
            previous = None
            for glyph in sorted(line, key=lambda c: c['x0']):
                if previous is not None and glyph['x0'] - previous > 3:
                    letters.append(' ')
                letters.append(glyph['text'])
                previous = glyph['x1']
            text = ' '.join(''.join(letters).split())
            if text:
                result.append(text.translate(LIGATURES))
        return '\n'.join(result)


def report_pages(path: Path, number: int | None = None):
    """Read all pages, or just the one-based page selected by a reviewed layout."""
    # These imports belong to the optional offline job. Serving the reviewed
    # extracts and checking their signatures require no PDF dependencies.
    from pdfminer.converter import PDFPageAggregator
    from pdfminer.layout import LTChar, LTContainer
    from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
    from pdfminer.pdfpage import PDFPage

    def glyphs(node, height):
        for item in node:
            if isinstance(item, LTChar):
                yield {'text': item.get_text(), 'size': item.size, 'x0': item.x0, 'x1': item.x1,
                       'top': height - item.y1, 'bottom': height - item.y0}
            elif isinstance(item, LTContainer):
                yield from glyphs(item, height)

    manager = PDFResourceManager()
    with Path(path).open('rb') as source, PDFPageAggregator(manager, laparams=None) as device:
        interpreter = PDFPageInterpreter(manager, device)
        for position, page in enumerate(PDFPage.get_pages(source), start=1):
            if number is not None and position != number:
                continue
            interpreter.process_page(page)
            layout = device.get_result()
            yield ReportPage(layout.width, layout.height, list(glyphs(layout, layout.height)))
            if number is not None:
                return


def report_page(path: Path, number: int) -> ReportPage:
    selected = list(report_pages(path, number))
    if not selected:
        raise ValueError(f'Missing TRREB report page {number}')
    return selected[0]
