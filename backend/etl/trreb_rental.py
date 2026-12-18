"""Separate quarterly MLS apartment-lease importer, never CMHC rental stock."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from unicodedata import normalize

from .pilot_trreb import EXPECTED, GROUPS, number
from .trreb_history import connect
from .trreb_tables import glyph_rows, legacy_rows
from .trreb_parser_version import parser_version

BEDROOMS = ('bachelor', 'one', 'two', 'three')


def rental_warnings(areas):
    """Compare complete groups only. An omitted area cannot be treated as zero."""
    warnings = {}
    for parent, children in {**GROUPS, 'All TRREB Areas': list(GROUPS)}.items():
        if parent not in areas or not set(children).issubset(areas):
            continue
        for field in ('total_listed', 'total_leased'):
            reported = areas[parent][field]
            counts = [areas[child][field] for child in children]
            if reported is None or None in counts:
                continue
            subtotal = sum(counts)
            if reported != subtotal:
                warnings.setdefault(parent, []).append({
                    'area': parent, 'field': field, 'reported': reported,
                    'children_sum': subtotal, 'difference': reported - subtotal,
                })
    return warnings


def validate_apartment_row(name, listed, leased, bedrooms):
    """Check both staged and published counts, including zero and absent rents."""
    if any(type(n) is not int or n < 0 for n in (listed, leased)):
        raise ValueError(f'Missing or invalid listed/leased counts: {name}')
    if tuple(b['bedroom'] for b in bedrooms) != BEDROOMS:
        raise ValueError(f'Unexpected bedroom categories: {name}')
    counts = []
    for cell in bedrooms:
        count, rent = cell['leased'], cell['average_rent']
        if type(count) is not int or count < 0:
            raise ValueError(f'Missing or invalid bedroom lease count: {name}')
        if rent is not None and (type(rent) is not int or rent <= 0 or not count):
            raise ValueError(f'Invalid rent or rent shown without transactions: {name}')
        quality = 'no_transactions' if count == 0 else 'missing' if rent is None else 'reported'
        if cell['quality'] != quality:
            raise ValueError(f'Inconsistent bedroom rent quality: {name}')
        counts.append(count)
    if sum(counts) != leased:
        raise ValueError(f'Bedroom lease counts do not sum: {name}')


def expected_rental_areas(period):
    """Missing rows are not zero transactions. Review each new quarter."""
    if not re.fullmatch(r'202[0-5]-Q[1-4]|2026-Q[1-3]', period):
        raise ValueError('Unreviewed rental period')
    omitted = set()
    if period.startswith('2025') or period in {'2026-Q1', '2026-Q2'}:
        omitted = {'Adjala-Tosorontio', 'Brock', 'Essa', 'Scugog'}
        if period == '2026-Q2':
            omitted.remove('Scugog')
        if period in {'2025-Q1', '2025-Q2'}:
            omitted.add('Georgina')
        if period == '2025-Q1':
            omitted.add('Uxbridge')
    return EXPECTED - omitted


def _studio_rows(page, text, period):
    """Read the 2026 Q3 export with two overlapping area labels."""
    lines = text.splitlines()
    label = period.replace('-', ' ')
    if (period < '2026-Q3' or len(lines) < 7 or lines[1:3] != [
            f'ALL TRREB AREAS Apartments, {label}',
            'All Apartments Studio One Bedroom Two Bedroom Three Bedroom']
            or not lines[4].endswith(' Leased' + ' Leased Avg. Rent' * 4)
            or lines[-2] != f'Rental Market Report {label} 2'):
        raise ValueError('Unknown apartment report or quarter')
    # Keep stream order. The second area label overlaps the listed count
    # and precedes the leftmost area label in the PDF paint order.
    bands = {}
    for c in page.chars:
        if 188 < c['top'] < 1236:
            bands.setdefault(round(c['top'], 1), []).append(c)
    rows = []
    for chars in bands.values():
        label = ''.join(c['text'] for c in chars if c['x0'] < 210).replace('\x00', 'ti')
        name = normalize('NFKC', label)  # printed ff/fi ligatures
        numeric = [c for c in chars if c['x0'] >= 520]
        last_label = max(i for i, c in enumerate(chars) if c['x0'] < 210)
        numeric.extend(c for c in chars[last_label+1:] if 210 <= c['x0'] < 520)
        cells = []
        for i in range(10):
            value = ''.join(c['text'] for c in numeric if 246 + 137*i <= c['x0'] < 246 + 137*(i+1))
            cells.append('' if value == 'NaN' else value)
        if not all(cells[i] for i in (0, 1, 2, 4, 6, 8)):
            raise ValueError(f'Missing apartment counts: {name}')
        rows.append((name, cells))
    return rows


def rental_rows(page, period, *, candidate=False):
    match = re.fullmatch(r'(20\d{2})-Q([1-4])', period)
    if not match:
        raise ValueError('Expected quarterly period')
    year, quarter = match.groups()
    text = page.extract_text() or ''
    header = (page.crop((0, 0, page.width, 78)).extract_text() or '').upper()
    label = f'{("FIRST", "SECOND", "THIRD", "FOURTH")[int(quarter)-1]} QUARTER {year}'
    if (page.width, page.height) == (1650, 1290):
        table = _studio_rows(page, text, period)
    elif not (f'APARTMENTS, {year} Q{quarter}' in header or f'APARTMENTS, {label}' in header) or 'SUMMARY OF RENTAL TRANSACTIONS' not in header:
        raise ValueError('Wrong rental universe or quarter')
    elif not all(column in text for column in ('Total Listed', 'Total Leased', 'Bachelor', 'Bedroom', 'Lease Rate')):
        raise ValueError('Unexpected rental columns')
    elif ('TREB Total' in text or 'TRREB Total' in text) and 790 <= page.width <= 843 and abs(page.height-612)<1:
        table = legacy_rows(page, 10)
    elif abs(page.width - 792) < 1 and abs(page.height - 612) < 1:
        table = glyph_rows(page, 92.16, 67.1, 10, 114, overprinted=True)
    elif 835 <= page.width <= 843 and abs(page.height - 612) < 1:
        table = legacy_rows(page, 10)
    else:
        raise ValueError('Unsupported rental page dimensions')
    names = {name for name, _ in table}
    if not set(GROUPS).issubset(names) or 'All TRREB Areas' not in names:
        raise ValueError('Missing rental regional totals')
    # The scheduled inspector can report a new quarter's observed coverage
    # before its exact omissions have been reviewed for the staging database.
    if len(table) != len(names) or not names <= EXPECTED or (not candidate and names != expected_rental_areas(period)):
        raise ValueError(f'Unreviewed rental area coverage for {period}')
    rows = []
    for name, cells in table:
        listed, leased = (number(c or '-', 'sales') for c in cells[:2])
        bedrooms = []
        for i, bedroom in enumerate(BEDROOMS):
            count = number(cells[2 + i*2] or '-', 'sales')
            raw_rent = number(cells[3 + i*2] or '-', 'average_price')
            # Zero transactions cannot support an observed average rent.
            if count == 0 and raw_rent:
                raise ValueError(f'Rent reported without transactions: {name}')
            rent = None if count == 0 else raw_rent
            bedrooms.append({'bedroom': bedroom, 'leased': count, 'average_rent': rent,
                             'raw_average_rent': raw_rent,
                             'quality': 'no_transactions' if count == 0 else 'missing' if rent is None else 'reported'})
        validate_apartment_row(name, listed, leased, bedrooms)
        rows.append({'source_area': name, 'total_listed': listed, 'total_leased': leased, 'bedrooms': bedrooms})
    return rows


def parse_rental(path, period, *, candidate=False):
    import pdfplumber
    with pdfplumber.open(path) as document:
        return rental_rows(document.pages[1], period, candidate=candidate)


def import_rental(db, root, entry):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS rental (
            report_id INTEGER REFERENCES reports(id), source_area TEXT NOT NULL,
            total_listed INTEGER CHECK(total_listed>=0), total_leased INTEGER CHECK(total_leased>=0),
            PRIMARY KEY(report_id,source_area));
        CREATE TABLE IF NOT EXISTS rental_bedrooms (
            report_id INTEGER, source_area TEXT, bedroom TEXT CHECK(bedroom IN ('bachelor','one','two','three')),
            leased INTEGER CHECK(leased>=0), average_rent INTEGER CHECK(average_rent>=0),
            raw_average_rent INTEGER CHECK(raw_average_rent>=0), quality TEXT NOT NULL,
            PRIMARY KEY(report_id,source_area,bedroom),
            FOREIGN KEY(report_id,source_area) REFERENCES rental(report_id,source_area));
    ''')
    path = (root / entry['file']).resolve()
    if not path.is_relative_to(root.resolve()) or hashlib.sha256(path.read_bytes()).hexdigest() != entry['sha256']:
        raise ValueError('Invalid source artifact')
    rows, error = [], None
    try:
        rows = parse_rental(path, entry['period'])
    except Exception as exc:
        error = str(exc) or type(exc).__name__
    with db:
        db.execute('''INSERT INTO reports(family,period,sha256,source_url,local_file,retrieved_at,parsed_at,source_page,status,error,parser_version)
            VALUES ('rental',?,?,?,?,?,?,2,?,?,?) ON CONFLICT(family,period,sha256) DO UPDATE SET
            parsed_at=excluded.parsed_at,status=excluded.status,error=excluded.error,parser_version=excluded.parser_version''',
            (entry['period'], entry['sha256'], entry['source_url'], entry['file'], entry['retrieved_at'],
             datetime.now(timezone.utc).isoformat(), 'failed' if error else 'validated', error, parser_version('rental')))
        report_id = db.execute("SELECT id FROM reports WHERE family='rental' AND period=? AND sha256=?", (entry['period'], entry['sha256'])).fetchone()[0]
        db.execute('DELETE FROM rental_bedrooms WHERE report_id=?', (report_id,))
        db.execute('DELETE FROM rental WHERE report_id=?', (report_id,))
        if not error:
            for row in rows:
                db.execute('INSERT INTO rental VALUES (?,?,?,?)', (report_id,row['source_area'],row['total_listed'],row['total_leased']))
                for b in row['bedrooms']:
                    db.execute('INSERT INTO rental_bedrooms VALUES (?,?,?,?,?,?,?)',
                               (report_id,row['source_area'],*(b[k] for k in ('bedroom','leased','average_rent','raw_average_rent','quality'))))
    return error or f'validated ({len(rows)} areas)'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    args = parser.parse_args()
    entries = json.loads((args.root / 'rental-downloads.json').read_text())
    with connect(args.root / 'trreb.sqlite') as db:
        for entry in entries:
            if entry['status'] == 'downloaded':
                print(entry['period'], import_rental(db, args.root, entry), flush=True)
        statuses = db.execute("SELECT status,count(*) FROM reports WHERE family='rental' GROUP BY status").fetchall()
        print(statuses)
    return int(any(e['status'] != 'downloaded' for e in entries) or any(s != 'validated' for s, _ in statuses))


if __name__ == '__main__':
    raise SystemExit(main())
