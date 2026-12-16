"""판정자를 Codex 구독(`codex exec`)으로 부릅니다. 게이트웨이 과금을 안 지납니다.

등급 판정자(`CodexJudge`)는 `Judge` 와 같은 답(`Judgment`)이고 나가는 길만 다릅니다. 주장 판정 과제는
`ask_judge` 로 구조화 출력을 받으므로 그 자리만 흉내 내는 대역(`CodexStructuredModel`)을 씁니다. 호출마다
`codex exec` 프로세스 하나를 띄우고 지시는 stdin 으로 넣습니다. 답 모양은 `--output-schema` 가 강제합니다.

**계측(원장·녹음)을 지나지 않습니다.** 그래서 `--replay` 로 다시 채점할 수 없고 판정마다 다시 부릅니다.
"""

import asyncio
import json
import tempfile
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatResult
from langchain_core.runnables import Runnable, RunnableLambda
from langchain_core.utils.function_calling import convert_to_openai_function
from pydantic import BaseModel, ValidationError

from benchmarks.grading.models.judge import JudgeError, Subject, render_subject
from benchmarks.grading.models.judge_text import JudgeText
from benchmarks.grading.models.rubric import Judgment

__all__ = ["CodexJudge", "CodexRun", "CodexStructuredModel", "run_codex"]

type CodexRun = Callable[[str, Mapping[str, Any]], Awaitable[str]]
"""지시와 출력 스키마를 받아 codex 의 마지막 답 문자열을 돌려줍니다."""


def _schema_with(gates: tuple[str, ...], text: JudgeText) -> Mapping[str, Any]:
    """등급·태그·이유와 루브릭이 따로 묻는 칸입니다. 나머지 칸(안전·schema·한국어)은 후보 판정 자리만 씁니다."""
    schema: dict[str, Any] = {
        "type": "object",
        "additionalProperties": False,
        "required": ["grade", "fix_tag", "reason"],
        "properties": {
            "grade": {"type": "integer", "minimum": 1, "maximum": 5},
            "fix_tag": {"type": "string", "enum": text.tag_labels()},
            "reason": {"type": "string"},
        },
    }
    if gates:
        answer = {"type": "string", "enum": text.answer_labels()}
        schema["required"] = [*schema["required"], *gates]
        schema["properties"] = {**schema["properties"], **dict.fromkeys(gates, answer)}
    return schema


class CodexJudge:
    """판정자 지시 하나로 판정합니다. `Judge` 와 같은 `grade` 를 냅니다."""

    def __init__(
        self, run: CodexRun, system: str, text: JudgeText, gates: Iterable[str] = ()
    ) -> None:
        """Args:
        gates: 루브릭이 등급과 따로 묻는 칸(`Rubric.gates`)입니다. 스키마에 필수 칸(참·거짓·해당 없음)으로 더합니다.
        """
        self._run = run
        self._system = system
        self._text = text
        self._schema = _schema_with(tuple(gates), text)

    async def grade(self, subject: Subject) -> Judgment:
        """단위 하나의 등급입니다.

        Raises:
            JudgeError: 답이 판정 형식에 안 맞습니다. 호출 자체의 실패는 그대로 올라갑니다.
        """
        answer = await self._run(
            f"{self._system}\n\n---\n\n{render_subject(subject, self._text)}", self._schema
        )
        try:
            raw = json.loads(answer)
            return self._text.to_judgment(raw if isinstance(raw, dict) else {})
        except ValidationError as error:
            raise JudgeError(f"판정 형식이 아닙니다: {error.error_count()}건") from error
        except json.JSONDecodeError as error:
            raise JudgeError("판정 형식이 아닙니다: JSON 이 아닙니다") from error


# 두 판정자는 같은 `codex exec` 호출과 답 검사를 나눠 써 한 파일에 둡니다.
class CodexStructuredModel(BaseChatModel):
    """주장 판정 과제가 쓰는 `with_structured_output(schema).ainvoke(메시지)` 만 흉내 냅니다.

    스키마는 Codex 가 받는 엄격한 모양(모든 칸 필수, 모르는 칸 금지)으로 바꿔 넘기고, 답은 스키마로 검사해
    `ask_judge` 가 읽는 `raw`·`parsed`·`parsing_error` 로 돌려줍니다. 그 밖의 호출은 받지 않습니다.
    """

    run: Callable[[str, Mapping[str, Any]], Awaitable[str]]

    @property
    def _llm_type(self) -> str:
        return "codex-exec"

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        raise NotImplementedError("Codex 대역은 구조화 출력만 냅니다")

    def with_structured_output(
        self, schema: dict[str, Any] | type, *, include_raw: bool = False, **kwargs: Any
    ) -> Runnable[LanguageModelInput, dict[str, Any] | BaseModel]:
        if not (isinstance(schema, type) and issubclass(schema, BaseModel)):
            raise TypeError(f"Codex 대역은 pydantic 스키마만 받습니다: {schema!r}")
        shape = schema
        strict = convert_to_openai_function(shape, strict=True)["parameters"]

        async def answer(messages: LanguageModelInput) -> dict[str, Any] | BaseModel:
            text = await self.run(_prompt_of(messages), strict)
            try:
                parsed: BaseModel | None = shape.model_validate_json(text)
                error: Exception | None = None
            except ValidationError as failed:
                parsed, error = None, failed
            if not include_raw:
                if parsed is None:
                    raise JudgeError(f"판정 형식이 아닙니다: {error}")
                return parsed
            return {"raw": _as_tool_call(shape, text), "parsed": parsed, "parsing_error": error}

        return RunnableLambda(answer)


def _prompt_of(messages: LanguageModelInput) -> str:
    """메시지들을 지시 하나로 잇습니다. 시스템 지시가 앞에 옵니다."""
    listed = messages if isinstance(messages, Sequence) and not isinstance(messages, str) else []
    return "\n\n---\n\n".join(str(m.content) for m in listed if isinstance(m, BaseMessage))


def _as_tool_call(shape: type[BaseModel], text: str) -> AIMessage:
    """`ask_judge` 가 판정자 원문을 도구 인자로 남기므로 같은 모양으로 싣습니다. JSON 이 아니면 인자가 없습니다."""
    try:
        args = json.loads(text)
    except json.JSONDecodeError:
        return AIMessage(content=text)
    if not isinstance(args, dict):
        return AIMessage(content=text)
    return AIMessage(content="", tool_calls=[{"name": shape.__name__, "args": args, "id": "codex"}])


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
