"""Content fingerprints invalidate cached extraction after parser changes."""
import hashlib
from pathlib import Path


def parser_version(family):
    # Extraction depends on the PDF reader as well as the local adapters.
    # Include its reviewed lock even on machines that only verify results.
    parser = Path(__file__)
    etl = parser.parent
    files = [parser, etl.parent / 'requirements-trreb.txt', etl / 'trreb_pdf.py',
             etl / 'pilot_trreb.py', etl / 'trreb_history.py']
    if family in {'rental', 'resale_annual'}:
        adapter = 'trreb_rental.py' if family == 'rental' else 'trreb_annual.py'
        files += [etl / 'trreb_tables.py', etl / adapter]
    elif family != 'resale':
        raise ValueError(f'Unsupported report family: {family}')
    digest = hashlib.sha256()
    for path in files:
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()
