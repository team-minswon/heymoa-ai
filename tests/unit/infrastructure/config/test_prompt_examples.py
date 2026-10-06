"""지시문 예시가 규칙과 실제로 붙는 도구에 맞는가.

규칙과 예시가 어긋나면 모델은 예시를 따릅니다. 예시가 없는 도구나 없는 칸을 부르면 모델도 그렇게 부르고,
strict 스키마가 그 호출을 거절해 턴이 한 바퀴 헛돕니다. 도구 이름과 스키마는 배포 정책으로 세운 그래프가
모델에 실제로 바인딩한 것에서 읽습니다. 카탈로그를 따로 읽으면 바인딩에서 빠진 도구를 못 봅니다.
"""

import ast
import re
from collections.abc import Iterator
from typing import Any

import pytest
from langchain_core.messages import AIMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import Field

from heymoa.application.dto.credentials import ToolCredentialsDto
from tests.doubles.chat_models import ScriptedModel
from tests.factories.chat import turn
from tests.unit.infrastructure.agent.chatbot.test_explorers import (
    NOTE,
    POLICIES,
    _call,
    _delegate,
    _report,
    _runner,
)

PROMPTS = POLICIES.prompt_fallbacks
PROJECT = "0PROJECT00001"

BOUND_PROMPTS = (
    "chat/guide/note",
    "chat/guide/project",
    "chat/guide/workspace",
    "explorers/meetings",
    "explorers/knowledge",
)
"""배포 profile 이 기본 지시문(`chat/base`)에 끼우는 안내 절과 탐색 지시문입니다. 예시는 안내 절에 있습니다.
`chat/scoped` 는 맡기기를 끈 조립에서만 붙습니다."""

ANSWER_PROMPTS = (
    "chat/scoped",
    "chat/guide/meeting",
    "chat/guide/review",
    "chat/guide/note",
    "chat/guide/project",
    "chat/guide/workspace",
)
BASE = "chat/base"
"""모든 profile 이 쓰는 기본 지시문입니다. 대본 모델은 이 이름으로 고릅니다."""

MARK = re.compile(r"\[([NKDP]\d+)\]")
NUMBER = re.compile(r"(?<![A-Za-z0-9])([NKDP]\d+)(?![0-9])")
CALL = re.compile(r"\b([a-z]+(?:_[a-z]+)+)\(")
_LITERAL = re.compile(r'"[^"]*"|\b(true|false)\b|\b([a-z_]+):')


class _Recording(ScriptedModel):
    """바인딩된 도구의 모델용 스키마를 이름별로 남깁니다."""

    schemas: dict[str, dict[str, Any]] = Field(default_factory=dict)
    """모델마다 따로 둡니다. 공유하면 지시문마다 바인딩이 아니라 모든 바인딩의 합집합을 보게 됩니다."""

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ScriptedModel":
        for each in tools:
            function = convert_to_openai_tool(each)["function"]
            self.schemas[function["name"]] = function.get("parameters", {})
        return super().bind_tools(tools, **kwargs)


async def _bind(models: dict[str, _Recording], **scope: Any) -> None:
    """한 턴을 돌려 대본 모델들이 도구를 바인딩하게 합니다. 외부 연동은 둘 다 연결된 것으로 칩니다."""
    runner = _runner(dict(models))
    credentials = ToolCredentialsDto({"linear": "linear-token", "github": "github-token"})
    async with runner.session(turn(**scope), credentials) as session:
        async for _ in session.stream():
            pass


