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


def test_모든_profile_이_같은_도구를_쓴다() -> None:
    """상태마다 도구가 바뀌면 프롬프트 앞부분이 턴마다 달라져 캐시가 깨집니다."""
    policy = _stated()
    states = ((), (_state("IN_PROGRESS", "DIARIZING"),), (_state("ENDED", "REVIEWABLE"),))
    chosen = [
        policy.select_profile(_turn(note_ids=NOTE, note_states=each))  # type: ignore[attr-defined]
        for each in states
    ]

    assert len({(tuple(each.providers), tuple(each.explorers)) for each in chosen}) == 1


def test_profile_에_도구를_적으면_거절한다() -> None:
    """도구는 profile 이 고르지 않습니다. 적어 둔 값이 조용히 무시되면 고친 사람은 먹었다고 믿습니다."""
    with pytest.raises(ValidationError, match="explorers"):
        chat_policy(chat=profile(explorers=["meetings"]))


def test_연동_안_된_provider는_안_내놓는다() -> None:
    """자격증명이 없는 곳으로 핸드오프하면 도구가 401로 실패합니다. 아예 안 보여줍니다."""
    assert chat_policy().select_profile(_turn()).connected_providers(()) == {}


def test_연동된_provider만_남긴다() -> None:
    resolved = chat_policy().select_profile(_turn())

    assert set(resolved.connected_providers(("linear",))) == {"linear"}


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


def test_보조_블록을_고르는데_예산이_없으면_거절한다() -> None:
    """예산 없이 기동하면 블록이 조용히 빠져, 고른 사람은 실린다고 믿습니다."""
    with pytest.raises(ValidationError, match="sources"):
        chat_policy(chat=profile(context=["recent_transcript"]))
