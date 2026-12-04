"""Live Loki and Tempo adapters against recorded HTTP answers (httpx.MockTransport).

A fixture's OTLP logs and traces are served the way Loki and Tempo answer them; the
adapters must return the same records as the fixture ACL, keep every live answer in the
evidence store, and fall back to it (saying so) when the backend is down.
"""

from __future__ import annotations

import base64
from datetime import UTC, datetime

import httpx
import pytest

from sardar.adapters.logs.acl import from_otlp_logs
from sardar.adapters.logs.loki import LokiLogQuery, logql
from sardar.adapters.logs.sqlite import SqliteLogQuery
from sardar.adapters.resilience import reset_registry
from sardar.adapters.store.migrate import migrate
from sardar.adapters.traces.acl import from_otlp_traces
from sardar.adapters.traces.sqlite import SqliteTraceQuery
from sardar.adapters.traces.tempo import TempoTraceQuery, hex_id, traceql

RUN = "RUN-LIVE"
T0, T1 = datetime(2026, 12, 3, tzinfo=UTC), datetime(2026, 12, 4, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _fresh_breakers():
    reset_registry()
    yield
    reset_registry()


@pytest.fixture()
def db(tmp_path):
    path = tmp_path / "live.db"
    migrate(path)
    return path


def loki_answer(otlp_logs: dict) -> dict:
    """How Loki 3 answers query_range for OTLP-ingested logs (categorize-labels encoding)."""
    streams = []
    for rl in otlp_logs["resourceLogs"]:
        service = next(
            a["value"]["stringValue"] for a in rl["resource"]["attributes"] if a["key"] == "service.name"
        )
        for sl in rl["scopeLogs"]:
            for rec in sl["logRecords"]:
                meta = {
                    a["key"].replace(".", "_"): str(next(iter(a["value"].values())))
                    for a in rec.get("attributes", [])
                }
                meta["severity_text"] = rec.get("severityText", "")
                if rec.get("traceId"):
                    meta["trace_id"] = rec["traceId"]
                streams.append(
                    {
                        "stream": {"service_name": service},
                        "values": [
                            [rec["timeUnixNano"], rec["body"]["stringValue"], {"structuredMetadata": meta}]
                        ],
                    }
                )
    return {"status": "success", "data": {"resultType": "streams", "result": streams}}


def test_loki_returns_the_same_records_as_the_fixture_acl_and_stores_them(load_fixture, db):
    data = load_fixture("advanced/scenario-Q.json")
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(request.url.params)
        assert request.url.path == "/loki/api/v1/query_range"
        return httpx.Response(200, json=loki_answer(data["otlp"]["logs"]))

    store = SqliteLogQuery(db)
    loki = LokiLogQuery(
        "http://loki:3100", fallback=store, client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    lines = loki.search(RUN, T0, T1)
    expected = from_otlp_logs(data["otlp"]["logs"], RUN)
    key = lambda x: (x["ts"], x["service"], x["level"], x["message"], x["trace_id"])  # noqa: E731
    assert sorted(key(vars(x)) for x in lines) == sorted(key(e) for e in expected)
    assert seen["query"] == '{service_name=~".+"}' and int(seen["start"]) == int(T0.timestamp() * 1e9)
    assert all(store.get(RUN, x.id) is not None for x in lines), "live records must open as evidence"
    assert loki.describe_query().startswith("LogQL ") and "unavailable" not in loki.describe_query()


def test_logql_filters_by_service_trace_and_request():
    assert logql("payments-api", "abc", 'r"1') == '{service_name="payments-api"} | trace_id="abc" |= "r\\"1"'


def test_loki_down_falls_back_to_the_store_and_says_so(db):
    store = SqliteLogQuery(db)

    def down(request):
        raise httpx.ConnectError("refused")

    loki = LokiLogQuery(
        "http://loki:3100", fallback=store, client=httpx.Client(transport=httpx.MockTransport(down))
    )
    for _ in range(4):  # the third failure opens the breaker; the fourth never reaches Loki
        assert loki.search(RUN, T0, T1) == []
    assert "Loki unavailable" in loki.describe_query() and "BreakerOpen" in loki.describe_query()


KIND_NAMES = ["SPAN_KIND_UNSPECIFIED", "SPAN_KIND_INTERNAL", "SPAN_KIND_SERVER", "SPAN_KIND_CLIENT"]
STATUS_NAMES = ["STATUS_CODE_UNSET", "STATUS_CODE_OK", "STATUS_CODE_ERROR"]


def tempo_trace(otlp_traces: dict, trace_id: str) -> dict:
    """Tempo's /api/traces/{id} JSON, as Tempo 2.6 answers: 'batches', ids in base64, enums by name."""
    batches = []
    for rs in otlp_traces["resourceSpans"]:
        spans = []
        for ss in rs["scopeSpans"]:
            for sp in ss["spans"]:
                if sp["traceId"] != trace_id:
                    continue
                b64 = {
                    k: base64.b64encode(bytes.fromhex(sp[k])).decode()
                    for k in ("traceId", "spanId", "parentSpanId")
                    if sp.get(k)
                }
                enums = {"kind": KIND_NAMES[int(sp.get("kind", 0))]}
                if (sp.get("status") or {}).get("code") is not None:
                    enums["status"] = {"code": STATUS_NAMES[int(sp["status"]["code"])]}
                spans.append({**sp, **b64, **enums})
        if spans:
            batches.append({"resource": rs["resource"], "scopeSpans": [{"spans": spans}]})
    return {"batches": batches}


def test_tempo_search_fetches_each_trace_and_matches_the_fixture_acl(load_fixture, db):
    data = load_fixture("advanced/scenario-Q.json")
    otlp = data["otlp"]["traces"]
    trace_ids = sorted(
        {sp["traceId"] for rs in otlp["resourceSpans"] for ss in rs["scopeSpans"] for sp in ss["spans"]}
    )
    queries = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/search":
            queries.append(request.url.params["q"])
            return httpx.Response(200, json={"traces": [{"traceID": t} for t in trace_ids]})
        tid = request.url.path.rsplit("/", 1)[1]
        return httpx.Response(200, json=tempo_trace(otlp, tid))

    store = SqliteTraceQuery(db)
    tempo = TempoTraceQuery(
        "http://tempo:3200", fallback=store, client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    spans = tempo.search(RUN, T0, T1, status="error", service="payments-api")
    assert queries == ['{ resource.service.name = "payments-api" && status = error }']
    expected = from_otlp_traces(otlp, RUN)
    assert sorted(s.id for s in spans) == sorted(e["id"] for e in expected)  # ids decoded from base64
    by_id = {e["id"]: e for e in expected}
    assert all((s.kind, s.status_code) == (by_id[s.id]["kind"], by_id[s.id]["status_code"]) for s in spans)
    assert any(s.status_code == "ERROR" for s in spans) and any(s.kind == "CLIENT" for s in spans)
    assert {s.trace_id for s in spans} == set(trace_ids)
    assert all(store.get(RUN, s.id) is not None for s in spans)
    one = tempo.trace(RUN, trace_ids[0])
    assert one and {s.trace_id for s in one} == {trace_ids[0]}


def test_tempo_down_falls_back_to_the_store(db):
    store = SqliteTraceQuery(db)
    tempo = TempoTraceQuery(
        "http://tempo:3200",
        fallback=store,
        client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503))),
    )
    assert tempo.search(RUN, T0, T1) == []
    assert "Tempo unavailable" in tempo.describe_query()