@pytest.fixture(scope="module")
async def bound() -> dict[str, dict[str, dict[str, Any]]]:
    """지시문마다 바인딩된 도구 스키마입니다."""
    found: dict[str, dict[str, dict[str, Any]]] = {}
    for guide, scope in (
        ("chat/guide/project", {"note_ids": (), "project_ids": (PROJECT,)}),
        ("chat/guide/workspace", {"note_ids": ()}),
    ):
        model = _Recording(replies=[AIMessage("답입니다.")])
        await _bind({BASE: model}, **scope)
        found[guide] = model.schemas
    knowledge = _call("knowledge_explore", {"question": "질문", "goal": "찾을 것"}, "o2")
    models = {
        BASE: _Recording(
            replies=[AIMessage("", tool_calls=[_delegate("o1"), knowledge]), AIMessage("답.")]
        ),
        "explorers/meetings": _Recording(replies=[_report()]),
        "explorers/knowledge": _Recording(replies=[_report(call_id="k1")]),
    }
    await _bind(models, note_ids=(NOTE,), project_ids=(PROJECT,))
    found.update({prompt: model.schemas for prompt, model in models.items() if prompt != BASE})
    found["chat/guide/note"] = models[BASE].schemas
    return found


def _examples(prompt: str) -> list[str]:
    return [block.split("</example>")[0] for block in PROMPTS[prompt].split("<example>")[1:]]


def _body(text: str, start: int) -> str:
    """여는 괄호 뒤에서 짝이 맞는 닫는 괄호까지입니다. 따옴표 안의 괄호는 세지 않습니다."""
    depth, quoted, at = 1, False, start
    while depth:
        char = text[at]
        if char == '"':
            quoted = not quoted
        elif not quoted and char in "([{":
            depth += 1
        elif not quoted and char in ")]}":
            depth -= 1
        at += 1
    return text[start : at - 1]


def _as_python(body: str) -> str:
    """예시의 호출 표기(`{id: "t1"}`, `true`)를 파이썬 식으로 옮깁니다."""

    def swap(match: re.Match[str]) -> str:
        if match.group(1):
            return match.group(1).capitalize()
        if match.group(2):
            return f'"{match.group(2)}":'
        return match.group(0)

    return _LITERAL.sub(swap, body)


def _parse(body: str) -> dict[str, Any]:
    """키워드 인자만 받습니다. 위치 인자는 `*` 칸으로 남겨 스키마 대조에서 걸리게 합니다."""
    call = ast.parse(f"_({_as_python(body)})", mode="eval").body
    assert isinstance(call, ast.Call)
    args: dict[str, Any] = {kw.arg or "**": ast.literal_eval(kw.value) for kw in call.keywords}
    return args | ({"*": [ast.literal_eval(each) for each in call.args]} if call.args else {})


def _calls(prompt: str) -> Iterator[tuple[str, int, str, dict[str, Any]]]:
    for at, example in enumerate(_examples(prompt)):
        for match in CALL.finditer(example):
            yield prompt, at, match.group(1), _parse(_body(example, match.end()))


EXAMPLE_CALLS = [each for prompt in BOUND_PROMPTS for each in _calls(prompt)]
CALL_IDS = [f"{prompt}#{at}:{name}" for prompt, at, name, _ in EXAMPLE_CALLS]


def _mismatches(value: Any, schema: dict[str, Any], path: str) -> list[str]:
    """스키마의 칸·필수 칸·허용값과 어긋난 자리입니다."""
    if "enum" in schema:
        return [] if value in schema["enum"] else [f"{path}: {value!r} 는 허용값이 아닙니다"]
    if schema.get("type") == "array" and isinstance(value, list):
        item = schema.get("items", {})
        return [
            miss
            for at, each in enumerate(value)
            for miss in _mismatches(each, item, f"{path}[{at}]")
        ]
    if schema.get("type") != "object" or not isinstance(value, dict):
        return []
    properties = schema.get("properties", {})
    unknown = [f"{path}.{key}: 없는 칸입니다" for key in value if key not in properties]
    missing = [
        f"{path}.{key}: 필수 칸이 빠졌습니다"
        for key in schema.get("required", [])
        if key not in value
    ]
    nested = [
        miss
        for key, each in value.items()
        if key in properties
        for miss in _mismatches(each, properties[key], f"{path}.{key}")
    ]
    return unknown + missing + nested


