# Backend dependency locks

Production and CI use CPython 3.12. The runtime and development locks must include dependencies
for Linux deployment and Windows development. Uvicorn's `standard` extra requires
`uvloop` on CPython Linux, even though Windows does not install it. A Windows-only
`pip-compile` run omits that dependency; a passing base-version check or `pip check`
does not validate requested extras.

The canonical pairs are `requirements.in` / `requirements.txt` and
`requirements-dev.in` / `requirements-dev.txt`. The `.txt` files remain fully
hashed locks. The development compiler input includes the runtime lock as a
constraint. `backend/.python-version` declares the supported Python 3.12 series.
The optional Linux PDF extractor uses a third, independent hashed lock in
`backend/requirements-trreb.txt`. Keep all three files in `backend/` so the
same GitHub scan and cache key cover them. When the reader lived in `etl/`,
the parent and child scans could report different versions of the same file.

Generate portable hash locks using **uv 0.13.7**, installed in a separate tooling
environment. From the repository root:

```sh
python -m pip install uv==0.13.7
uv pip compile backend/requirements.in --universal --python-version 3.12 --generate-hashes --no-strip-markers --index-url https://pypi.org/simple --output-file backend/requirements.txt
uv pip compile backend/requirements-dev.in --universal --python-version 3.12 --generate-hashes --no-strip-markers --index-url https://pypi.org/simple --output-file backend/requirements-dev.txt
```

Existing pins are retained unless inputs require a change or an explicit
`--upgrade-package` is supplied. Generate the runtime lock first: the development
input constrains its runtime packages to that lock. Review conditional packages
and hashes along with version changes. Do not replace universal resolution with
host-only compilation or manually remove foreign-platform entries. Universal
resolution can emit markers for other platforms/interpreters; it does not extend
the project's tested support beyond CPython 3.12 on Linux and Windows.

After installing the development lock with `python -m pip install --require-hashes
-r backend/requirements-dev.txt`, run:

```sh
python backend/scripts/check_dependency_locks.py
python -m pip check
pip-audit --require-hashes -r backend/requirements.txt
pip-audit --require-hashes -r backend/requirements-dev.txt
python -m pytest backend/tests
```

The checker validates input ranges, runtime/development parity and the installed
dependency graph, including requested and transitive extras. It rejects missing
lock entries even when an unrelated installed package happens to satisfy them.
Run it natively on each target OS; Windows metadata cannot prove Linux wheel
compatibility. Linux backend CI and the Windows dependency job run this checker
after hashed installs. The regression suite includes the previously missed
Linux-only Uvicorn dependency and checks which manifests the update policy
covers. Keep native CI and the production image check even when cross-platform
wheel downloads succeed.

Dependabot scans the three installed locks. The version update configuration
excludes just the two compiler inputs to avoid triggering a Linux-only
`pip-compile` rebuild. Check the next proposal for a small diff with intact
markers. Review the hashes, input ranges, shared versions and both native jobs
before merging. If a proposal drops a platform or crosses an input bound,
review the upstream changes and regenerate both locks with the commands above.
Only widen bounds deliberately.

The optional TRREB reader uses positioned text from `pdfminer.six`. Keep its
image extra disabled. On December 23 the [GitHub advisory](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9)
and [PyPI data](https://pypi.org/pypi/pillow/13.0.0/json) listed no patched
release for CVE-2026-137940. The old [PDF wrapper](https://pypi.org/pypi/pdfplumber/0.11.11/json)
required Pillow and a rendering library. Removing that wrapper eliminated
both dependencies while retaining the same locked text decoder.

Use a clean CPython 3.12 Linux x86-64 environment to check the optional
reader. From `backend`, run

```sh
python -m pip install --only-binary=:all: --require-hashes -r requirements-trreb.txt
python -m unittest discover -s tests -p test_trreb_pdf.py -v
```

Both tests must run, including the generated two-page PDF. The audit of
the runtime, development and reader locks remains mandatory. Changes to
the reader or its lock invalidate extraction fingerprints. Rebuild the
[historical archive](phase4-trreb.md) with the backend dependencies present
and examine any differences, even after a transitive dependency update.

The December 23 review fetched the 110 pinned reports and compared two
isolated builds, one with each reader. The 116 tables contained identical
values across 3,649 resale rows, 1,081 rental rows, 4,324 bedroom rows and
32 quality findings. The comparison excluded timestamps and reader
fingerprints. All 1,950 historical resale observations matched the reviewed
archive. The 2026 resale and full rental exports were byte-identical to
the published files. All three dependency audits passed on Linux.

Python minor/major Docker upgrades and Node type majors beyond the Node 22
runtime require a deliberate compatibility migration rather than an automatic
version bump. CodeQL init/analyze updates are grouped so their versions stay equal.

References: [Uvicorn 0.54.0 metadata](https://pypi.org/pypi/uvicorn/0.54.0/json),
[uv universal resolution](https://docs.astral.sh/uv/concepts/resolution/),
[pip-tools cross-environment guidance](https://github.com/jazzband/pip-tools#cross-environment-usage-of-requirementsinrequirementstxt-and-pip-compile),
[Dependabot file discovery](https://github.com/dependabot/dependabot-core/blob/main/python/lib/dependabot/python/shared_file_fetcher.rb),
[Dependabot lock pairing](https://github.com/dependabot/dependabot-core/blob/main/python/lib/dependabot/python/pip_compile_file_matcher.rb),
[Dependabot pip-compile updater](https://github.com/dependabot/dependabot-core/blob/main/python/lib/dependabot/python/file_updater/pip_compile_file_updater.rb).
