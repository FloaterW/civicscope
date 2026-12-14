"""Review TRREB revisions and reproduce the approved municipal web extracts."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import tempfile
import time
from urllib.error import HTTPError, URLError

from app.services.trreb_preview import MUNICIPALITIES
from app.services.trreb_validation import GEOGRAPHY_NOTE
from .pilot_trreb import GROUPS, validate
from .trreb_archive import ARCHIVES, fetch, inventory
from .trreb_history import connect, import_report, parse_resale
from .trreb_annual import annual_rows, import_annual
from .trreb_rental import BEDROOMS, expected_rental_areas, import_rental, parse_rental
from .trreb_parser_version import parser_version


FILES = {'resale': 'trreb-resale-2026.json', 'rental': 'trreb-rental-2020-2026.json'}
BASELINE = 'trreb-resale-2020-2025.json'
DATA = Path(__file__).resolve().parents[2] / 'frontend' / 'data'
APPROVED = {
    'resale': 'dd00d52a827043e23e7a5c92fbacda318b717a9c663524ce08a51af8e7df9505',
    'rental': '5e513495cc0c1c76d31b8b4ba8716d0db7693af6876cf55c4169405d7fff0bfc',
}
RENTAL_SOURCE = 'Source: Toronto Regional Real Estate Board (TRREB), Rental Market Report. MLS apartment leases.'
RENTAL_VINTAGE = 'Quarterly figures retain the selected report vintage. Omitted areas have no published row.'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def source_url(family, period):
    base = 'https://trreb.ca/wp-content/files/market-stats/'
    if family == 'resale':
        return f'{base}market-watch/mw{period[2:4]}{period[-2:]}.pdf'
    return f'{base}rental-reports/rental_report_{period[-2:]}-{period[:4]}.pdf'


def read_pins():
    pins = json.loads(Path(__file__).with_name('trreb_report_pins.json').read_text(encoding='utf-8'))
    expected = {
        'resale': {f'{y}-{m:02}' for y in range(2020, 2027) for m in range(1, 13)} - {'2026-12'},
        'rental': {f'{y}-Q{q}' for y in range(2020, 2027) for q in range(1, 5)} - {'2026-Q4'},
    }
    if set(pins) != set(expected) or any(set(pins[f]) != periods for f, periods in expected.items()):
        raise ValueError('Incomplete or unexpected selection of reports')
    hashes = [sha for reports in pins.values() for sha in reports.values()]
    if len(hashes) != len(set(hashes)) or any(not re.fullmatch('[0-9a-f]{64}', sha) for sha in hashes):
        raise ValueError('Duplicate or malformed report fingerprints')
    return pins


def rental_warnings(areas):
    warnings = {}
    for parent, children in GROUPS.items():
        if not set(children) <= areas.keys():
            continue
        for field in ('total_listed', 'total_leased'):
            reported = areas[parent][field]
            subtotal = sum(areas[child][field] for child in children)
            if reported != subtotal:
                warnings.setdefault(parent, []).append({
                    'area': parent, 'field': field, 'reported': reported,
                    'children_sum': subtotal, 'difference': reported - subtotal,
                })
    return warnings


def rental_observations(db, report):
    report_id = report['id']
    areas = {r['source_area']: r for r in db.execute('SELECT * FROM rental WHERE report_id=?', (report_id,))}
    if set(areas) != expected_rental_areas(report['period']):
        raise ValueError('Unexpected rental table coverage')
    warnings = rental_warnings(areas)
    for geoid, (area, parent) in sorted(MUNICIPALITIES.items()):
        if area not in areas:
            continue
        bedrooms = {r['bedroom']: dict(r) for r in db.execute(
            'SELECT bedroom,leased,average_rent,quality FROM rental_bedrooms WHERE report_id=? AND source_area=?',
            (report_id, area))}
        if set(bedrooms) != set(BEDROOMS):
            raise ValueError('Incomplete apartment bedroom table')
        yield {
            'geoid': geoid, 'source_area': area, 'period': report['period'],
            'period_type': 'quarter', 'property_type': 'Apartments',
            'total_listed': areas[area]['total_listed'], 'total_leased': areas[area]['total_leased'],
            'bedrooms': [bedrooms[b] for b in BEDROOMS],
            'source_url': report['source_url'], 'source_page': report['source_page'],
            'source_sha256': report['sha256'], 'warnings': warnings.get(parent, []),
            'geography_note': GEOGRAPHY_NOTE, 'vintage_note': RENTAL_VINTAGE, 'attribution': RENTAL_SOURCE,
        }


def fingerprint(rows):
    return digest(json.dumps(rows, sort_keys=True, separators=(',', ':'), allow_nan=False).encode())


def extracts(db, pins, baseline):
    from .trreb_release import _payload

    db.row_factory = sqlite3.Row
    if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok' or db.execute('PRAGMA foreign_key_check').fetchone():
        raise ValueError('Database integrity or foreign key check failed')
    expected = {(family, p): sha for family, periods in pins.items() for p, sha in periods.items()}
    expected.update({('resale_annual', p[:4]): sha for p, sha in pins['resale'].items() if p.endswith('-12')})
    rows = {'resale': [], 'rental': []}
    previous = []
    for report in db.execute('SELECT * FROM reports ORDER BY family,period'):
        family, period = report['family'], report['period']
        url = source_url('resale', period + '-12') if family == 'resale_annual' else source_url(family, period)
        if (expected.pop((family, period), None) != report['sha256'] or report['source_url'] != url
                or report['status'] != 'validated' or report['error']
                or report['parser_version'] != parser_version(family)
                or report['source_page'] != {'rental': 2, 'resale': 3, 'resale_annual': 5}[family]):
            raise ValueError(f'Unapproved report, page or vintage in database: {period}')
        if family == 'rental':
            rows['rental'].extend(rental_observations(db, report))
        else:
            destination = previous if period < '2026' else rows['resale']
            destination.extend(_payload(db, report, geoid, *pair) for geoid, pair in sorted(MUNICIPALITIES.items()))
    if expected or previous != baseline['observations']:
        raise ValueError('Missing reports or historical resale mismatch')
    return {family: {'schema_version': 1, 'source_release': fingerprint(values), 'observations': values}
            for family, values in rows.items()}


def write_extracts(data, output):
    output.mkdir(parents=True, exist_ok=True)
    for family, archive in data.items():
        body = ',\n'.join(json.dumps(r, ensure_ascii=False, separators=(',', ':')) for r in archive['observations'])
        text = ('{"schema_version":1,"source_release":"' + archive['source_release']
                + '","observations":[\n' + body + '\n]}\n')
        path = output / FILES[family]
        with path.open('x', encoding='utf-8', newline='\n') as handle:
            handle.write(text)
        print(path, len(archive['observations']), archive['source_release'], digest(text.encode()))


def verify_archive(family, archive, pins):
    if (set(archive) != {'schema_version', 'source_release', 'observations'}
            or type(archive['schema_version']) is not int or archive['schema_version'] != 1):
        raise ValueError('Unexpected archive schema')
    rows = archive['observations']
    expected = {(period, geoid) for period in pins[family]
                for geoid, (area, _) in MUNICIPALITIES.items()
                if (area in expected_rental_areas(period) if family == 'rental' else period.startswith('2026-'))}
    for row in rows:
        key = period, geoid = row['period'], row['geoid']
        if key not in expected or row['source_area'] != MUNICIPALITIES[geoid][0]:
            raise ValueError('Unexpected or repeated reporting area')
        expected.remove(key)
        if (row['source_sha256'] != pins[family][period] or row['source_url'] != source_url(family, period)
                or row['source_page'] != (2 if family == 'rental' else 3)):
            raise ValueError('Unexpected source URL, report fingerprint or page')
        if family == 'rental':
            if tuple(b['bedroom'] for b in row['bedrooms']) != BEDROOMS:
                raise ValueError('Unexpected bedroom categories')
            counts = [b['leased'] for b in row['bedrooms']]
            if None not in counts and sum(counts) != row['total_leased']:
                raise ValueError('Bedroom lease counts do not sum')
            for b in row['bedrooms']:
                if b['leased'] in (0, None) and b['average_rent'] is not None:
                    raise ValueError('Unobserved rent must be null')
    if expected:
        raise ValueError('Missing municipal observations')
    if archive['source_release'] != APPROVED[family] or fingerprint(rows) != APPROVED[family]:
        raise ValueError('Archive differs from approved observations')


def verify(data):
    pins = read_pins()
    path = data / BASELINE if (data / BASELINE).exists() else DATA / BASELINE
    original = json.loads(path.read_text(encoding='utf-8'))
    if (original['source_release'] != '253fbe7ac0c9668b08d60cc9034aaa9cf81cbc992273fe736e056c5f6148329d'
            or fingerprint(original['observations']) != '1439d88ddec20cbec4871d4ac5c0d76cf7a53d6acf10977e3cbebc878aed79ee'):
        raise ValueError('Historical resale archive changed')
    for row in original['observations']:
        period = row['period'] + ('-12' if row['period_type'] == 'year' else '')
        if pins['resale'][period] != row['source_sha256'] or row['source_url'] != source_url('resale', period):
            raise ValueError('Historical resale source mismatch')
    print(f'{BASELINE}: verified {len(original["observations"])} municipal observations')
    for family, name in FILES.items():
        archive = json.loads((data / name).read_text(encoding='utf-8'))
        verify_archive(family, archive, pins)
        print(f'{name}: verified {len(archive["observations"])} municipal observations')


def download(url):
    for attempt in range(3):
        try:
            return fetch(url)
        except (URLError, TimeoutError) as exc:
            if attempt == 2 or getattr(exc, 'code', 500) in (400, 401, 403, 404):
                raise
            time.sleep(2 ** (attempt + 1))


def discover(family):
    archive = ARCHIVES[family]
    current = archive.rstrip('/').rsplit('/', 1)[0] + '/'
    found = {}
    for url in (archive, current):
        links = inventory(download(url).decode('utf-8'), family, 2020, datetime.now(timezone.utc).year, base=url)
        if not links:
            raise ValueError(f'No recognized {family} links on {url}')
        for period, link in links.items():
            if found.get(period, link) != link:
                raise ValueError(f'Conflicting current and archived links for {period}')
            found[period] = link
    return found


def artifact(family, period, sha):
    return f'{family}-{period}-{sha}.pdf'


def inspect_pdf(family, period, data):
    """Emit counts only. Do not expose publisher-controlled text in Actions."""
    with tempfile.TemporaryDirectory(prefix='trreb-inspect-') as directory:
        path = Path(directory) / 'candidate.pdf'
        path.write_bytes(data)
        try:
            if family == 'rental':
                rows = parse_rental(path, period, candidate=True)
                areas = {r['source_area']: r for r in rows}
                issues = sum(map(len, rental_warnings(areas).values()))
            else:
                rows, _ = parse_resale(path, period)
                issues = len(validate(rows, collect_total_issues=True))
                areas = {r['source_area'] for r in rows}
        except (ImportError, OSError):
            raise
        except Exception:
            # Includes malformed publisher PDFs, new layouts and failed reconciliations.
            return 'unsupported layout or failed validation, manual review required'
        municipalities = sum(area in areas for area, _ in MUNICIPALITIES.values())
        note = f'{len(rows)} area rows, {municipalities}/25 municipalities, {issues} total warnings'
        if family == 'resale' and period.endswith('-12'):
            import pdfplumber
            try:
                with pdfplumber.open(path) as pdf:
                    annual = annual_rows(pdf.pages[4], period[:4])
                count = len(validate(annual, collect_total_issues=True))
                note += f', {len(annual)} year-end rows with {count} total warnings'
            except (ImportError, OSError):
                raise
            except Exception:
                note += ', year-end table requires review'
        return note


def scan(pins, cache=None, *, inspect=False):
    """Compare every selected report. A revision never replaces a reviewed digest."""
    changes = []
    if cache:
        cache.mkdir(parents=True, exist_ok=True)
    for family, selected in pins.items():
        found = discover(family)
        for period in sorted(found.keys() | selected.keys()):
            if period not in found:
                changes.append((family, period, 'missing link', None))
                continue
            url = found[period]
            try:
                data = download(url)
            except HTTPError as exc:
                if exc.code not in (404, 410):
                    raise
                changes.append((family, period, 'linked report unavailable', None))
                continue
            if not data.startswith(b'%PDF-'):
                if inspect:
                    changes.append((family, period, 'unexpected response, manual review required', None))
                    continue
                raise ValueError(f'Invalid PDF response for {period}')
            sha = digest(data)
            if cache:
                path = cache / artifact(family, period, sha)
                if not path.exists():
                    with path.open('xb') as handle:
                        handle.write(data)
                elif digest(path.read_bytes()) != sha:
                    raise ValueError(f'Corrupt local artifact for {period}')
            if sha != selected.get(period) or url != source_url(family, period):
                status = 'new report' if period not in selected else 'revised report or URL'
                if inspect:
                    status += ' — ' + inspect_pdf(family, period, data)
                changes.append((family, period, status, sha))
            time.sleep(.25)
    return changes


def build(cache, output):
    """Use only explicit pinned PDFs, never whichever version was downloaded last."""
    pins = read_pins()
    output.mkdir(parents=True, exist_ok=False)
    with closing(connect(output / 'trreb.sqlite')) as db:
        for family, periods in pins.items():
            for period, sha in sorted(periods.items()):
                filename = artifact(family, period, sha)
                retrieved = datetime.fromtimestamp((cache / filename).stat().st_mtime, timezone.utc)
                entry = {'family': family, 'period': period, 'sha256': sha, 'file': filename,
                         'source_url': source_url(family, period), 'retrieved_at': retrieved.isoformat()}
                if family == 'resale':
                    import_report(db, cache, entry)
                    if period.endswith('-12'):
                        import_annual(db, cache, entry)
                else:
                    import_rental(db, cache, entry)
                failure = db.execute("SELECT error FROM reports WHERE status='failed'").fetchone()
                if failure:
                    raise ValueError(f'Failed {period}: {failure[0]}')
        result = extracts(db, pins, json.loads((DATA / BASELINE).read_text(encoding='utf-8')))
    for family, archive in result.items():
        verify_archive(family, archive, pins)
    write_extracts(result, output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('verify').add_argument('--data', type=Path, default=DATA)
    check = commands.add_parser('scan')
    check.add_argument('--inspect', action='store_true', help='Parse new and changed reports in temporary storage')
    check.add_argument('--cache', type=Path)
    check.add_argument('--summary', type=Path)
    stage = commands.add_parser('build')
    stage.add_argument('--cache', type=Path, required=True)
    stage.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.command == 'verify':
        verify(args.data)
    elif args.command == 'build':
        build(args.cache, args.output)
    else:
        changes = scan(read_pins(), args.cache, inspect=args.inspect)
        lines = [f'TRREB review found {len(changes)} new, revised or missing reports.']
        lines.extend(f'- {family} {period} — {status} {sha or ""}' for family, period, status, sha in changes)
        print('\n'.join(lines))
        if args.summary:
            with args.summary.open('a', encoding='utf-8') as handle:
                handle.write('\n'.join(lines) + '\n')


if __name__ == '__main__':
    main()