@pytest.mark.parametrize(("prompt", "at", "name", "args"), EXAMPLE_CALLS, ids=CALL_IDS)
def test_예시가_부르는_도구는_그_지시문에_바인딩되는_도구다(
    bound: dict[str, dict[str, dict[str, Any]]],
    prompt: str,
    at: int,
    name: str,
    args: dict[str, Any],
) -> None:
    """없는 이름을 보고 배운 모델은 거절 갈래로 빠집니다."""
    assert name in bound[prompt], sorted(bound[prompt])


@pytest.mark.parametrize(("prompt", "at", "name", "args"), EXAMPLE_CALLS, ids=CALL_IDS)
def test_예시의_도구_인자는_바인딩되는_스키마의_칸과_허용값을_따른다(
    bound: dict[str, dict[str, dict[str, Any]]],
    prompt: str,
    at: int,
    name: str,
    args: dict[str, Any],
) -> None:
    """보고·계획 스키마는 strict 입니다. 예시가 없는 칸을 쓰거나 필수 칸을 빼면 그 호출이 거절됩니다."""
    schema = bound[prompt].get(name, {})

    assert _mismatches(args, schema, name) == []


def _answer(example: str) -> tuple[str, str]:
    """예시의 답 앞 글(근거·결과)과 답입니다."""
    head, _, answer = example.rpartition("답: ")
    return head, answer


ANSWERS = [
    (prompt, at, *_answer(example))
    for prompt in ANSWER_PROMPTS
    for at, example in enumerate(_examples(prompt))
]
ANSWER_IDS = [f"{prompt}#{at}" for prompt, at, _, _ in ANSWERS]


@pytest.mark.parametrize(("prompt", "at", "head", "answer"), ANSWERS, ids=ANSWER_IDS)
def test_예시_답의_근거_번호는_그_예시에_실린_번호다(
    prompt: str, at: int, head: str, answer: str
) -> None:
    """규칙은 「실린 번호만 씁니다」입니다. 예시가 안 실린 번호를 달면 모델은 번호를 지어내도 된다고 배웁니다."""
    shown = set(NUMBER.findall(head))

    assert sorted(set(MARK.findall(answer)) - shown) == []


@pytest.mark.parametrize(("prompt", "at", "head", "answer"), ANSWERS, ids=ANSWER_IDS)
def test_예시_답의_근거_번호는_마침표_뒤에_오지_않는다(
    prompt: str, at: int, head: str, answer: str
) -> None:
    """규칙은 「문장 끝, 마침표 앞」입니다. 마침표 뒤에 단 번호는 다음 문장의 첫머리로 읽힙니다."""
    assert re.findall(r"[.!?]\s*\[[NKDP]\d+\]", answer) == []


def _reported_refs(example: str) -> tuple[str, list[str]]:
    """보고 앞 글(결과)과 보고의 발견들이 단 근거 번호입니다."""
    head, _, _ = example.rpartition("report_findings(")
    report = _parse(_body(example, len(head) + len("report_findings(")))
    return head, [ref for each in report.get("findings", []) for ref in each.get("refs", [])]


REPORTS = [
    (prompt, at, *_reported_refs(example))
    for prompt in ("explorers/meetings", "explorers/knowledge")
    for at, example in enumerate(_examples(prompt))
]
REPORT_IDS = [f"{prompt}#{at}" for prompt, at, _, _ in REPORTS]


@pytest.mark.parametrize(("prompt", "at", "head", "refs"), REPORTS, ids=REPORT_IDS)
def test_예시_보고의_근거_번호는_그_예시의_결과에_실린_번호다(
    prompt: str, at: int, head: str, refs: list[str]
) -> None:
    """보고 쪽 규칙은 「그 사실이 실린 결과의 번호」입니다. 안 실린 번호를 단 발견은 코드가 버립니다."""
    assert sorted(set(refs) - set(NUMBER.findall(head))) == []


def test_지시문마다_바인딩_기록이_따로다(bound: dict[str, dict[str, dict[str, Any]]]) -> None:
    """홈 범위에는 승인 지식 탐색이 안 붙습니다. 기록을 공유하면 다른 범위의 도구가 섞여 보입니다."""
    assert "knowledge_explore" not in bound["chat/guide/workspace"]
