"""Select trips by GTFS service dates and guard against schedule-version route IDs."""
from collections import defaultdict
import csv
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import io
from itertools import combinations
from pathlib import Path
import zipfile
from zoneinfo import ZoneInfo

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
SERVICE_TIMEZONE = "America/Toronto"
SERVICE_DAYS = 7

# Scheduled closures listed by Milton Transit and observed in its GTFS
# calendar. Absence alone is never evidence of a closure. Extend only after
# checking the agency schedule and verifying the corresponding feed dates.
# https://www.milton.ca/parking-transportation/transit/schedules/
MILTON_CLOSURES = frozenset({
    date(2026, 12, 25), date(2026, 12, 26), date(2027, 1, 1),
    date(2027, 2, 15), date(2027, 3, 26), date(2027, 5, 24),
    date(2027, 7, 1), date(2027, 8, 2), date(2027, 9, 6),
})


def service_calendar_policy(start: date) -> dict:
    return {
        "method": "active-trips-over-seven-service-dates",
        "calendar_filtering": True,
        "timezone": SERVICE_TIMEZONE,
        "service_reference_date": start.isoformat(),
        "service_end_date": (start + timedelta(days=SERVICE_DAYS - 1)).isoformat(),
        "days": SERVICE_DAYS,
    }


def _date(value: str) -> date:
    if len(value) != 8 or not value.isascii() or not value.isdigit():
        raise ValueError("Invalid GTFS service date")
    return date(int(value[:4]), int(value[4:6]), int(value[6:]))


@dataclass
class _Schedule:
    agency: str
    service_dates: dict[str, set[date]]
    route_dates: dict[str, set[date]]
    duplicate_names: list[set[str]]
    timezones: list[str]
    closures: frozenset[date] = frozenset()

    def services(self, start: date | None) -> set[str] | None:
        """Validate the selected week, or diagnose the whole feed without filtering."""
        dates, groups = self.route_dates, self.duplicate_names
        if start is None and any(not days for days in dates.values()):
            raise ValueError("Ambiguous GTFS route identities have no operating dates")
        selected = None
        if start is not None:
            week = _week(start)
            # Brampton declares America/New_York. Check the local offsets for each day.
            local = ZoneInfo(SERVICE_TIMEZONE)
            if not self.timezones or not all(self.timezones):
                raise ValueError("Missing GTFS agency timezone")
            for name in self.timezones:
                zone = ZoneInfo(name)
                noons = (datetime.combine(day, time(12)) for day in week)
                if any(zone.utcoffset(noon) != local.utcoffset(noon) for noon in noons):
                    raise ValueError("GTFS service timezone differs from Toronto in the selected week")
            if week - self.coverage():
                raise ValueError(f"{self.agency} does not cover every service date in the selected week")
            selected = {s for s, days in self.service_dates.items() if week & days}
            groups = [{rid for rid in ids if dates[rid] & week} for ids in groups]
        for ids in groups:
            for left, right in combinations(sorted(ids), 2):
                # Disjoint weekday/weekend variants can share a schedule window.
                if max(dates[left]) < min(dates[right]) or max(dates[right]) < min(dates[left]):
                    raise ValueError(
                        f"Ambiguous GTFS schedule-version routes in {self.agency}: {left}, {right}; "
                        "the same operator/name/mode has disjoint service windows. "
                        "Review the service-window policy before generating scores; no IDs were merged."
                    )
        return selected

    def coverage(self) -> set[date]:
        # A scheduled day without service completes the calendar only. It
        # never activates a trip, a stop or a route on that date.
        return set(self.closures).union(*self.service_dates.values())


def _week(start: date) -> set[date]:
    return {start + timedelta(days=i) for i in range(SERVICE_DAYS)}


