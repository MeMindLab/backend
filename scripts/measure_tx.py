"""리포트 생성의 최장 트랜잭션 시간을 구현 전·후 코드에서 재고 비교표를 출력한다.

구현 전 코드는 git worktree로 임시 폴더에 꺼내서 잰다. 작업 폴더는 건드리지 않는다.

    poetry run python scripts/measure_tx.py                 # 전: c71dcf9, 후: 지금 작업 폴더
    poetry run python scripts/measure_tx.py --before HEAD~1 --runs 5

- 로컬 Docker postgres의 테스트 DB(memind_test)가 켜져 있어야 한다.
- LLM은 가짜이며, 호출마다 지정한 시간(LLM_DELAYS)만큼 기다린다. 실제 OpenAI 응답 시간이 아니다.
- worktree에는 .env가 없으므로 .env.example을 복사해 쓴다 (테스트는 실제 비밀값을 쓰지 않는다).
"""
import argparse
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROBE = ROOT / "scripts" / "tx_timing_probe.py"
# T5(리포트 생성 트랜잭션) 직전 커밋
DEFAULT_BEFORE = "c71dcf9"
RESULT_LINE = re.compile(r"RESULT llm_delay=(\S+) .*longest_ms=(\S+)")


def run_probe(tree: Path, delays: str) -> dict[float, float]:
    """tree의 코드로 측정 파일을 한 번 실행하고 {LLM 지연: 최장 트랜잭션 ms}를 돌려준다."""
    command = [
        sys.executable,
        "-m",
        "pytest",
        str(PROBE),
        "-c",
        str(tree / "pytest.ini"),
        "--rootdir",
        str(tree),
        "-s",
        "-q",
        "-p",
        "no:cacheprovider",
    ]
    # cwd를 tree로 두면 app·tests 패키지를 그 폴더의 코드에서 import한다.
    result = subprocess.run(
        command,
        cwd=tree,
        env={**os.environ, "LLM_DELAYS": delays},
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        sys.exit(f"측정 실패 ({tree}):\n{result.stdout[-3000:]}\n{result.stderr[-3000:]}")
    return {float(d): float(ms) for d, ms in RESULT_LINE.findall(result.stdout)}


def measure(tree: Path, label: str, runs: int, delays: str) -> dict[float, list[float]]:
    samples: dict[float, list[float]] = {}
    for i in range(1, runs + 1):
        print(f"[{label}] {i}/{runs}회 측정 중...", flush=True)
        for delay, ms in run_probe(tree, delays).items():
            samples.setdefault(delay, []).append(ms)
    return samples


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--before", default=DEFAULT_BEFORE, help="구현 전 커밋 (기본 c71dcf9)")
    parser.add_argument("--runs", type=int, default=3, help="코드마다 반복 횟수 (기본 3)")
    parser.add_argument("--delays", default="0.5,1,3", help="가짜 LLM 지연(초), 쉼표 구분")
    args = parser.parse_args()

    workdir = Path(tempfile.mkdtemp(prefix="memind-tx-"))
    before_tree = workdir / "before"
    subprocess.run(
        ["git", "worktree", "add", "--detach", str(before_tree), args.before],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    try:
        shutil.copy(ROOT / ".env.example", before_tree / ".env")
        before = measure(before_tree, f"전 {args.before}", args.runs, args.delays)
        after = measure(ROOT, "후 작업 폴더", args.runs, args.delays)
    finally:
        subprocess.run(
            ["git", "worktree", "remove", "--force", str(before_tree)],
            cwd=ROOT,
            check=True,
            capture_output=True,
        )
        shutil.rmtree(workdir, ignore_errors=True)

    print(f"\n최장 트랜잭션 (초, {args.runs}회 중앙값 [최소~최대])  ※ 짧을수록 좋음")
    print(f"{'LLM 지연':>8}  {'구현 전':>20}  {'구현 후':>20}")
    for delay in sorted(before):
        cells = [
            f"{statistics.median(s) / 1000:.3f} [{min(s) / 1000:.3f}~{max(s) / 1000:.3f}]"
            for s in (before[delay], after[delay])
        ]
        print(f"{delay:>7}s  {cells[0]:>22}  {cells[1]:>22}")


if __name__ == "__main__":
    main()
