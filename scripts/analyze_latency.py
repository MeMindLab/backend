"""요청 로그(JSON 한 줄)에서 엔드포인트별 응답시간 P50/P95/P99와 에러율을 계산한다.

전체 평균은 느린 엔드포인트를 가린다. 라우트 템플릿(route)별로 묶어서 본다.

    docker logs --since 10m fastapi 2>&1 | poetry run python scripts/analyze_latency.py
    poetry run python scripts/analyze_latency.py server.log --request-id-prefix load-

- app.request 로거의 JSON 줄만 읽는다. JSON이 아닌 줄(다른 라이브러리 출력 등)은 건너뛴다.
- 백분위수는 정렬한 값에서 int(n * p)번째를 고르는 방식이다 (원투코딩 681쪽과 같은 정의).
- 에러율 = 5xx 응답 수 / 요청 수 × 100.
"""
import argparse
import json
import statistics
import sys
from collections import defaultdict
from typing import Iterable

# 요청이 이보다 적으면 P99는 사실상 최댓값이라 표에 표시한다.
MIN_COUNT_FOR_P99 = 100


def parse_request_logs(lines: Iterable[str], request_id_prefix: str = "") -> list[dict]:
    """요청 로그만 골라 dict로 돌려준다."""
    records = []
    for line in lines:
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if record.get("logger") != "app.request":
            continue
        if not str(record.get("request_id") or "").startswith(request_id_prefix):
            continue
        records.append(record)
    return records


def percentile(sorted_values: list[float], p: float) -> float:
    return sorted_values[min(int(len(sorted_values) * p), len(sorted_values) - 1)]


def summarize(records: list[dict]) -> list[dict]:
    """(method, route)별 요청 수·백분위수·평균·에러율. P95가 느린 순으로 정렬한다."""
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for record in records:
        # 없는 경로(404)는 route가 없다. 실제 경로 대신 한 묶음으로 센다.
        route = record.get("route") or "(no route)"
        groups[(record["method"], route)].append(record)

    rows = []
    for (method, route), items in groups.items():
        durations = sorted(float(item["duration_ms"]) for item in items)
        errors = sum(1 for item in items if int(item["status"]) >= 500)
        rows.append(
            {
                "endpoint": f"{method} {route}",
                "count": len(durations),
                "p50": percentile(durations, 0.50),
                "p95": percentile(durations, 0.95),
                "p99": percentile(durations, 0.99),
                "mean": statistics.mean(durations),
                "error_rate": errors / len(durations) * 100,
            }
        )
    return sorted(rows, key=lambda row: row["p95"], reverse=True)


def format_table(rows: list[dict]) -> str:
    header = (
        f"{'endpoint':<45} {'count':>6} {'p50':>8} {'p95':>8} {'p99':>9} "
        f"{'mean':>8} {'5xx%':>6}"
    )
    lines = [header, "-" * len(header)]
    for row in rows:
        p99_mark = "*" if row["count"] < MIN_COUNT_FOR_P99 else " "
        lines.append(
            f"{row['endpoint']:<45} {row['count']:>6} {row['p50']:>8.1f} "
            f"{row['p95']:>8.1f} {row['p99']:>8.1f}{p99_mark} {row['mean']:>8.1f} "
            f"{row['error_rate']:>6.1f}"
        )
    lines.append(f"단위 ms. * 요청 {MIN_COUNT_FOR_P99}건 미만이라 P99는 참고용")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("log_file", nargs="?", help="로그 파일 (없으면 표준입력)")
    parser.add_argument(
        "--request-id-prefix",
        default="",
        help="이 접두사로 시작하는 요청 ID만 집계 (예: 부하 스크립트의 load-)",
    )
    args = parser.parse_args()

    if args.log_file:
        with open(args.log_file, encoding="utf-8") as f:
            records = parse_request_logs(f, args.request_id_prefix)
    else:
        records = parse_request_logs(sys.stdin, args.request_id_prefix)

    if not records:
        sys.exit("요청 로그(app.request)가 없다")
    print(format_table(summarize(records)))


if __name__ == "__main__":
    main()
