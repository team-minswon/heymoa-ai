"""공개 회의 하나를 한국어로 옮깁니다. 줄 수·sequence·화자는 그대로 두고 본문만 바꿉니다.

묶음마다 Codex 구독 호출 하나이고, 모델은 sequence 별 번역문을 구조화 출력으로 냅니다. 받은 sequence 가
보낸 것과 다르거나 빈 줄이 있으면 그 묶음만 다시 부릅니다. 결과는 `translated/<세션>.json` 에 남겨
다시 옮기지 않습니다.
"""

import asyncio
import json
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from benchmarks.datasets.loading import SpokenLine, TranscriptSession
from benchmarks.meeting_links.data import EXPERIMENT_HOME

__all__ = ["CHUNK_LINES", "translate_session", "translated_path"]

CHUNK_LINES = 40
_ATTEMPTS = 3
_SYSTEM = """당신은 회의 녹취록 번역가입니다. 영어 회의 발화를 한국어로 옮깁니다.

- 회의에서 실제로 말하는 듯한 자연스러운 한국어 구어체로 옮깁니다. 문어체·번역투를 피합니다.
- 사람 이름·회사명·제품명·기술 용어 고유명사는 원문 그대로 둡니다.
- 맞장구·감탄사("Mm-hmm", "Okay", "Yeah")도 짧은 한국어 구어("음", "네", "그래요")로 옮깁니다. 줄을 빼거나 합치지 않습니다.
- 입력의 모든 sequence 에 대해 정확히 한 줄씩, 같은 sequence 로 답합니다. 빈 문자열을 내지 않습니다.
- 내용을 덧붙이거나 요약하지 않습니다."""
_SCHEMA: dict[str, Any] = {
    "name": "translation",
    "schema": {
        "type": "object",
        "properties": {
            "lines": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"sequence": {"type": "integer"}, "text": {"type": "string"}},
                    "required": ["sequence", "text"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["lines"],
        "additionalProperties": False,
    },
}


def translated_path(session_id: str) -> Path:
    return EXPERIMENT_HOME / "translated" / f"{session_id.replace('/', '__')}.json"


async def translate_session(
    model: BaseChatModel, session: TranscriptSession, gate: asyncio.Semaphore
) -> TranscriptSession:
    """캐시가 있으면 읽고, 없으면 묶음마다 옮겨 캐시에 씁니다.

    Raises:
        RuntimeError: 한 묶음이 `_ATTEMPTS` 번 모두 줄이 빠지거나 비었습니다.
    """
    path = translated_path(session.session_id)
    if path.exists():
        return TranscriptSession.model_validate_json(path.read_text(encoding="utf-8"))
    lines = session.utterances
    chunks = [lines[i : i + CHUNK_LINES] for i in range(0, len(lines), CHUNK_LINES)]
    texts: dict[int, str] = {}
    for done in await asyncio.gather(*(_translate_chunk(model, c, gate) for c in chunks)):
        texts |= done
    translated = session.model_copy(
        update={"utterances": tuple(_with_text(line, texts[line.sequence]) for line in lines)}
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(translated.model_dump_json(), encoding="utf-8")
    return translated


async def _translate_chunk(
    model: BaseChatModel, chunk: tuple[SpokenLine, ...], gate: asyncio.Semaphore
) -> dict[int, str]:
    wanted = {line.sequence for line in chunk}
    rendered = json.dumps(
        [{"sequence": line.sequence, "speaker": line.speaker, "text": line.text} for line in chunk],
        ensure_ascii=False,
    )
    runnable = model.with_structured_output(_SCHEMA, method="json_schema")
    problem = ""
    for _ in range(_ATTEMPTS):
        async with gate:
            raw: Any = await runnable.ainvoke([SystemMessage(_SYSTEM), HumanMessage(rendered)])
        texts = {int(item["sequence"]): str(item["text"]).strip() for item in raw["lines"]}
        if set(texts) == wanted and all(texts.values()):
            return texts
        problem = (
            f"빠진 줄 {sorted(wanted - set(texts))}, 빈 줄 {[s for s, t in texts.items() if not t]}"
        )
    raise RuntimeError(f"{chunk[0].sequence}~{chunk[-1].sequence} 묶음 번역 실패: {problem}")


def _with_text(line: SpokenLine, text: str) -> SpokenLine:
    return line.model_copy(update={"text": text})
