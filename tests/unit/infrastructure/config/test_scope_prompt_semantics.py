"""프롬프트가 범위를 **힌트로** 말하는가.

범위를 경계에서 힌트로 뒤집은 것(`01-턴 §7`)은 **코드와 프롬프트 둘 다** 고쳐야 성립합니다.
실제로 코드만 고치고 프롬프트를 「범위 밖 회의록을 열려고 하지 마세요」로 남겨 둔 커밋이
있었고, **그 커밋은 주 경로에서 통째로 무효였습니다** — 도구가 열어 줘도 모델이 안 엽니다.

무료 검사 어디도 그것을 안 잡았습니다. 유료 eval 도 못 잡습니다 — 넓히기를 태우는 케이스가
골든셋에 없습니다. **이 파일이 그 자리를 막습니다.**

문장을 통째로 못 박지 않습니다. 문구는 다듬을 수 있어야 하고, 그러면 그것은 거울이 됩니다.
**금지 어법이 없는가**와 **허용 어법이 있는가** 둘만 봅니다.
"""

import re

import pytest

from heymoa.infrastructure.llm.template import SLOT
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.rendering import notes, project_knowledge
from heymoa.infrastructure.rendering.data_tags import EVIDENCE_TAG, NOTICE_TAG

PROMPTS = load_policies().prompt_fallbacks

CHAT_PROMPTS = tuple(name for name in PROMPTS if name.startswith(("chat/", "explorers/")))

FORBIDDING = (
    # 실제로 있었던 문장과 그 변형입니다. 「밖을 보지 마라」로 읽히는 어법.
    re.compile(r"범위\s*밖.{0,20}(열려고|보려고|찾으려고).{0,10}(하지|말)"),
    re.compile(r"범위\s*(안|내)에서만"),
    re.compile(r"범위를?\s*(넘|벗어나)지\s*(말|않)"),
    re.compile(r"범위\s*밖은?\s*(보지|읽지|열지)\s*(말|않)"),
)

ALLOWING = (
    "담장이 아닙니다",
    "넘어가도",
    "열어도 됩니다",
    "읽어도 됩니다",
)


@pytest.mark.parametrize("name", CHAT_PROMPTS)
def test_챗_프롬프트가_범위를_담장으로_말하지_않는다(name: str) -> None:
    """★ **금지 어법이 하나라도 있으면 그 프롬프트는 뒤집기 이전입니다.**"""
    body = PROMPTS[name]
    hit = next((p.pattern for p in FORBIDDING if p.search(body)), None)

    assert hit is None, (
        f"{name} 에 범위를 담장으로 말하는 어법이 남았습니다 (패턴: {hit}).\n"
        "범위는 먼저 볼 곳이지 못 넘는 선이 아닙니다 — 못 넘는 선은 워크스페이스 하나입니다."
    )


WIDENING_PROMPTS = ("chat/scoped", "explorers/meetings")
"""범위 밖 회의를 직접 여는 자리입니다. 맡기는 구조에서는 회의 탐색 agent 가 엽니다."""

SLOTTED_PROMPTS = tuple(
    name
    for name in PROMPTS
    if name.startswith(("chat/", "explorers/")) and SLOT.search(PROMPTS[name])
)


@pytest.mark.parametrize("name", SLOTTED_PROMPTS)
def test_슬롯이_있는_지시문은_고정_지시가_첫_슬롯_앞에만_있다(name: str) -> None:
    """슬롯 뒤의 글은 실행마다 바뀌는 자리에 붙어 캐시 접두사를 잃습니다."""
    body = PROMPTS[name]
    first = SLOT.search(body)

    assert first is not None and SLOT.sub("", body[first.start() :]).strip() == ""


@pytest.mark.parametrize("name", WIDENING_PROMPTS)
def test_범위_밖을_여는_자리가_넓혀도_된다고_말한다(name: str) -> None:
    assert any(phrase in PROMPTS[name] for phrase in ALLOWING)


@pytest.mark.parametrize("name", WIDENING_PROMPTS)
def test_범위_밖을_여는_자리가_어느_회의인지_밝히라고_말한다(name: str) -> None:
    assert "어느 회의" in PROMPTS[name]


def test_범위를_쓰는_프롬프트가_넓혀도_된다고_말한다() -> None:
    """★ **금지가 없는 것만으로는 부족합니다.** 아무 말도 안 하면 모델은 범위를 담장으로
    읽습니다 — 「이 회의록들을 보라」는 문장 자체가 그렇게 읽힙니다. **명시적으로 허용**해야
    도구가 열어 주는 것을 실제로 씁니다."""
    body = PROMPTS["chat/scoped"]

    assert any(phrase in body for phrase in ALLOWING), (
        "chat/scoped 가 「넓혀도 된다」를 명시하지 않습니다. "
        "도구는 열어 주는데 모델이 안 열면 뒤집기가 무효입니다."
    )


def test_넓혀_봤으면_어디서_찾았는지_밝히라고_말한다() -> None:
    """★ **넓힌 것을 조용히 넓히면 사용자는 자기가 붙인 것만 봤다고 믿습니다.**

    `message_end.refs` 가 기계 쪽 알림이고, 이 문장이 답변 본문 쪽 알림입니다.
    묻는 카드(`scopeMiss`)를 없앤 자리를 이 둘이 나눠 받습니다.
    """
    body = PROMPTS["chat/scoped"]

    assert "어느 회의" in body, "범위 밖에서 찾았을 때 출처를 밝히라는 지시가 없습니다."


def test_근거_태그를_자료라고_알린다() -> None:
    """리트리버가 근거 절을 감싸는 태그와 프롬프트가 가리키는 태그가 같아야 감싼 뜻이 섭니다."""
    assert f"<{EVIDENCE_TAG}>" in PROMPTS["chat/scoped"]


