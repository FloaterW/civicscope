from email.message import Message
from fnmatch import fnmatchcase
from importlib import metadata
from pathlib import Path
import shutil
from types import SimpleNamespace

import pytest
import yaml

from scripts.check_dependency_locks import validate_installed_closure, validate_lock, validate_portability


def test_committed_locks_satisfy_inputs_and_runtime_constraints():
    backend = Path(__file__).resolve().parents[1]
    assert validate_portability(backend) == []
    for name in ("requirements", "requirements-dev"):
        assert validate_lock(backend / f"{name}.in", backend / f"{name}.txt") == []
        assert validate_installed_closure(backend / f"{name}.in", backend / f"{name}.txt") == []


def test_host_only_lock_regressions_are_visible_on_either_runner(tmp_path):
    for name in ("requirements", "requirements-dev"):
        (tmp_path / f"{name}.in").write_text("uvicorn[standard]>=0.53\n", encoding="utf-8")
        (tmp_path / f"{name}.txt").write_text("uvicorn==0.56.0\nuvloop==0.23.0\n", encoding="utf-8")
    assert set(validate_portability(tmp_path)) == {
        "win32: requirements.txt must exclude uvloop",
        "win32: requirements-dev.txt must exclude uvloop",
        "win32: requirements.txt is missing tzdata",
        "win32: requirements-dev.txt is missing tzdata",
        "win32: requirements-dev.txt is missing colorama",
        "win32: requirements-dev.txt is missing pip",
        "linux: requirements-dev.txt is missing pip",
    }


def test_local_rebuild_keeps_both_inputs_and_the_runtime_constraint(tmp_path):
    backend = Path(__file__).resolve().parents[1]
    # A clean checkout must resolve the compiler inputs and constraints together.
    for path in backend.iterdir():
        if path.suffix in {".in", ".txt"}:
            shutil.copyfile(path, tmp_path / path.name)
    for name in ("requirements", "requirements-dev"):
        assert (tmp_path / f"{name}.in").is_file()
        assert (tmp_path / f"{name}.txt").is_file()
        assert validate_lock(tmp_path / f"{name}.in", tmp_path / f"{name}.txt") == []


