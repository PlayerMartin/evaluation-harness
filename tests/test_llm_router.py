"""scripts/llm_router.py: pure helpers, and HTTP behaviour against a fake upstream."""

import asyncio
import importlib.util
import json
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn
from starlette.applications import Starlette
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

ROUTER_PATH = Path(__file__).resolve().parents[1] / "scripts" / "llm_router.py"
_spec = importlib.util.spec_from_file_location("llm_router", ROUTER_PATH)
llm_router = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(llm_router)


def test_only_boolean_true_means_streaming():
    assert llm_router._wants_stream(b'{"stream": true}')
    assert not llm_router._wants_stream(b'{"stream": "false"}')
    assert not llm_router._wants_stream(b'{"stream": 1}')
    assert not llm_router._wants_stream(b"not json")


def test_outcomes_are_counted_by_status_range():
    outcomes = (200, 201, 304, 400, 401, 500, "ReadTimeout", "client-disconnected")
    assert {o: llm_router.outcome_kind(o) for o in outcomes} == {
        200: "ok", 201: "ok", 304: "ok", 400: "client_errors", 401: "client_errors",
        500: "errors", "ReadTimeout": "errors", "client-disconnected": "client_disconnects",
    }


def test_error_messages_name_the_exception():
    assert llm_router.describe(httpx.ReadTimeout("")) == "ReadTimeout"
    assert llm_router.describe(ValueError("boom")) == "ValueError: boom"


@pytest.mark.parametrize("chunks", [[b"data: 1\r\n\r\n"], [b"data: 1\n", b"\n"]])
def test_keepalive_after_crlf_or_split_event_boundary(chunks, monkeypatch):
    monkeypatch.setattr(llm_router, "KEEPALIVE_SEC", 0.05)

    async def source():
        for c in chunks:
            yield c
        await asyncio.sleep(0.2)  # silent gap
        yield b"data: 2\n\n"

    async def collect():
        return [c async for c in llm_router.with_keepalives(source())]

    out = asyncio.run(collect())
    assert b": waiting\n\n" in out[len(chunks):-1]


def test_gateway_timeouts_are_not_retried():
    assert 504 not in llm_router.RETRY_STATUSES


# HTTP behaviour: the router and a fake upstream run as real servers.


class FakeUpstream:
    """Request body fields: stream, hold (seconds before answering), fail (statuses for the first attempts), id."""

    def __init__(self):
        self.active = self.max_active = 0
        self.attempts: dict[str, int] = {}

    async def handle(self, request):
        body = await request.json()
        key = body.get("id", "")
        attempt = self.attempts[key] = self.attempts.get(key, 0) + 1
        fail = body.get("fail", [])
        if attempt <= len(fail):
            return JSONResponse({"error": "upstream says no"}, status_code=fail[attempt - 1], headers={"retry-after": "0"})
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            await asyncio.sleep(body.get("hold", 0))
        finally:
            self.active -= 1
        if body.get("stream"):

            async def events():
                for i in range(3):
                    yield f"data: {i}\n\n".encode()

            return StreamingResponse(events(), media_type="text/event-stream")
        return JSONResponse({"ok": True, "path": request.url.path}, headers={"x-upstream": "yes"})

    def app(self):
        return Starlette(routes=[Route("/{path:path}", self.handle, methods=["POST"])])


class Server:
    def __init__(self, app):
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def __enter__(self):
        self.thread.start()
        while not self.server.started:
            time.sleep(0.01)
        self.url = "http://127.0.0.1:%d" % self.server.servers[0].sockets[0].getsockname()[1]
        return self

    def __exit__(self, *exc):
        self.server.should_exit = True
        self.thread.join(5)


@pytest.fixture
def upstream():
    fake = FakeUpstream()
    with Server(fake.app()) as server:
        server.fake = fake
        yield server


@pytest.fixture
def make_router(upstream, monkeypatch):
    monkeypatch.setattr(llm_router, "KEEPALIVE_SEC", 0.2)
    servers = []

    def make(max_parallel=1):
        server = Server(llm_router.build_app(upstream.url, max_parallel)).__enter__()
        servers.append(server)
        return server.url

    yield make
    for server in servers:
        server.__exit__()


def health(router):
    return httpx.get(f"{router}/router/health").json()