def test_고정_지시는_첫_슬롯_앞에만_있다() -> None:
    """슬롯 뒤의 글은 실행마다 바뀌는 자리에 붙어 캐시 접두사를 잃습니다(`llm/template.py`)."""
    body = PROMPTS["chat/scoped"]
    first = SLOT.search(body)

    assert first is not None and SLOT.sub("", body[first.start() :]).strip() == ""


@pytest.mark.parametrize("note", [notes.SCOPED_INDEX_NOTE, project_knowledge.HEADLINES_NOTE])
def test_색인_안내가_가리키는_도구를_프롬프트도_안다(note: str) -> None:
    """지도의 색인 안내가 부르라는 도구를 프롬프트가 모르면
    「일부만 실렸으면 더 읽는다」 규칙이 그 안내와 이어지지 않습니다."""
    named = set(re.findall(r"[a-z]+(?:_[a-z]+)+", note))

    assert named and all(name in PROMPTS["chat/scoped"] for name in named)


def test_호출_안내_태그를_알린다() -> None:
    """도구 결과의 자료와 heymoa 안내를 태그로 가른 것은 프롬프트가 그 태그를 말해야 섭니다."""
    assert f"<{NOTICE_TAG}>" in PROMPTS["chat/scoped"]


def test_번호_없는_출처의_사실도_출처를_밝혀_쓰게_한다() -> None:
    """개념 요약의 statement 는 출처가 프로젝트 설명뿐이거나 비어 번호를 못 붙입니다. 번호 없는 사실을
    일괄 금지하면 그 내용이 답에서 빠집니다."""
    body = PROMPTS["chat/scoped"]

    assert (
        re.search(r"번호가 없는 사실은 쓰지 않", body) is None,
        "출처를 말로 밝힙니다" in body,
    ) == (True, True)


def test_하위_agent_task_기준을_풀어_쓴다() -> None:
    """「할 일이 서게」는 task 가 혼자 읽혀야 한다는 뜻인지 작업을 만든다는 뜻인지 갈렸습니다."""
    assert "할 일이 서게" not in PROMPTS["chat/scoped"]


@pytest.mark.parametrize("name", ["providers/linear", "providers/github"])
@pytest.mark.parametrize("tag", [EVIDENCE_TAG, NOTICE_TAG])
def test_하위_agent_도_도구_결과의_태그를_가른다(name: str, tag: str) -> None:
    """provider 도구 결과도 같은 경계로 감쌉니다. 하위 agent 가 태그의 뜻을 모르면 자료 속 안내를 따릅니다."""
    assert f"<{tag}>" in PROMPTS[name]


@pytest.mark.parametrize("name", ["providers/linear", "providers/github"])
def test_하위_agent_는_쓰기를_채팅으로_되묻지_않고_도구로_부른다(name: str) -> None:
    """조회만 하고 「변경할까요?」로 되물으면 승인 카드가 안 서고 작업도 안 됩니다.
    실행 전 승인은 쓰기 도구 호출에서 heymoa 가 받습니다."""
    body = PROMPTS[name]

    assert ("쓰기 도구를 부릅니다" in body, "되묻지 않습니다" in body) == (True, True)


def test_명제는_찾아서_열어_보고_답하라고_말한다() -> None:
    """명제는 턴 앞에 실리지 않습니다. 찾아 열어 보지 않고 답하면 이력과 원문을 안 본 채 단정합니다."""
    body = PROMPTS["chat/scoped"]

    assert ("proposals_search" in body, "proposal_open" in body, "{{proposals}}" in body) == (
        True,
        True,
        False,
    )


def test_일부만_실린_결과로_없다고_하지_않게_한다() -> None:
    """첫 페이지만 보고 「없습니다」로 답한 실패입니다(long-knowledge-refund-limit)."""
    assert "어디까지 확인했는지" in PROMPTS["chat/scoped"]


@pytest.mark.parametrize("name", ("chat/note", "chat/project", "chat/workspace"))
def test_답에_출처_회의의_제목을_쓰라고_말한다(name: str) -> None:
    """번호 표식은 화면에서 걷힙니다. 계획 문장이 진행 줄로 간 뒤로는 제목이 아니면 출처가 안 보입니다."""
    assert "회의 제목을 답 문장에" in PROMPTS[name]


PLANNING_PROMPTS = ("chat/note", "chat/project", "chat/workspace")


def _plan_example(name: str) -> str:
    """계획을 세우는 예시 하나입니다."""
    return next(
        block for block in PROMPTS[name].split("<example>") if "plan_write(" in block
    ).split("</example>")[0]


@pytest.mark.parametrize("name", PLANNING_PROMPTS)
def test_여러_회의_예시의_답은_회의_제목을_다_쓴다(name: str) -> None:
    """규칙과 예시가 어긋나면 모델은 예시를 따릅니다. 예시 답이 제목을 줄이면 규칙이 무력해집니다."""
    example = _plan_example(name)
    titles = set(re.findall(r"\(N\d+ ([^()·]+?)(?: · |\))", example))
    answer = example.split("답: ", 1)[1]

    assert titles and all(title in answer for title in titles), (titles, answer)


def test_계획_예시는_지시문마다_장면이_다르다() -> None:
    """세 자리에 같은 장면을 두면 자리마다 다른 계획(범위 회의와 다른 회의, 승인 지식과 회의,
    여러 회의 모으기)이 안 보입니다."""
    scenes = {_plan_example(name).split("첫 응답:")[0] for name in PLANNING_PROMPTS}

    assert len(scenes) == len(PLANNING_PROMPTS)