def test_update_proposals_target_all_installed_locks_including_dated_pdf_releases():
    root = Path(__file__).resolve().parents[2]
    config = yaml.safe_load((root / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    pip = next(item for item in config["updates"] if item["package-ecosystem"] == "pip")
    assert pip["directory"] == "/backend"

    def scanned(path):
        return not any(fnmatchcase(path, pattern) for pattern in pip.get("exclude-paths", []))

    for name in ("requirements.in", "requirements-dev.in"):
        assert not scanned(name), "A host-only pip-compile pass loses the Windows dependency markers"
    for name in ("requirements.txt", "requirements-dev.txt", "requirements-trreb.txt"):
        assert scanned(name)
        lines = (root / "backend" / name).read_text(encoding="utf-8").splitlines()
        assert not any(line.startswith(("-r ", "-c ", "--requirement ", "--constraint ")) for line in lines)

    def first_group(package):
        return next(group for group in pip["groups"].values()
                    if any(fnmatchcase(package, pattern) for pattern in group["patterns"]))

    readers = first_group("pdfminer.six")
    assert readers is first_group("pdfminer-six")
    assert "major" in readers.get("update-types", ["major"]), "pdfminer.six uses date-based releases"


def test_reader_lock_is_shared_by_report_checks_and_security_scan():
    root = Path(__file__).resolve().parents[2]
    lock = root / "backend" / "requirements-trreb.txt"
    assert lock.is_file()
    # Overlapping directory scans can retain an older inventory of the same reader.
    assert not list((root / "backend" / "etl").glob("*requirements*.txt"))
    for name, job, expected in (("trreb-candidates", "compare", 1), ("dependency-security", "backend", 2)):
        workflow = root / ".github" / "workflows" / f"{name}.yml"
        steps = yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"][job]["steps"]
        references = []
        for step in steps:
            directory = root / step.get("working-directory", ".")
            for line in step.get("run", "").splitlines():
                if " -r " in line and "trreb" in line:
                    references.append(directory / line.split(" -r ")[1].strip())
        assert references == [lock] * expected


def test_optional_trreb_reader_has_no_image_stack():
    lock = Path(__file__).resolve().parents[1] / "requirements-trreb.txt"
    names = {row.split("==")[0].lower() for row in lock.read_text().splitlines() if "==" in row}
    assert "pdfminer.six" in names
    assert names.isdisjoint({"pdfplumber", "pillow", "pypdfium2"})


def test_input_minimum_cannot_silently_exceed_tested_lock(tmp_path):
    source, lock = tmp_path / "requirements.in", tmp_path / "requirements.lock"
    source.write_text("uvicorn[standard]>=0.53,<1\n", encoding="utf-8")
    lock.write_text("uvicorn==0.52.4 \\\n    --hash=sha256:abc\n    # via requirements.in\n", encoding="utf-8")
    assert validate_lock(source, lock) == [
        "requirements.lock: uvicorn==0.52.4 does not satisfy <1,>=0.53",
    ]


def test_development_lock_must_match_runtime_without_installing_constraint_only_packages(tmp_path):
    source, lock = tmp_path / "dev.in", tmp_path / "dev.lock"
    (tmp_path / "runtime.in").write_text("SQLAlchemy>=2,<3\n", encoding="utf-8")
    (tmp_path / "runtime.lock").write_text("sqlalchemy==2.0.54\noptional==1.0\n", encoding="utf-8")
    source.write_text("-c runtime.lock\n-r runtime.in\npytest>=8,<9\n", encoding="utf-8")
    lock.write_text("sqlalchemy==2.0.52\npytest==8.4.2\n", encoding="utf-8")
    assert validate_lock(source, lock) == ["dev.lock: sqlalchemy==2.0.52 does not satisfy ==2.0.54"]


def test_missing_active_requirement_is_rejected_and_inactive_marker_is_ignored(tmp_path):
    source, lock = tmp_path / "runtime.in", tmp_path / "runtime.lock"
    source.write_text('pytest>=8\nunsupported>=1; python_version < "2"\n', encoding="utf-8")
    lock.write_text("", encoding="utf-8")
    assert validate_lock(source, lock) == ["runtime.lock: missing required package pytest"]


def test_circular_include_fails_closed(tmp_path):
    source, lock = tmp_path / "runtime.in", tmp_path / "runtime.lock"
    source.write_text("-r runtime.in\n", encoding="utf-8")
    lock.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="Circular"):
        validate_lock(source, lock)


def _distribution(version, requires=(), extras=()):
    fields = Message()
    for extra in extras:
        fields["Provides-Extra"] = extra
    return SimpleNamespace(version=version, requires=requires, metadata=fields)


def test_linux_standard_extra_requires_a_locked_and_installed_uvloop(tmp_path):
    source, lock = tmp_path / "runtime.in", tmp_path / "runtime.lock"
    source.write_text("uvicorn[standard]>=0.53,<1\n", encoding="utf-8")
    lock.write_text("uvicorn==0.54.0\n", encoding="utf-8")
    # Uvicorn 0.54.0's published Requires-Dist marker, with offline metadata.
    packages = {
        "uvicorn": _distribution("0.54.0", [
            'uvloop>=0.15.1; (sys_platform != "win32" and (sys_platform != "cygwin" '
            'and platform_python_implementation != "PyPy")) and extra == "standard"',
        ], ["standard"]),
        "uvloop": _distribution("0.23.0"),
    }
    linux = {"sys_platform": "linux", "platform_python_implementation": "CPython"}
    assert validate_lock(source, lock, environment=linux) == []
    assert "missing locked package uvloop" in validate_installed_closure(
        source, lock, environment=linux, distribution=packages.__getitem__,
    )[0]
    assert validate_installed_closure(
        source, lock, environment={**linux, "sys_platform": "win32"}, distribution=packages.__getitem__,
    ) == []
    lock.write_text('uvicorn==0.54.0\nuvloop==0.23.0; sys_platform != "win32"\n', encoding="utf-8")
    assert validate_installed_closure(source, lock, environment=linux, distribution=packages.__getitem__) == []

    def missing_uvloop(name):
        if name == "uvloop":
            raise metadata.PackageNotFoundError(name)
        return packages[name]

    assert validate_installed_closure(source, lock, environment=linux, distribution=missing_uvloop) == [
        "runtime.lock: uvloop==0.23.0 is not installed",
    ]


def test_transitive_extras_are_revisited_and_versions_checked(tmp_path):
    source, lock = tmp_path / "runtime.in", tmp_path / "runtime.lock"
    source.write_text("parent\nchild\n", encoding="utf-8")
    lock.write_text("parent==1\nchild==1\nleaf==1\n", encoding="utf-8")
    packages = {
        "parent": _distribution("1", ["child[optional]>=1"]),
        "child": _distribution("1", ['leaf>=2; extra == "optional"'], ["optional"]),
        "leaf": _distribution("1"),
    }
    assert validate_installed_closure(source, lock, distribution=packages.__getitem__) == [
        'runtime.lock: child[optional]>=1 requires leaf>=2; extra == "optional", locked leaf==1',
    ]
    lock.write_text("parent==1\nchild==1\nleaf==2\n", encoding="utf-8")
    assert validate_installed_closure(source, lock, distribution=packages.__getitem__) == [
        "runtime.lock: installed leaf==1, expected 2",
    ]
    packages["leaf"] = _distribution("2")
    assert validate_installed_closure(source, lock, distribution=packages.__getitem__) == []
