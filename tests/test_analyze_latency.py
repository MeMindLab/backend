import json

from scripts.analyze_latency import parse_request_logs, summarize


def access_line(route, duration_ms, status=200, request_id="load-1", path=None):
    return json.dumps(
        {
            "logger": "app.request",
            "request_id": request_id,
            "method": "GET",
            "path": path or route,
            "route": route,
            "status": status,
            "duration_ms": duration_ms,
        }
    )


def test_groups_by_route_template_not_raw_path():
    lines = [
        access_line("/report/detail/{conversation_id}", 10, path="/report/detail/a"),
        access_line("/report/detail/{conversation_id}", 20, path="/report/detail/b"),
    ]

    [row] = summarize(parse_request_logs(lines))

    assert row["endpoint"] == "GET /report/detail/{conversation_id}"
    assert row["count"] == 2


def test_percentiles_and_error_rate():
    # 1~100ms 100건, 그중 5건은 503
    lines = [
        access_line("/x", ms, status=503 if ms > 95 else 200) for ms in range(1, 101)
    ]

    [row] = summarize(parse_request_logs(lines))

    assert (row["p50"], row["p95"], row["p99"]) == (51, 96, 100)
    assert row["error_rate"] == 5.0


def test_skips_non_request_lines_and_other_request_ids():
    lines = [
        "2026-12-04 INFO sqlalchemy.engine.Engine SELECT 1",
        "{broken json",
        json.dumps({"logger": "app.api.endpoints.health.health", "message": "x"}),
        access_line("/x", 5, request_id="warmup-1"),
        access_line("/x", 7, request_id="load-1"),
    ]

    records = parse_request_logs(lines, request_id_prefix="load-")

    assert [record["duration_ms"] for record in records] == [7]


def test_slowest_p95_first():
    lines = [access_line("/fast", 1), access_line("/slow", 50)]

    rows = summarize(parse_request_logs(lines))

    assert [row["endpoint"] for row in rows] == ["GET /slow", "GET /fast"]
