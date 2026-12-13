"""Select trips by GTFS service dates and guard against schedule-version route IDs."""
from collections import defaultdict
import csv
from datetime import date, datetime, time, timedelta
import io
from itertools import combinations
from pathlib import Path
import zipfile
from zoneinfo import ZoneInfo

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
SERVICE_TIMEZONE = "America/Toronto"
SERVICE_DAYS = 7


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


def validate_route_identity_periods(path: Path, start: date | None = None) -> set[str] | None:
    """Check ambiguous identities and, when dated, return active service IDs.

    Some feeds retain old and new schedule versions as separate route IDs. Counting
    both as distinct nearby routes inflates an all-feed route inventory. Identical
    names alone do not establish equivalence: overlapping date ranges may represent
    legitimate branches, and operator/mode/name differences are retained. With
    no reference date this performs the original whole-feed diagnostic only.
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
        if not groups and start is None:
            return

        route_ids = set().union(*groups)
        route_services = defaultdict(set)
        for trip in rows("trips.txt"):
            if start is not None or trip["route_id"] in route_ids:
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
        if start is None and any(not dates[rid] for rid in route_ids):
            raise ValueError("Ambiguous GTFS route identities have no operating dates")
        selected = None
        if start is not None:
            week = {start + timedelta(days=i) for i in range(SERVICE_DAYS)}
            # Brampton declares America/New_York. Accept equivalent local service
            # dates only when the UTC offsets match throughout the selected week.
            local = ZoneInfo(SERVICE_TIMEZONE)
            agencies = rows("agency.txt")
            if not agencies or any(not agency.get("agency_timezone") for agency in agencies):
                raise ValueError("Missing GTFS agency timezone")
            for agency in agencies:
                zone = ZoneInfo(agency["agency_timezone"])
                noons = (datetime.combine(day, time(12)) for day in week)
                if any(zone.utcoffset(noon) != local.utcoffset(noon) for noon in noons):
                    raise ValueError("GTFS service timezone differs from Toronto in the selected week")
            # Each configured agency operates daily. Reject truncated schedules
            # before a missing service day could quietly lower tract scores.
            covered = set().union(*(service_dates[s] for s in required_services))
            if week - covered:
                raise ValueError(f"{path.stem} does not cover every service date in the selected week")
            selected = {s for s in required_services if week & service_dates[s]}
            groups = [{rid for rid in ids if dates[rid] & week} for ids in groups]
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
        return selected
