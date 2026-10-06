"""ParlaMint-ES 원문 세션을 Codex 구독으로 한국어로 옮겨 번역 캐시에 씁니다.

`parlamint-ko` 하위 명령이 이 캐시를 읽어 번역본 데이터셋을 만듭니다. 줄 수·sequence·화자는
그대로 두고 본문만 옮깁니다. 묶음마다 호출 하나이고, 받은 sequence 가 빠지거나 빈 줄이면 빠진
줄만 다시 부릅니다.

경로는 둘입니다. `direct` 는 스페인어→한국어 한 번, `pivot` 은 스페인어→영어→한국어 두 번입니다.
`--trial` 은 회의 하나의 앞 묶음 하나를 두 경로로 옮겨 나란히 비교할 파일만 씁니다.

실행:
  uv run python -m scripts.migration.parlamint_translate --store <store> [--route direct] [세션 ...]
  uv run python -m scripts.migration.parlamint_translate --store <store> --trial <세션>
"""

import argparse
import asyncio
import json
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast

from langchain_core.messages import HumanMessage, SystemMessage

from benchmarks.datasets.loading import SpokenLine, load_store_sessions
from benchmarks.meeting_links.codex import CodexRegistry

_DATASET = "parlamint-es-meetings-30"
_CACHE = Path.home() / "heymoa-experiments" / "cross-meeting-links" / "translated-ko"
_CHUNK_LINES = 40
_ATTEMPTS = 3
_CONCURRENCY = 3
_MODEL = ("gpt-6-luna", "low")

_RULES = """- 입력의 모든 sequence 에 대해 정확히 한 줄씩, 같은 sequence 로 답합니다. 줄을 빼거나 합치지 않고 빈 문자열을 내지 않습니다.
- 내용을 덧붙이거나 요약하지 않습니다. 숫자·날짜·법안 이름은 그대로 옮깁니다.
- 사람 이름·정당·의회 그룹·기관 이름은 원문 표기(로마자)를 그대로 둡니다."""
_KO_STYLE = """- 실제 한국 회의에서 말하는 듯한 자연스러운 구어로 옮깁니다. 문어체·번역투를 피합니다.
- 의회 의례 표현은 뜻이 통하게 옮깁니다. 예: "Señorías" → "의원 여러분", "tiene la palabra" → "~ 의원님 말씀하시죠", "Muchas gracias, señora presidenta" → "의장님, 감사합니다"."""
_PROMPTS = {
    (
        "es",
        "ko",
    ): f"당신은 회의 녹취록 번역가입니다. 스페인어 의회 회의 발화를 한국어로 옮깁니다.\n\n{_KO_STYLE}\n{_RULES}",
    (
        "es",
        "en",
    ): f"You translate Spanish parliamentary meeting transcripts into faithful, natural spoken English.\n\n{_RULES}",
    (
        "en",
        "ko",
    ): f"당신은 회의 녹취록 번역가입니다. 스페인 의회 회의를 영어로 옮긴 발화를 한국어로 옮깁니다.\n\n{_KO_STYLE}\n{_RULES}",
}
_ROUTES = {"direct": (("es", "ko"),), "pivot": (("es", "en"), ("en", "ko"))}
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


class _Translator:
    def __init__(self) -> None:
        self._model = (
            CodexRegistry(*_MODEL)
            .chat_model(None)
            .with_structured_output(_SCHEMA, method="json_schema")
        )
        self.calls = 0

    async def chunk(
        self, lines: dict[int, tuple[str, str]], hop: tuple[str, str]
    ) -> dict[int, str]:
        """sequence → (화자, 글) 을 옮깁니다. 빠진 줄만 다시 부르고, 끝내 빠지면 멈춥니다."""
        done: dict[int, str] = {}
        for _ in range(_ATTEMPTS):
            wanted = {n: line for n, line in lines.items() if n not in done}
            if not wanted:
                return done
            body = "\n".join(
                json.dumps({"sequence": n, "speaker": s, "text": t}, ensure_ascii=False)
                for n, (s, t) in wanted.items()
            )
            self.calls += 1
            answer = await self._model.ainvoke([SystemMessage(_PROMPTS[hop]), HumanMessage(body)])
            for line in cast(dict[str, Any], answer)["lines"]:
                if line["sequence"] in wanted and line["text"].strip():
                    done[line["sequence"]] = line["text"].strip()
        if missing := sorted(set(lines) - set(done)):
            raise RuntimeError(f"{_ATTEMPTS}번 불러도 빠진 줄: {missing}")
        return done

    async def route(self, utterances: Sequence[SpokenLine], route: str) -> dict[int, str]:
        texts = {line.sequence: line.text for line in utterances}
        speakers = {line.sequence: line.speaker or "" for line in utterances}
        for hop in _ROUTES[route]:
            texts = await self.chunk({n: (speakers[n], t) for n, t in texts.items()}, hop)
        return texts


async def _translate_session(
    translator: _Translator, session_id: str, utterances: Sequence[SpokenLine], route: str
) -> None:
    path = _CACHE / f"{session_id}.json"
    if path.is_file():
        return
    gate = asyncio.Semaphore(_CONCURRENCY)

    async def one(chunk: Sequence[SpokenLine]) -> dict[int, str]:
        async with gate:
            return await translator.route(chunk, route)

    chunks = [utterances[i : i + _CHUNK_LINES] for i in range(0, len(utterances), _CHUNK_LINES)]
    lines: dict[int, str] = {}
    for part in await asyncio.gather(*(one(chunk) for chunk in chunks)):
        lines |= part
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {"model": "/".join(_MODEL), "route": route, "lines": lines},
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )


async def _trial(
    translator: _Translator, session_id: str, utterances: Sequence[SpokenLine]
) -> None:
    """앞 묶음 하나를 두 경로로 옮겨 원문과 나란히 `trial/<세션>.json` 에 씁니다."""
    head = utterances[:_CHUNK_LINES]
    result: dict[str, Any] = {
        "original": {line.sequence: [line.speaker, line.text] for line in head}
    }
    for route in _ROUTES:
        started, calls = time.monotonic(), translator.calls
        result[route] = await translator.route(head, route)
        result[f"{route}_seconds"] = round(time.monotonic() - started, 1)
        result[f"{route}_calls"] = translator.calls - calls
    path = _CACHE / "trial" / f"{session_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(path)


async def _main(store: Path, sessions: Sequence[str], route: str, trial: bool) -> None:
    loaded = {s.session_id: s for s in load_store_sessions(store / _DATASET)}
    translator = _Translator()
    for session_id in sessions or sorted(loaded):
        utterances = loaded[session_id].utterances
        if trial:
            await _trial(translator, session_id, utterances)
        else:
            started = time.monotonic()
            await _translate_session(translator, session_id, utterances, route)
            print(f"{session_id}\t{time.monotonic() - started:.0f}s\tcalls={translator.calls}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("sessions", nargs="*", help="비우면 원문 데이터셋의 세션 전부")
    parser.add_argument("--store", type=Path, required=True)
    parser.add_argument("--route", choices=tuple(_ROUTES), default="direct")
    parser.add_argument("--trial", action="store_true")
    args = parser.parse_args(argv)
    asyncio.run(_main(args.store, args.sessions, args.route, args.trial))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
