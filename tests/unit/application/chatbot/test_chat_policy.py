"""활성 범위와 노트 상태로 profile 을 어떻게 고르나, 그리고 잘못된 정책이 기동을 막나.

활성 범위는 턴의 `noteIds`·`projectIds` 유무이고 상태는 `noteStates` 입니다. 순서대로 처음 맞는
profile 을 고르고, 마지막은 조건이 없어야 합니다.
"""

import pytest
from pydantic import ValidationError

from heymoa.application.policies.chat import DelegationSpec
from heymoa.domain.value_objects.note_state import NoteState
from tests.factories.chat import turn as _turn
from tests.factories.policies import RENDERING, chat_policy, profile

NOTE = ("0NOTE00000001",)
PROJECT = ("0PROJECT00001",)


def _scoped() -> object:
    return chat_policy(
        note=profile(when={"notes": True}),
        project=profile(when={"projects": True}),
        workspace=profile(),
    )


@pytest.mark.parametrize(
    ("note_ids", "project_ids", "expected"),
    [
        (NOTE, (), "note"),
        (NOTE, PROJECT, "note"),
        ((), PROJECT, "project"),
        ((), (), "workspace"),
    ],
)
def test_활성_범위에_처음_맞는_profile_을_고른다(
    note_ids: tuple[str, ...], project_ids: tuple[str, ...], expected: str
) -> None:
    policy = _scoped()

    chosen = policy.select_profile(_turn(note_ids=note_ids, project_ids=project_ids))  # type: ignore[attr-defined]

    assert chosen.key == expected


def _stated() -> object:
    return chat_policy(
        meeting=profile(when={"meeting": True}),
        review=profile(when={"reviewable": True}),
        note=profile(when={"notes": True}),
        project=profile(when={"projects": True}),
        workspace=profile(),
    )


def _state(meeting: str, flow: str, note_id: str = NOTE[0]) -> NoteState:
    return NoteState(note_id, meeting, flow)


@pytest.mark.parametrize(
    ("states", "expected"),
    [
        ((_state("IN_PROGRESS", "DIARIZING"),), "meeting"),
        ((_state("PAUSED", "DIARIZING"),), "meeting"),
        ((_state("ENDED", "REVIEWABLE"),), "review"),
        ((_state("ENDED", "ANALYZING"),), "note"),
        ((_state("ENDED", "CONFIRMED"),), "note"),
        ((), "note"),
    ],
)
def test_노트_상태에_처음_맞는_profile_을_고른다(
    states: tuple[NoteState, ...], expected: str
) -> None:
    chosen = _stated().select_profile(_turn(note_ids=NOTE, note_states=states))  # type: ignore[attr-defined]

    assert chosen.key == expected


def test_회의_중이_검토보다_먼저다() -> None:
    """범위에 진행 중인 회의와 검토 가능한 회의가 같이 있으면 지금 진행 중인 회의가 급합니다."""
    states = (
        _state("IN_PROGRESS", "DIARIZING", "0NOTE00000001"),
        _state("ENDED", "REVIEWABLE", "0NOTE00000002"),
    )
    turn = _turn(note_ids=("0NOTE00000001", "0NOTE00000002"), note_states=states)

    assert _stated().select_profile(turn).key == "meeting"  # type: ignore[attr-defined]


def test_모르는_상태_값은_범위로_고른다() -> None:
    """server 가 값을 더해도 턴이 깨지지 않고, 지금처럼 범위로 고릅니다."""
    turn = _turn(note_ids=NOTE, note_states=(_state("ARCHIVED", "SOMETHING_NEW"),))

    assert _stated().select_profile(turn).key == "note"  # type: ignore[attr-defined]


def test_상태_축_profile_도_안_골라지면_거절한다() -> None:
    """노트 조건이 앞에 있으면 회의 중 profile 은 한 번도 안 골라집니다."""
    with pytest.raises(ValidationError, match="안 골라지는"):
        chat_policy(
            note=profile(when={"notes": True}),
            meeting=profile(when={"meeting": True}),
            workspace=profile(),
        )


def test_마지막_profile_에_조건이_있으면_거절한다() -> None:
    """고르지 못하는 범위가 생기면 그 턴은 갈 곳이 없습니다."""
    with pytest.raises(ValidationError, match="마지막 profile"):
        chat_policy(note=profile(when={"notes": True}))


