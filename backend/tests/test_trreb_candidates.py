"""Exercise archived report contracts with synthetic PDF text and public aggregates."""
import json
from contextlib import closing
from urllib.error import URLError

import pytest

from etl import trreb_candidates as candidates
from etl.pilot_trreb import EXPECTED
from etl.trreb_history import resale_page
from etl.trreb_rental import expected_rental_areas, rental_rows


class Page:
    width, height = 1650, 1290

    def __init__(self, lines):
        self.lines = lines
        self.chars = []

    def crop(self, _):
        return self

    def extract_text(self):
        return '\n'.join(self.lines)


def test_market_watch_large_layout_checks_headings_units_and_period():
    header = ('AreaDerived Sales Dollar Volume Average Price Median Price New Lis\x00ngs SNLR Trend '
              'Ac\x00ve Lis\x00ngs Mos Inv (Trend) Avg. SP/LP Avg. LDOM Avg. PDOM')
    rows = [name + ' 1 $900,000 $900,000 $900,000 2 51.0% 4 2.4 98% 6 10' for name in sorted(EXPECTED)]
    page = Page(['Board', 'ALL TRREB AREAS All Home types, November 2026', 'Areas', header,
                 *rows, 'Market Watch November 2026 3', 'Copyright'])
    result = resale_page(page, '2026-11')
    assert len(result) == 41
    assert result[0]['listing_days'] == 6 and result[0]['property_days'] == 10
    with pytest.raises(ValueError, match='summary'):
        resale_page(page, '2026-10')
    page.lines[3] = header.replace('LDOM', 'PDOM')
    with pytest.raises(ValueError, match='summary'):
        resale_page(page, '2026-11')


def test_quarterly_studio_layout_ignores_overprinted_labels_preserves_nulls():
    page = Page(['Board', 'ALL TRREB AREAS Apartments, 2026 Q3',
                 'All Apartments Studio One Bedroom Two Bedroom Three Bedroom',
                 'Areas', 'AreaDerived Listed Leased' + ' Leased Avg. Rent' * 4,
                 'Rental Market Report 2026 Q3 2', 'Copyright'])
    for index, name in enumerate(sorted(EXPECTED)):
        label = name.replace('ff', '\ufb00').replace('ti', '\x00')
        cells = [(233, label), (575, '0'), (720, 'NaN'), (860, '2'), (995, '$2,490'),
                 (1130, '0'), (1410, '0'), (32, label), (310, '4'), (445, '2')]
        page.chars.extend({'top': 190 + index * 25, 'x0': x, 'text': s} for x, s in cells)
    rows = rental_rows(page, '2026-Q3')
    assert {r['source_area'] for r in rows} == EXPECTED
    assert all(r['total_listed'] == 4 and r['total_leased'] == 2 for r in rows)
    assert all(r['bedrooms'][0]['quality'] == 'no_transactions' for r in rows)
    assert all(r['bedrooms'][0]['average_rent'] is None for r in rows)
    assert all(r['bedrooms'][1]['average_rent'] == 2490 for r in rows)
    with pytest.raises(ValueError, match='quarter'):
        rental_rows(page, '2026-Q2')
    page.chars[-1]['text'] = '5'
    with pytest.raises(ValueError, match='do not sum'):
        rental_rows(page, '2026-Q3')
    page.chars[-1]['text'] = '2'
    page.lines = [line.replace('2026 Q3', '2026 Q4') for line in page.lines]
    assert len(rental_rows(page, '2026-Q4', candidate=True)) == 41
    with pytest.raises(ValueError, match='Unreviewed'):
        rental_rows(page, '2026-Q4')


def test_absent_and_zero_are_different():
    assert 'Scugog' not in expected_rental_areas('2026-Q1')
    assert 'Scugog' in expected_rental_areas('2026-Q2')
    assert 'Brock' not in expected_rental_areas('2026-Q2')
    assert 'Brock' in expected_rental_areas('2026-Q3')
    with pytest.raises(ValueError, match='Unreviewed'):
        expected_rental_areas('2026-Q4')


def test_reconciliation_requires_complete_groups_and_checks_grand_total():
    rows = {area: {'total_listed': 0, 'total_leased': 0} for area in EXPECTED}
    rows['York Region']['total_listed'] = 1
    del rows['Georgina']
    rows['Halton Region']['total_leased'] = 3
    rows['Oakville']['total_leased'] = 2
    rows['All TRREB Areas']['total_listed'] = 1
    warnings = candidates.rental_warnings(rows)
    assert set(warnings) == {'Halton Region', 'All TRREB Areas'}
    assert warnings['Halton Region'] == [{'area': 'Halton Region', 'field': 'total_leased',
                                          'reported': 3, 'children_sum': 2, 'difference': 1}]
    assert warnings['All TRREB Areas'][0]['difference'] == -3
    rows['Milton']['total_leased'] = None
    assert 'Halton Region' not in candidates.rental_warnings(rows)


def test_live_page_completes_archive_and_conflicting_link_is_rejected(monkeypatch):
    archive = candidates.ARCHIVES['resale']
    pages = {archive: b'<a href="/mw2010.pdf">October</a>',
             archive.rstrip('/').rsplit('/', 1)[0] + '/': b'<a href="mw2011.pdf">November</a>'}
    monkeypatch.setattr(candidates, 'download', pages.__getitem__)
    found = candidates.discover('resale')
    assert found['2020-11'] == 'https://trreb.ca/market-data/market-watch/mw2011.pdf'
    assert found['2020-10'] == 'https://trreb.ca/mw2010.pdf'
    pages[archive] += b'<a href="/different/mw2011.pdf">November</a>'
    with pytest.raises(ValueError, match='Conflicting'):
        candidates.discover('resale')


