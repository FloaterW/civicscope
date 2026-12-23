"""Large file requests must leave capacity for interactive reads."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from threading import Barrier
import time

from fastapi import Request
import pytest

from app.api import routes
from app.main import create_app


def test_full_map_backlog_does_not_block_displays_and_recovers_after_cancellation():
    app = create_app(auto_initialize=False)
    slot = asynccontextmanager(routes.reserve_map_capacity)

    def request(query=b""):
        return Request({"type": "http", "app": app, "query_string": query})

    async def exercise():
        async with slot(request()):
            task = asyncio.create_task(slot(request(b"detail=full")).__aenter__())
            await asyncio.sleep(0)
            assert not task.done()
            async with asyncio.timeout(2):
                async with slot(request(b"detail=display")), slot(request(b"detail=display")):
                    assert app.state.display_map_slots.locked()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        with pytest.raises(ValueError, match="interrupted"):
            async with slot(request(b"detail=full")):
                raise ValueError("interrupted")
        async with asyncio.timeout(2):
            async with slot(request()):
                assert app.state.full_map_slots.locked()

    asyncio.run(exercise())


def test_simultaneous_cold_overlay_requests_build_only_one_response(monkeypatch):
    start = Barrier(4)
    calls = []

    def load():
        calls.append(1)
        time.sleep(0.025)
        return {"type": "FeatureCollection", "features": []}

    def fetch():
        start.wait(timeout=5)
        return routes._route_bytes("display")

    monkeypatch.setattr(routes, "load_transit_routes", load)
    routes._encoded_routes.cache_clear()
    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = [f.result(timeout=5) for f in [pool.submit(fetch) for _ in range(4)]]
        assert len(set(results)) == 1
        assert len(calls) == 1
    finally:
        routes._encoded_routes.cache_clear()