def test_span_enums_by_number_or_by_name():
    from sardar.adapters.traces.acl import enum_name
    from sardar.adapters.traces.otlp import SPAN_KIND, STATUS_CODE

    assert enum_name(3, SPAN_KIND, "SPAN_KIND_", "UNSPECIFIED") == "CLIENT"
    assert enum_name("2", SPAN_KIND, "SPAN_KIND_", "UNSPECIFIED") == "SERVER"
    assert enum_name("SPAN_KIND_SERVER", SPAN_KIND, "SPAN_KIND_", "UNSPECIFIED") == "SERVER"
    assert enum_name("STATUS_CODE_ERROR", STATUS_CODE, "STATUS_CODE_", "UNSET") == "ERROR"
    assert enum_name(None, STATUS_CODE, "STATUS_CODE_", "UNSET") == "UNSET"
    assert enum_name("bogus", STATUS_CODE, "STATUS_CODE_", "UNSET") == "UNSET"


def test_ids_hex_or_base64():
    raw = bytes.fromhex("0123456789abcdef0123456789abcdef")
    assert hex_id(raw.hex(), 16) == raw.hex()
    assert hex_id(base64.b64encode(raw).decode(), 16) == raw.hex()
    assert traceql() == "{ }"


def test_config_selects_the_live_adapters(monkeypatch, db):
    from sardar.adapters.logs.evidence import EvidenceRepo
    from sardar.adapters.reasoning import wiring

    monkeypatch.setattr(wiring, "load_yaml", lambda name: {"ports": {"logs": "loki", "traces": "tempo"}})
    logs, traces = wiring.live_evidence(EvidenceRepo(db))
    assert isinstance(logs, LokiLogQuery) and isinstance(traces, TempoTraceQuery)
    assert isinstance(logs.fallback, SqliteLogQuery) and isinstance(traces.fallback, SqliteTraceQuery)