def test_한_번도_안_골라지는_profile_을_거절한다() -> None:
    """앞 profile 이 범위를 다 가져가면 뒤 profile 의 지시문과 도구는 아무도 안 씁니다."""
    with pytest.raises(ValidationError, match="안 골라지는"):
        chat_policy(any=profile(), never=profile())


def test_없는_provider를_가리키면_거절한다() -> None:
    """모델에게 안 보이는 핸드오프 도구가 생겨서 그 역할이 조용히 아무것도 못 합니다."""
    with pytest.raises(ValidationError, match="없는 provider"):
        chat_policy(chat=profile(providers=["없음"]))


def test_안_쓰는_provider를_덮어쓰면_거절한다() -> None:
    """덮어쓴 값이 아무 데도 안 닿는데 고친 사람은 먹었다고 믿습니다."""
    with pytest.raises(ValidationError, match="안 쓰는 provider"):
        chat_policy(chat=profile(overrides={"linear": {"max_steps": 2}}))


def test_역할별_override가_provider에_얹힌다() -> None:
    policy = chat_policy(chat=profile(providers=["linear"], overrides={"linear": {"max_steps": 2}}))

    assert policy.select_profile(_turn()).providers["linear"].max_steps == 2


def test_override가_원본을_바꾸지_않는다() -> None:
    """**한 번 얹은 값이 다음 요청에 남으면** 다음 대화가 남의 예산으로 돕니다."""
    policy = chat_policy(chat=profile(providers=["linear"], overrides={"linear": {"max_steps": 2}}))

    policy.select_profile(_turn())

    assert policy.providers["linear"].max_steps == 8


def test_연동_안_된_provider는_안_내놓는다() -> None:
    """자격증명이 없는 곳으로 핸드오프하면 도구가 401로 실패합니다. 아예 안 보여줍니다."""
    assert (
        chat_policy(chat=profile(providers=["linear"]))
        .select_profile(_turn())
        .connected_providers(())
        == {}
    )


def test_연동된_provider만_남긴다() -> None:
    resolved = chat_policy(chat=profile(providers=["linear"])).select_profile(_turn())

    assert set(resolved.connected_providers(("linear", "github"))) == {"linear"}


def test_override의_모델_이름도_slug여야_한다() -> None:
    """**`model_copy(update=...)`는 validator를 안 돕니다.** 여기서 안 막으면 기동은
    통과하고 첫 handoff가 404입니다 — override 는 기동 검증의 대조 대상도 아니었습니다."""
    with pytest.raises(ValidationError, match="slug"):
        chat_policy(
            chat=profile(providers=["linear"], overrides={"linear": {"model": "gpt-5-mini"}})
        )


def test_override가_얹힌_provider가_기동_검증_대상이다() -> None:
    """대조가 기본값만 보면, 실제로 부르는 이름은 아무도 안 봅니다."""
    policy = chat_policy(
        chat=profile(providers=["linear"], overrides={"linear": {"model": "openai/gpt-5-mini"}})
    )

    assert "openai/gpt-5-mini" in {spec.model for spec in policy.call_specs()}


def test_맡기는_구조를_켜도_탐색_agent_가_없는_범위는_직결_지시문을_쓴다() -> None:
    """맡길 곳이 없는데 맡기는 지시문을 쓰면 모델이 보이지 않는 위임 도구를 부르려 합니다."""
    on = DelegationSpec(enabled=True, direct_prompt="chat/direct")
    policy = chat_policy(
        chat=profile(orchestrator={"model": "openai/gpt-5", "prompt": "chat/note"})
    )

    chosen = policy.model_copy(update={"delegation": on}).select_profile(_turn())

    assert chosen.orchestrator().prompt == "chat/direct"


def test_탐색_agent_의_결과_예산은_탐색_쪽_상한을_쓴다() -> None:
    """탐색 결과는 checkpoint 에 남지 않아 오케스트레이터와 다른 상한을 씁니다. 같으면 긴 회의의 대목이 잘립니다."""
    assert RENDERING.as_explorer().tool_result_chars == RENDERING.explorer_result_chars