def _load_schedule(path: Path, *, identities_only: bool = False) -> _Schedule:
    with zipfile.ZipFile(path) as archive:
        names = {name.split("/")[-1]: name for name in archive.namelist()}

        def rows(name):
            if name not in names:
                return
            with archive.open(names[name]) as raw:
                yield from csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))

        identities = defaultdict(set)
        for route in rows("routes.txt"):
            identity = tuple(route.get(field, "").strip() for field in
                             ("agency_id", "route_short_name", "route_long_name", "route_type"))
            if identity[1] or identity[2]:
                identities[identity].add(route["route_id"])
        groups = [ids for ids in identities.values() if len(ids) > 1]
        if not groups and identities_only:
            return _Schedule(path.stem, {}, {}, [], [])

        route_ids = set().union(*groups)
        route_services = defaultdict(set)
        for trip in rows("trips.txt"):
            if not identities_only or trip["route_id"] in route_ids:
                service = trip.get("service_id", "")
                if not service:
                    raise ValueError("GTFS trips need service-calendar evidence")
                route_services[trip["route_id"]].add(service)
        required_services = set().union(*route_services.values())
        service_dates = defaultdict(set)
        seen_services = set()
        for calendar in rows("calendar.txt"):
            service = calendar["service_id"]
            if service not in required_services:
                continue
            if service in seen_services:
                raise ValueError("Duplicate GTFS service calendar")
            seen_services.add(service)
            first, last = _date(calendar["start_date"]), _date(calendar["end_date"])
            flags = [calendar[day] for day in WEEKDAYS]
            if first > last or any(flag not in {"0", "1"} for flag in flags):
                raise ValueError("Invalid GTFS service calendar")
            # GTFS schedule feeds should not require unbounded date expansion.
            if (last - first).days > 3660:
                raise ValueError("GTFS service calendar exceeds review window")
            for offset in range((last - first).days + 1):
                day = first + timedelta(days=offset)
                if flags[day.weekday()] == "1":
                    service_dates[service].add(day)
        exceptions = set()
        for exception in rows("calendar_dates.txt"):
            service = exception["service_id"]
            if service not in required_services:
                continue
            day = _date(exception["date"])
            key = (service, day)
            if key in exceptions or exception["exception_type"] not in {"1", "2"}:
                raise ValueError("Invalid or duplicate GTFS calendar exception")
            exceptions.add(key)
            seen_services.add(service)
            if exception["exception_type"] == "1":
                service_dates[service].add(day)
            else:
                service_dates[service].discard(day)
        if required_services - seen_services:
            raise ValueError("GTFS trips need service-calendar evidence")
        dates = {rid: set().union(*(service_dates[service] for service in route_services[rid]))
                 for rid in route_ids}
        operators = list(rows("agency.txt"))
        zones = [agency.get("agency_timezone", "") for agency in operators]
        closures = frozenset()
        if path.stem in {"milton", "yrt"}:
            expected = {"milton": "Milton Transit", "yrt": "York Region Transit"}[path.stem]
            if [a.get("agency_name") for a in operators] != [expected]:
                raise ValueError(f"Wrong GTFS operator for {path.stem}")
            info = list(rows("feed_info.txt"))
            if len(info) != 1:
                raise ValueError(f"{path.stem} requires dated GTFS feed information")
            first = _date(info[0].get("feed_start_date", ""))
            last = _date(info[0].get("feed_end_date", ""))
            active = set().union(*service_dates.values())
            if not active or min(active) < first or max(active) > last:
                raise ValueError(f"{path.stem} GTFS service outside published dates")
            if path.stem == "milton":
                closures = frozenset(day for day in MILTON_CLOSURES if first <= day <= last and day not in active)
        return _Schedule(path.stem, service_dates, dates, groups, zones, closures)


def validate_route_identity_periods(path: Path, start: date | None = None) -> set[str] | None:
    """Reject disjoint schedule versions, checking only active routes when dated."""
    return _load_schedule(path, identities_only=start is None).services(start)


def scheduled_closures(path: Path, start: date) -> list[str]:
    return sorted(d.isoformat() for d in _load_schedule(path).closures & _week(start))


def select_service_week(
    feeds: dict[str, Path], reference: date, *, exact: bool = False,
) -> tuple[date, dict[str, set[str]]]:
    """Find one common week without combining feeds from different dates.

    Prefer today, then the most recent full week that still contains today if
    an operator's schedule is ending. A replacement schedule may start up to
    six days ahead. Never choose a wholly past week or shift an explicit date.
    Calendar errors and ambiguous routes block the run rather than triggering
    a search for another week.
    """
    if not feeds:
        raise ValueError("No GTFS feeds available for the service week")
    schedules = {agency: _load_schedule(path) for agency, path in feeds.items()}
    start = reference
    if not exact:
        coverage = {agency: schedule.coverage() for agency, schedule in schedules.items()}
        # Shift only at the outer boundaries of the schedules. A hole inside
        # the selected week must not be silently skipped as a timetable change.
        if all(coverage.values()):
            first = max(min(days) for days in coverage.values())
            last = min(max(days) for days in coverage.values())
            start = min(max(reference, first), last - timedelta(days=SERVICE_DAYS - 1))
        if (abs((start - reference).days) >= SERVICE_DAYS
                or not _week(start) <= set.intersection(*coverage.values())):
            spans = ", ".join(
                f"{agency}: {min(days)} to {max(days)}" if days else f"{agency}: no dates"
                for agency, days in coverage.items()
            )
            raise ValueError(f"No complete shared GTFS service week near {reference} ({spans})")
    return start, {agency: schedule.services(start) or set() for agency, schedule in schedules.items()}