def test_scan_checks_existing_and_changed_reports_without_replacing_vintages(tmp_path, monkeypatch):
    data = b'%PDF-original'
    sha = candidates.digest(data)
    pins = {'resale': {'2020-01': sha, '2020-02': sha, '2020-03': sha}}
    old = tmp_path / candidates.artifact('resale', '2020-02', sha)
    old.write_bytes(data)
    links = {p: candidates.source_url('resale', p) for p in ('2020-01', '2020-02', '2020-04')}
    monkeypatch.setattr(candidates, 'discover', lambda _: links)
    monkeypatch.setattr(candidates.time, 'sleep', lambda _: None)
    monkeypatch.setattr(candidates, 'download', lambda url: data if url == links['2020-01'] else b'%PDF-new')
    changes = candidates.scan(pins, tmp_path)
    assert [(period, status) for _, period, status, _ in changes] == [
        ('2020-02', 'revised report or URL'), ('2020-03', 'missing link'), ('2020-04', 'new report')]
    assert old.read_bytes() == data and pins['resale']['2020-02'] == sha
    assert len(list(tmp_path.glob('resale-2020-02-*.pdf'))) == 2
    monkeypatch.setattr(candidates, 'download', lambda _: b'<html>temporary error</html>')
    with pytest.raises(ValueError, match='Invalid PDF'):
        candidates.scan(pins)


def test_temporary_network_failure_retries_with_bound(monkeypatch):
    calls = []
    monkeypatch.setattr(candidates.time, 'sleep', calls.append)

    def fail(_):
        raise URLError('offline')

    monkeypatch.setattr(candidates, 'fetch', fail)
    with pytest.raises(URLError):
        candidates.download('https://trreb.ca/')
    assert calls == [2, 4]


def test_changed_quarter_is_staged_once_and_only_counts_leave_temp_directory(monkeypatch):
    paths = []
    original, replacement = b'%PDF-original', b'%PDF-revision'
    pins = {'rental': {'2020-Q1': candidates.digest(original), '2020-Q2': candidates.digest(original)}}
    links = {q: candidates.source_url('rental', q) for q in ('2020-Q1', '2020-Q2', '2020-Q3')}

    def parse(path, period, *, candidate):
        paths.append(path)
        assert candidate and path.read_bytes() == replacement
        if period == '2020-Q3':
            raise ValueError('Untrusted PDF text must not enter the summary')
        return [{'source_area': name, 'total_listed': 0, 'total_leased': 0} for name in EXPECTED]

    monkeypatch.setattr(candidates, 'parse_rental', parse)
    monkeypatch.setattr(candidates, 'discover', lambda _: links)
    monkeypatch.setattr(candidates, 'download', lambda url: original if url == links['2020-Q1'] else replacement)
    monkeypatch.setattr(candidates.time, 'sleep', lambda _: None)
    changes = candidates.scan(pins, inspect=True)
    assert len(changes) == len(paths) == 2
    assert changes[0][1] == '2020-Q2' and '41 area rows, 25/25 municipalities, 0 total warnings' in changes[0][2]
    assert 'unsupported layout' in changes[1][2] and 'Untrusted' not in str(changes)
    assert all(not path.parent.exists() for path in paths)
    assert pins['rental']['2020-Q2'] == candidates.digest(original)


def test_public_archives_preserve_coverage_and_warn_about_source_totals():
    candidates.verify(candidates.DATA)
    path = candidates.DATA / candidates.FILES['rental']
    archive = json.loads(path.read_text(encoding='utf-8'))
    rows = archive['observations']
    assert len(rows) == 661
    all_areas = {name for name, _ in candidates.MUNICIPALITIES.values()}
    gaps = {period: all_areas - {r['source_area'] for r in rows if r['period'] == period}
            for period in candidates.read_pins()['rental']}
    assert {p: names for p, names in gaps.items() if names} == {
        '2025-Q1': {'Brock', 'Georgina', 'Scugog', 'Uxbridge'},
        '2025-Q2': {'Brock', 'Georgina', 'Scugog'},
        '2025-Q3': {'Brock', 'Scugog'}, '2025-Q4': {'Brock', 'Scugog'},
        '2026-Q1': {'Brock', 'Scugog'}, '2026-Q2': {'Brock'},
    }
    assert {r['source_area'] for r in rows if r['warnings']} == {'Oakville', 'Milton', 'Burlington', 'Halton Hills'}
    assert {r['period'] for r in rows if r['warnings']} == {'2024-Q4'}
    flagged = [r for r in rows if r['warnings']]
    for field, total, delta in [('total_listed', 1272, 100), ('total_leased', 474, 11)]:
        for row in flagged:
            assert {'area': 'Halton Region', 'field': field, 'reported': total,
                    'children_sum': sum(r[field] for r in flagged), 'difference': delta} in row['warnings']
    assert all('raw_average_rent' not in b for row in rows for b in row['bedrooms'])
    pins = candidates.read_pins()
    rows[0]['total_listed'] += 1
    archive['source_release'] = candidates.fingerprint(rows)
    with pytest.raises(ValueError, match='approved'):
        candidates.verify_archive('rental', archive, pins)
    rows[0] = rows[1]
    with pytest.raises(ValueError, match='repeated'):
        candidates.verify_archive('rental', archive, pins)


def test_extract_refuses_incomplete_snapshot_and_existing_output(tmp_path):
    with closing(candidates.connect(tmp_path / 'empty.sqlite')) as db:
        with pytest.raises(ValueError, match='Missing reports'):
            candidates.extracts(db, candidates.read_pins(), {'observations': []})
    with pytest.raises(FileExistsError):
        candidates.build(tmp_path, tmp_path)
