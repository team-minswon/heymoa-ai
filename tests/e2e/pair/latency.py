"""짝 검사에서 채팅 턴의 지연을 잽니다. 검사가 아니라 측정이라 값이 나빠도 실패로 만들지 않습니다.

벤치마크는 그래프를 프로세스 안에서 돌려 큐·스트림을 거친 첫 글자 지연을 못 잽니다. 여기서는
Valkey 스트림에 프레임이 선 시각으로 잽니다. 프레임 시각은 스트림 항목 id 의 밀리초(Valkey 가
`XADD` 때 찍은 벽시계)입니다.

기준은 `message_start` 프레임입니다. 요청을 보낸 호스트 시각에는 `docker compose exec` 를 띄우는
시간이 섞여서, 그것까지의 간격(`start_ms`)은 큐 대기의 상한으로만 따로 적습니다.
"""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

__all__ = ["START_EVENT", "TEXT_EVENT", "measure_turn", "record_latency"]

START_EVENT = "message_start"
"""워커가 턴을 잡아 처음 쓰는 프레임입니다. 그래프 지연의 기준점입니다."""

TEXT_EVENT = "token"
"""사용자에게 보이는 답 글자를 싣는 프레임입니다."""

THINKING_EVENT = "thinking_delta"
"""도구 앞 계획 문장을 싣는 진행 줄 프레임입니다. 도구를 부르는 턴에서 사용자가 처음 보는 것입니다."""


def measure_turn(sent_ms: int, frames: Sequence[Mapping[str, Any]]) -> dict[str, int | None]:
    """턴 시작부터 첫 텍스트 프레임·끝 프레임까지, 그리고 요청부터 턴 시작까지의 밀리초입니다.

    텍스트 없이 끝난 턴(승인 대기, 오류)은 첫 텍스트를 비웁니다. 시작 프레임이 없으면 첫 프레임을
    기준으로 씁니다.
    """
    start = next((_at(frame) for frame in frames if frame["event"] == START_EVENT), _at(frames[0]))
    first = next((_at(frame) for frame in frames if frame["event"] == TEXT_EVENT), None)
    thinking = next((_at(frame) for frame in frames if frame["event"] == THINKING_EVENT), None)
    return {
        "start_ms": start - sent_ms,
        "first_token_ms": None if first is None else first - start,
        "first_thinking_ms": None if thinking is None else thinking - start,
        "end_ms": _at(frames[-1]) - start,
    }


def record_latency(path: Path, test: str, sample: Mapping[str, int | None]) -> None:
    """한 턴을 JSON 한 줄로 덧붙입니다. 여러 실행을 모아 분위수를 낼 수 있게 지우지 않습니다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps({"test": test, **sample}, ensure_ascii=False) + "\n")


def _at(frame: Mapping[str, Any]) -> int:
    return int(str(frame["stream_id"]).split("-", 1)[0])