def post(client, router, **body):
    return client.post(f"{router}/v1/chat/completions", json=body, timeout=10)


async def stream(client, router, **body):
    """All chunks of a streaming request, in order."""
    async with client.stream("POST", f"{router}/v1/chat/completions", json={"stream": True, **body}) as r:
        return r, [chunk async for chunk in r.aiter_text()]


def test_plain_request_passes_status_body_and_headers(make_router):
    router = make_router()
    with httpx.Client() as client:
        r = post(client, router)
    assert r.status_code == 200
    assert r.json() == {"ok": True, "path": "/v1/chat/completions"}
    assert r.headers["x-upstream"] == "yes"
    assert health(router)["ok"] == 1


def test_plain_client_error_keeps_its_status(make_router):
    router = make_router()
    with httpx.Client() as client:
        r = post(client, router, fail=[400])
    assert r.status_code == 400 and r.json() == {"error": "upstream says no"}
    assert health(router)["client_errors"] == 1


def test_streaming_passes_events_through(make_router):
    router = make_router()

    async def go():
        async with httpx.AsyncClient(timeout=10) as client:
            return await stream(client, router)

    r, chunks = asyncio.run(go())
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert "".join(chunks) == "data: 0\n\ndata: 1\n\ndata: 2\n\n"


def test_at_most_max_parallel_upstream_and_queued_requests_get_keepalives(make_router, upstream):
    router = make_router(max_parallel=1)

    async def go():
        async with httpx.AsyncClient(timeout=10) as client:
            return await asyncio.gather(stream(client, router, hold=0.6), stream(client, router, hold=0.6))

    results = asyncio.run(go())
    assert upstream.fake.max_active == 1
    bodies = ["".join(chunks) for _, chunks in results]
    assert all(b.endswith("data: 0\n\ndata: 1\n\ndata: 2\n\n") for b in bodies)
    assert any(": queued" in b or ": waiting" in b for b in bodies)  # the second one waited for its slot
    h = health(router)
    assert h["ok"] == 2 and h["active"] == 0 and h["waiting"] == 0


def test_rate_limited_requests_are_retried(make_router):
    router = make_router()
    with httpx.Client() as client:
        r = post(client, router, id="r1", fail=[429])
    assert r.status_code == 200
    assert health(router)["retries"] == 1


def test_gateway_timeout_is_returned_not_retried(make_router):
    router = make_router()
    with httpx.Client() as client:
        r = post(client, router, id="r2", fail=[504])
    assert r.status_code == 504
    assert health(router)["retries"] == 0


def test_streaming_error_after_queueing_is_an_sse_error_event(make_router):
    router = make_router(max_parallel=1)

    async def go():
        async with httpx.AsyncClient(timeout=10) as client:
            holder = asyncio.create_task(stream(client, router, hold=0.8))
            await asyncio.sleep(0.1)
            failed = await stream(client, router, id="e1", fail=[401])
            await holder
            return failed

    r, chunks = asyncio.run(go())
    assert r.status_code == 200
    events = [json.loads(line[len("data: "):]) for line in "".join(chunks).splitlines() if line.startswith("data: ")]
    assert events[-1]["error"]["code"] == "401"


def test_client_that_leaves_the_queue_frees_its_place(make_router, upstream):
    router = make_router(max_parallel=1)

    async def go():
        async with httpx.AsyncClient(timeout=10) as client:
            holder = asyncio.create_task(stream(client, router, hold=0.8))
            await asyncio.sleep(0.1)
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(stream(client, router, hold=0), timeout=0.3)
            await holder
            return await stream(client, router)

    r, chunks = asyncio.run(go())
    assert r.status_code == 200 and "data: 2" in "".join(chunks)
    time.sleep(0.3)
    h = health(router)
    assert h["client_disconnects"] == 1 and h["ok"] == 2
    assert h["active"] == 0 and h["waiting"] == 0


def test_streaming_error_without_queueing_is_also_an_sse_error_event(make_router):
    router = make_router()

    async def go():
        async with httpx.AsyncClient(timeout=10) as client:
            return await stream(client, router, id="e2", fail=[401])

    r, chunks = asyncio.run(go())
    assert r.status_code == 200
    assert '"code": "401"' in "".join(chunks)
    assert health(router)["client_errors"] == 1
