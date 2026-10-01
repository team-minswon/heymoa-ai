"""자격 증명이 틀리면 lane 이 서고, 고치면 재기동으로 돌아오는가.

**둘 다 컨테이너에서만 잽니다.** 잘못된 키를 실제로 넣어 봐야 provider 401 이 오고,
재기동을 실제로 해 봐야 복구 경로가 도는지 알 수 있습니다 — 손으로 잴 때 DB 를 미리
고쳐 놓고 "복구됐다" 고 읽은 적이 있습니다.
"""

import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.pair]

COMPOSE = Path(__file__).resolve().parents[3] / "infra"
NOTE = "0K9GVJT2C4N01"


def _restart(**env: str) -> None:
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
        env={**os.environ, "TOOLCALL": "1", "PAIR_NOTE_ID": NOTE, **env},
        capture_output=True,
        check=True,
    )


def _wait(read: Callable[[], str], expected: str, *, seconds: int = 90) -> str:
    """관계를 켠 게이트(시간 상한 30초)에서는 발화 뒤 배치까지 40초 남짓 걸려, 게이트보다 넉넉히 기다립니다."""
    deadline = time.monotonic() + seconds
    seen = ""
    while time.monotonic() < deadline:
        seen = read()
        if seen == expected:
            return seen
        time.sleep(2)
    return seen


@pytest.fixture(scope="module")
def blocked(seeded: None, say: Callable[[str], None], ai_sql: Callable[[str], str]) -> str:
    _restart(LLM_API_KEY="wrong-key", EXPECT_KEY="pair-test")
    say("자격 증명 확인용 발화")
    return _wait(
        lambda: ai_sql(f"SELECT lane_status FROM live_context_progress WHERE note_id='{NOTE}'"),
        "BLOCKED_AUTH",
    )


def test_모델_401은_lane을_세웁니다(blocked: str) -> None:
    """**안 세우면 poll 간격으로 유료 호출이 영원히 나갑니다.**"""
    assert blocked == "BLOCKED_AUTH"


def test_차단된_뒤에는_모델을_안_부릅니다(blocked: str) -> None:
    """**여기가 이 수정의 값입니다.** 고치기 전이면 8초에 여덟 번 나갔습니다."""
    before = _model_calls()
    time.sleep(8)

    assert _model_calls() == before


def _model_calls() -> int:
    done = subprocess.run(
        [
            "docker",
            "compose",
            "-f",
            "compose.pair.yml",
            "exec",
            "-T",
            "ai",
            "python",
            "-c",
            "import json,urllib.request;print(json.load(urllib.request.urlopen('http://fake-model:8100/seen'))['count'])",
        ],
        cwd=COMPOSE,
        capture_output=True,
        text=True,
        check=True,
    )
    return int(done.stdout.strip())


def test_정상_키로_재기동하면_되살아납니다(blocked: str, ai_sql: Callable[[str], str]) -> None:
    """**폴링은 `ACTIVE` 만 고릅니다.** 기동 때 되살리지 않으면 영영 안 돌아옵니다."""
    _restart(LLM_API_KEY="pair-test", EXPECT_KEY="pair-test", TOOLCALL="1", PAIR_NOTE_ID=NOTE)

    assert (
        _wait(
            lambda: ai_sql(f"SELECT lane_status FROM live_context_progress WHERE note_id='{NOTE}'"),
            "ACTIVE",
        )
        == "ACTIVE"
    )
