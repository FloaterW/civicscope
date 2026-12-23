"""Exercise the optional text reader with a tiny, self-contained two-page PDF."""
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from etl.trreb_pdf import ReportPage, report_page, report_pages


def two_page_pdf():
    pages = [b'BT /F 10 Tf 20 580 Td (Cover) Tj ET',
             b'BT /F 10 Tf 20 580 Td (Market) Tj 75 0 Td (Watch) Tj ET\n'
             b'BT /F 7 Tf 90 500 Td (175) Tj -70 0 Td (Sales) Tj ET']
    objects = [
        b'<< /Type /Catalog /Pages 2 0 R >>',
        b'<< /Type /Pages /Count 2 /Kids [4 0 R 5 0 R] >>',
        b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
    ]
    for ref in (6, 7):
        objects.append(b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 792 612] '
                       b'/Resources << /Font << /F 3 0 R >> >> /Contents %d 0 R >>' % ref)
    for page in pages:
        objects.append(b'<< /Length %d >>\nstream\n' % len(page) + page + b'\nendstream')
    body = b'%PDF-1.4\n'
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(body))
        body += b'%d 0 obj\n' % i + obj + b'\nendobj\n'
    start = len(body)
    body += b'xref\n0 8\n0000000000 65535 f \n'
    for offset in offsets:
        body += b'%010d 00000 n \n' % offset
    return body + b'trailer\n<< /Size 8 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n' % start


class TestReportPage(unittest.TestCase):
    def test_text_groups_words_and_expands_the_reviewed_ligatures(self):
        cells = [
            dict(text='42', x0=90, x1=97, top=20, bottom=28),
            dict(text='Stou\ufb00ville', x0=20, x1=46, top=19, bottom=27),
            dict(text='Innis\ufb01l', x0=20, x1=55, top=5, bottom=13),
        ]
        page = ReportPage(100, 50, cells)
        self.assertEqual(page.extract_text(), 'Innisfil\nStouffville 42')
        self.assertEqual(page.crop((0, 0, 100, 18)).extract_text(), 'Innisfil')
        self.assertEqual(page.chars[0]['text'], '42')

    @unittest.skipUnless(find_spec('pdfminer'), 'Requires the optional TRREB reader lock')
    def test_pdf_glyph_order_page_selection_and_missing_page(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'report.pdf'
            path.write_bytes(two_page_pdf())
            full = list(report_pages(path))
            page = report_page(path, 2)
            self.assertEqual(len(full), 2)
            self.assertEqual(full[0].extract_text(), 'Cover')
            self.assertEqual(full[1], page)
            self.assertEqual((page.width, page.height), (792, 612))
            self.assertEqual(page.extract_text(), 'Market Watch\nSales 175')
            self.assertEqual(page.crop((0, 0, 792, 75)).extract_text(), 'Market Watch')
            # Numeric glyphs occur before the label in this PDF's paint order.
            self.assertEqual(''.join(c['text'] for c in page.chars if c['size'] == 7), '175Sales')
            with self.assertRaisesRegex(ValueError, 'Missing TRREB report page 3'):
                report_page(path, 3)
