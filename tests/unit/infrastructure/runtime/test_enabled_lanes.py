"""`ENABLED_LANES` 로 같은 이미지를 서비스별로 나눠 띄우는가."""

import json
import os
import subprocess
import sys

import pytest
from pydantic import ValidationError

from heymoa.infrastructure.config.settings import (
    DeletionSettings,
    LiveSettings,
    RuntimeSettings,
)
from heymoa.infrastructure.runtime.config import Settings

LANE_MODULES = {
    "chat": "heymoa.infrastructure.runtime.lanes.chat",
    "meeting_analysis": "heymoa.infrastructure.runtime.lanes.meeting_analysis",
    "live": "heymoa.infrastructure.runtime.lanes.live",
    "deletion": "heymoa.infrastructure.runtime.lanes.deletion",
}


def _settings(enabled: str = "", **lanes: object) -> Settings:
    base = Settings.from_env()
    return Settings(
        database=base.database,
        llm=base.llm,
        server=base.server,
        runtime=RuntimeSettings(ENABLED_LANES=enabled),
        observability=base.observability,
        stream=base.stream,
        live=LiveSettings(**lanes.get("live", {})),  # type: ignore[arg-type]
        deletion=DeletionSettings(**lanes.get("deletion", {})),  # type: ignore[arg-type]
    )


def test_ENABLED_LANES_가_있으면_그_목록만_돕니다() -> None:
    settings = _settings("meeting_analysis, live", live={"LIVE_CONTEXT_ENABLED": False})

    assert [lane for lane in LANE_MODULES if settings.enables(lane)] == [
        "meeting_analysis",
        "live",
    ]


def test_ENABLED_LANES_가_비면_lane_스위치를_따릅니다() -> None:
    """배포 설정을 안 바꿔도 지금처럼 돕니다."""
    settings = _settings(deletion={"SQS_CONSUMER_ENABLED": True})

    assert [lane for lane in LANE_MODULES if settings.enables(lane)] == ["chat", "deletion"]


def test_모르는_lane_이름이면_기동에서_끊습니다() -> None:
    """오타로 lane 이 조용히 꺼지면 그 서비스는 아무 일도 안 합니다."""
    with pytest.raises(ValidationError, match="모르는 lane"):
        RuntimeSettings(ENABLED_LANES="chat,lvie")


def _serve(enabled: str) -> dict[str, object]:
    """진입점을 새 프로세스로 import 합니다. 이 시험 프로세스는 이미 lane 모듈을 다 import 했습니다."""
    probe = (
        "import json, sys\n"
        "from heymoa.main import app\n"
        f"modules = {json.dumps(LANE_MODULES)}\n"
        "print(json.dumps({\n"
        "    'loaded': [lane for lane, module in modules.items() if module in sys.modules],\n"
        "    'paths': sorted(app.openapi()['paths']),\n"
        "}))\n"
    )
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", probe],
        env={**os.environ, "ENABLED_LANES": enabled},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    result: dict[str, object] = json.loads(done.stdout.strip().splitlines()[-1])
    return result


def test_채팅만_도는_프로세스는_백그라운드_lane_모듈을_올리지_않습니다() -> None:
    assert _serve("chat")["loaded"] == ["chat"]


def test_백그라운드만_도는_프로세스는_헬스_체크만_엽니다() -> None:
    served = _serve("meeting_analysis,live,deletion")

    assert ("chat" in served["loaded"], served["paths"]) == (False, ["/health"])  # type: ignore[operator]


def test_켠_lane_목록은_이름순입니다() -> None:
    """resource 속성과 기동 로그가 설정의 적은 순서와 상관없이 같은 값이 되게 합니다."""
    assert _settings("live,chat").enabled_lanes() == ("chat", "live")


def test_모르는_lane_이름을_물으면_KeyError_입니다() -> None:
    with pytest.raises(KeyError):
        _settings().enables("unknown")
