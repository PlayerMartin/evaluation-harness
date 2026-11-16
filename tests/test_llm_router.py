"""scripts/llm_router.py: pure helpers (the HTTP behaviour is covered by manual probes against a fake upstream)."""

import asyncio
import importlib.util
from pathlib import Path

import httpx
import pytest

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
