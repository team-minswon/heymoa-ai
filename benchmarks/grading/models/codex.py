"""등급 판정자를 Codex 구독(`codex exec`)으로 부릅니다. 게이트웨이 과금을 안 지납니다.

`Judge` 와 같은 답(`Judgment`)이고 나가는 길만 다릅니다. 지시는 부르는 쪽이 만들어 넘깁니다. 호출마다
`codex exec` 프로세스 하나를 띄우고 지시는 stdin 으로 넣습니다. 답 모양은 `--output-schema` 가 강제합니다.
"""

import asyncio
import json
import tempfile
from collections.abc import Awaitable, Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from benchmarks.grading.models.judge import JudgeError, Subject, render_subject
from benchmarks.grading.models.rubric import FixTag, GateAnswer, Judgment

__all__ = ["CodexJudge", "CodexRun", "run_codex"]

type CodexRun = Callable[[str, Mapping[str, Any]], Awaitable[str]]
"""지시와 출력 스키마를 받아 codex 의 마지막 답 문자열을 돌려줍니다."""

# 등급·태그·이유만 받습니다. 나머지 칸(안전·schema·한국어)은 후보 판정 자리만 씁니다.
_SCHEMA: Mapping[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["grade", "fix_tag", "reason"],
    "properties": {
        "grade": {"type": "integer", "minimum": 1, "maximum": 5},
        "fix_tag": {"type": "string", "enum": [tag.value for tag in FixTag]},
        "reason": {"type": "string"},
    },
}


_GATE: Mapping[str, Any] = {"type": "string", "enum": [answer.value for answer in GateAnswer]}


def _schema_with(gates: tuple[str, ...]) -> Mapping[str, Any]:
    if not gates:
        return _SCHEMA
    return {
        **_SCHEMA,
        "required": [*_SCHEMA["required"], *gates],
        "properties": {**_SCHEMA["properties"], **dict.fromkeys(gates, _GATE)},
    }


class CodexJudge:
    """판정자 지시 하나로 판정합니다. `Judge` 와 같은 `grade` 를 냅니다."""

    def __init__(self, run: CodexRun, system: str, gates: Iterable[str] = ()) -> None:
        """Args:
        gates: 루브릭이 등급과 따로 묻는 칸(`Rubric.gates`)입니다. 스키마에 필수 칸(참·거짓·해당 없음)으로 더합니다.
        """
        self._run = run
        self._system = system
        self._schema = _schema_with(tuple(gates))

    async def grade(self, subject: Subject) -> Judgment:
        """단위 하나의 등급입니다.

        Raises:
            JudgeError: 답이 판정 형식에 안 맞습니다. 호출 자체의 실패는 그대로 올라갑니다.
        """
        answer = await self._run(
            f"{self._system}\n\n---\n\n{render_subject(subject)}", self._schema
        )
        try:
            return Judgment.model_validate_json(answer)
        except ValidationError as error:
            raise JudgeError(f"판정 형식이 아닙니다: {error.error_count()}건") from error


async def run_codex(
    prompt: str, schema: Mapping[str, Any], *, model: str, effort: str, timeout_seconds: float
) -> str:
    """빈 임시 폴더에서 읽기 전용으로 `codex exec` 를 한 번 돌립니다.

    Raises:
        RuntimeError: 시간 초과, 0 이 아닌 종료 코드, 답 파일 없음.
    """
    with tempfile.TemporaryDirectory(prefix="codex-judge-") as folder:
        root = Path(folder)
        schema_path, out_path = root / "schema.json", root / "out.json"
        schema_path.write_text(json.dumps(schema, ensure_ascii=False))
        proc = await asyncio.create_subprocess_exec(
            *("codex", "exec", "--skip-git-repo-check", "--ephemeral", "--ignore-rules"),
            *("-s", "read-only", "-C", folder, "-m", model),
            *("-c", f'model_reasoning_effort="{effort}"'),
            *("--output-schema", str(schema_path), "-o", str(out_path), "-"),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
            cwd=folder,
        )
        try:
            _, err = await asyncio.wait_for(proc.communicate(prompt.encode()), timeout_seconds)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise RuntimeError("codex exec 시간 초과") from None
        if proc.returncode != 0 or not out_path.exists():
            raise RuntimeError(f"codex exec 실패 rc={proc.returncode}: {err.decode()[-300:]}")
        return out_path.read_text("utf-8")
