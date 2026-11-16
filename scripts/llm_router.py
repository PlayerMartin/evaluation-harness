"""Local LLM router: forwards OpenAI-compatible requests upstream, at most N at a time, queueing the rest.

    uv run python scripts/llm_router.py [--max-parallel 3] [--upstream https://llm.ai.e-infra.cz]

Profiles use ``base_url: http://172.17.0.1:8787/v1``. ``GET /router/health`` shows load and totals.

Streaming requests get SSE keep-alive comments while they wait, because Harbor's egress sidecar drops
connections that are silent for 15 s. If upstream answers with an error within the first few seconds, the
client gets the real status. After that the response is already committed as ``200 text/event-stream``,
so later errors arrive as an SSE ``error`` event. Non-streaming requests get no keep-alives (Pi always
streams). A request holds its slot while retrying, so a rate-limited upstream isn't sent more work.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import time

import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

KEEPALIVE_SEC = 5.0
# 504 isn't retried: the gateway may have timed out while upstream still did (and billed) the work.
RETRY_STATUSES = {429, 502, 503}
# The connection failed before any response arrived (e.g. a stale pooled connection).
RETRY_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout, httpx.RemoteProtocolError, httpx.ReadError)
MAX_RETRIES = 5
DROP_REQUEST_HEADERS = {"host", "content-length", "connection", "transfer-encoding", "keep-alive", "accept-encoding"}
DROP_RESPONSE_HEADERS = {"content-length", "content-encoding", "transfer-encoding", "connection"}

log = logging.getLogger("llm_router")


class ClosingResponse(StreamingResponse):
    """A streaming response that always runs `on_close` at the end, even if the client went away."""

    def __init__(self, content, on_close, **kwargs):
        super().__init__(content, **kwargs)
        self.on_close = on_close

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            await self.on_close()


def describe(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__


def error_event(status, message: str) -> bytes:
    error = {"message": f"router: {message}"[:2000], "type": "router_error", "code": str(status)}
    return f"data: {json.dumps({'error': error})}\n\n".encode()


def retry_delay(response: httpx.Response | None, attempt: int) -> float:
    try:
        return min(max(float(response.headers["retry-after"]), 0.5), 60.0)
    except (AttributeError, KeyError, TypeError, ValueError):
        return float(min(2**attempt, 30))


def outcome_kind(outcome) -> str:
    if outcome == "client-disconnected":
        return "client_disconnects"
    if isinstance(outcome, int) and outcome < 400:
        return "ok"
    if isinstance(outcome, int) and outcome < 500:
        return "client_errors"
    return "errors"


async def with_keepalives(chunks):
    """Pass chunks through, adding an SSE comment after each silent gap (only between events)."""
    chunks = aiter(chunks)
    next_chunk = None
    tail = b"\n\n"  # last bytes sent; an event ends with a blank line
    try:
        while True:
            next_chunk = next_chunk or asyncio.ensure_future(anext(chunks))
            done, _ = await asyncio.wait({next_chunk}, timeout=KEEPALIVE_SEC)
            if not done:
                if tail.endswith((b"\n\n", b"\r\n\r\n")):
                    yield b": waiting\n\n"
                continue
            try:
                chunk = next_chunk.result()
            except StopAsyncIteration:
                return
            next_chunk = None
            tail = (tail + chunk)[-4:]
            yield chunk
    finally:
        if next_chunk:
            next_chunk.cancel()


async def wait_unless_gone(request: Request, task: asyncio.Future) -> bool:
    """Wait for task; False (and the task cancelled) if the client disconnects first."""
    while not task.done():
        await asyncio.wait({task}, timeout=0.5)
        if not task.done() and await request.is_disconnected():
            task.cancel()
            return False
    return True


class Router:
    def __init__(self, upstream: str, max_parallel: int, idle_timeout: float):
        self.upstream = upstream.rstrip("/")
        self.max_parallel = max_parallel
        self.slots = asyncio.Semaphore(max_parallel)
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(connect=30.0, read=idle_timeout, write=60.0, pool=None),
            limits=httpx.Limits(max_connections=max_parallel * 2, max_keepalive_connections=max_parallel),
        )
        self.waiting = 0
        self.active = 0
        self.stats = {"requests": 0, "ok": 0, "client_errors": 0, "errors": 0, "client_disconnects": 0, "retries": 0}
        self.wait_total = 0.0
        self.wait_max = 0.0
        self.next_id = 0

    async def health(self, _: Request) -> JSONResponse:
        answered = self.stats["requests"] - self.stats["client_disconnects"]
        return JSONResponse({
            "upstream": self.upstream, "max_parallel": self.max_parallel,
            "waiting": self.waiting, "active": self.active, **self.stats,
            "wait_sec_avg": round(self.wait_total / max(answered, 1), 2), "wait_sec_max": round(self.wait_max, 2),
        })

    async def proxy(self, request: Request):
        self.next_id += 1
        call = Call(self, self.next_id, request, await request.body())
        upstream = asyncio.ensure_future(call.send())

        if call.streaming:
            # Errors that come back quickly (bad key, bad request) keep their real status.
            deadline = time.monotonic() + KEEPALIVE_SEC
            while not upstream.done() and time.monotonic() < deadline:
                await asyncio.wait({upstream}, timeout=0.5)
                if not upstream.done() and await request.is_disconnected():
                    upstream.cancel()
                    await call.finish("client-disconnected")
                    return Response(status_code=499)
            early_error = upstream.done() and (upstream.exception() or upstream.result().status_code != 200)
            if not early_error:
                async def on_close():
                    upstream.cancel()
                    await call.finish(call.outcome)

                return ClosingResponse(call.events(upstream), on_close, media_type="text/event-stream",
                                       headers={"cache-control": "no-cache"})
        elif not await wait_unless_gone(request, upstream):
            await call.finish("client-disconnected")
            return Response(status_code=499)

        if upstream.exception():
            exc = upstream.exception()
            await call.finish(type(exc).__name__)
            return JSONResponse({"error": f"router: upstream request failed: {describe(exc)}"}, status_code=502)
        response = upstream.result()
        headers = {k: v for k, v in response.headers.items() if k.lower() not in DROP_RESPONSE_HEADERS}
        call.outcome = response.status_code
        return ClosingResponse(call.body_chunks(response), lambda: call.finish(call.outcome),
                               status_code=response.status_code, headers=headers)


class Call:
    """One request: wait for a slot, send it upstream, give the slot back exactly once."""

    def __init__(self, router: Router, id: int, request: Request, body: bytes):
        self.router = router
        self.id = id
        self.request = request
        self.body = body
        self.streaming = request.method == "POST" and _wants_stream(body)
        self.headers = {k: v for k, v in request.headers.items() if k.lower() not in DROP_REQUEST_HEADERS}
        self.headers["accept-encoding"] = "identity"  # bytes are forwarded unchanged
        self.url = router.upstream + request.url.path + (f"?{request.url.query}" if request.url.query else "")
        self.created = time.monotonic()
        self.started = None
        self.response = None
        self.has_slot = False
        self.finished = False
        self.outcome = "client-disconnected"

    async def send(self) -> httpx.Response:
        r = self.router
        r.waiting += 1
        try:
            await r.slots.acquire()
        finally:
            r.waiting -= 1
        self.has_slot = True
        r.active += 1
        self.started = time.monotonic()
        r.wait_total += self.started - self.created
        r.wait_max = max(r.wait_max, self.started - self.created)

        for attempt in range(MAX_RETRIES + 1):
            try:
                self.response = await r.client.send(
                    r.client.build_request(self.request.method, self.url, headers=self.headers, content=self.body),
                    stream=True,
                )
                if self.response.status_code not in RETRY_STATUSES or attempt == MAX_RETRIES:
                    return self.response
                reason = self.response.status_code
                await self.response.aclose()
            except RETRY_ERRORS as exc:
                if attempt == MAX_RETRIES:
                    raise
                reason, self.response = type(exc).__name__, None
            delay = retry_delay(self.response, attempt)
            r.stats["retries"] += 1
            log.warning("#%d upstream %s, retry %d in %.0fs", self.id, reason, attempt + 1, delay)
            await asyncio.sleep(delay)

    async def events(self, upstream: asyncio.Future):
        while not upstream.done():
            await asyncio.wait({upstream}, timeout=KEEPALIVE_SEC)
            if not upstream.done():
                yield b": queued\n\n"
        try:
            response = upstream.result()
            if response.status_code != 200:
                text = (await response.aread()).decode("utf-8", errors="replace")
                yield error_event(response.status_code, f"upstream returned {response.status_code}: {text}")
            else:
                async for chunk in with_keepalives(response.aiter_raw()):
                    yield chunk
            self.outcome = response.status_code
        except Exception as exc:
            self.outcome = type(exc).__name__
            yield error_event(502, f"upstream failed: {describe(exc)}")

    async def body_chunks(self, response: httpx.Response):
        try:
            async for chunk in response.aiter_raw():
                yield chunk
        except Exception as exc:
            self.outcome = type(exc).__name__  # status was sent, but the body broke off
            raise

    async def finish(self, outcome) -> None:
        if self.finished:
            return
        self.finished = True
        r = self.router
        if self.response is not None:
            with contextlib.suppress(Exception):
                await self.response.aclose()
        if self.has_slot:
            r.active -= 1
            r.slots.release()

        r.stats["requests"] += 1
        r.stats[outcome_kind(outcome)] += 1
        now = time.monotonic()
        log.info(
            "#%d %s %s %s from %s: waited %.1fs, upstream %.1fs (active %d, waiting %d)",
            self.id, self.request.method, self.request.url.path, outcome,
            self.request.client.host if self.request.client else "?",
            (self.started or now) - self.created, now - self.started if self.started else 0.0,
            r.active, r.waiting,
        )


def _wants_stream(body: bytes) -> bool:
    try:
        return json.loads(body).get("stream") is True
    except (ValueError, AttributeError):
        return False


def build_app(upstream: str, max_parallel: int, idle_timeout: float = 300.0) -> Starlette:
    router = Router(upstream, max_parallel, idle_timeout)
    return Starlette(routes=[
        Route("/router/health", router.health, methods=["GET"]),
        Route("/{path:path}", router.proxy, methods=["GET", "POST", "PUT", "DELETE", "PATCH"]),
    ])


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--upstream", default="https://llm.ai.e-infra.cz")
    p.add_argument("--max-parallel", type=int, default=3)
    p.add_argument("--host", default="0.0.0.0", help="must be reachable from containers")
    p.add_argument("--port", type=int, default=8787)
    p.add_argument("--idle-timeout", type=float, default=300.0, help="drop upstream after this long without data")
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    log.info("routing to %s, at most %d in parallel, on %s:%d", args.upstream, args.max_parallel, args.host, args.port)
    uvicorn.run(build_app(args.upstream, args.max_parallel, args.idle_timeout),
                host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
