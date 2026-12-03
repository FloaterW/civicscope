"""Reject ambiguous schedule-version route counts without changing the GTFS data."""
from collections import defaultdict
import csv
from datetime import date, timedelta
import io
from itertools import combinations
from pathlib import Path
import zipfile

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def _date(value: str) -> date:
    if len(value) != 8 or not value.isascii() or not value.isdigit():
        raise ValueError("Invalid GTFS service date")
    return date(int(value[:4]), int(value[4:6]), int(value[6:]))


def validate_route_identity_periods(path: Path) -> None:
    """Hold distinct IDs with the same public identity and disjoint service windows.

    Some feeds retain old and new schedule versions as separate route IDs. Counting
    both as distinct nearby routes inflates an all-feed route inventory. Identical
    names alone do not establish equivalence: overlapping date ranges may represent
    legitimate branches, and operator/mode/name differences are retained. This is
    a review gate, not a route-name deduplicator or service-date filter.
    """
    with zipfile.ZipFile(path) as archive:
        names = {name.split("/")[-1]: name for name in archive.namelist()}

        def rows(name):
            if name not in names:
                return []
            with archive.open(names[name]) as raw:
                return list(csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig")))

        identities = defaultdict(set)
        for route in rows("routes.txt"):
            identity = tuple(route.get(field, "").strip() for field in
                             ("agency_id", "route_short_name", "route_long_name", "route_type"))
            if identity[1] or identity[2]:
                identities[identity].add(route["route_id"])
        groups = [ids for ids in identities.values() if len(ids) > 1]
        if not groups:
            return

        route_ids = set().union(*groups)
        route_services = defaultdict(set)
        for trip in rows("trips.txt"):
            if trip["route_id"] in route_ids:
                service = trip.get("service_id", "")
                if not service:
                    raise ValueError("Ambiguous GTFS route identities need service-calendar evidence")
                route_services[trip["route_id"]].add(service)
        required_services = set().union(*(route_services[rid] for rid in route_ids))
        service_dates = defaultdict(set)
        seen_services = set()
        for calendar in rows("calendar.txt"):
            service = calendar["service_id"]
            if service not in required_services:
                continue
            if service in seen_services:
                raise ValueError("Duplicate GTFS service calendar")
            seen_services.add(service)
            start, end = _date(calendar["start_date"]), _date(calendar["end_date"])
            flags = [calendar[day] for day in WEEKDAYS]
            if start > end or any(flag not in {"0", "1"} for flag in flags):
                raise ValueError("Invalid GTFS service calendar")
            # GTFS schedule feeds should not require unbounded date expansion.
            if (end - start).days > 3660:
                raise ValueError("GTFS service calendar exceeds review window")
            for offset in range((end - start).days + 1):
                day = start + timedelta(days=offset)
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
            raise ValueError("Ambiguous GTFS route identities need service-calendar evidence")
        dates = {rid: set().union(*(service_dates[service] for service in route_services[rid]))
                 for rid in route_ids}
        if any(not dates[rid] for rid in route_ids):
            raise ValueError("Ambiguous GTFS route identities have no operating dates")
        for ids in groups:
            for left, right in combinations(sorted(ids), 2):
                # Weekday/weekend variants can have disjoint date sets while
                # legitimately operating across the same schedule window.
                if max(dates[left]) < min(dates[right]) or max(dates[right]) < min(dates[left]):
                    raise ValueError(
                        f"Ambiguous GTFS schedule-version routes in {path.stem}: {left}, {right}; "
                        "the same operator/name/mode has disjoint service windows. "
                        "Review the service-window policy before generating scores; no IDs were merged."
                    )
