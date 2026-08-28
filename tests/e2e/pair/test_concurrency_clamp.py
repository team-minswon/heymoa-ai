"""동시 실행 상한이 커넥션 풀 안으로 잘리는가.

**단위 테스트는 조립까지만 봅니다.** 환경변수가 컨테이너에 실제로 전달되는지, 그 값이
경고와 함께 잘리는지는 여기서만 보입니다.
"""

import os
import subprocess
from pathlib import Path

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.pair]

COMPOSE = Path(__file__).resolve().parents[3] / "infra"


def test_풀보다_큰_설정은_경고와_함께_잘립니다(seeded: None) -> None:
    """**상한이 풀보다 크면 아무것도 안 막습니다.** 설정을 믿지 않고 조립에서 자릅니다."""
    subprocess.run(
        [
            "docker",
            "compose",
            "-f",
            "compose.pair.yml",
            "up",
            "-d",
            "--force-recreate",
            "--wait",
            "ai",
        ],
        cwd=COMPOSE,
        env={**os.environ, "LIVE_CONTEXT_MAX_CONCURRENCY": "99"},
        capture_output=True,
        check=True,
    )
    logs = subprocess.run(
        ["docker", "compose", "-f", "compose.pair.yml", "logs", "ai", "--since", "60s"],
        cwd=COMPOSE,
        capture_output=True,
        text=True,
        check=True,
    ).stdout

    assert "configured=99 capped=5 pool=15" in logs
