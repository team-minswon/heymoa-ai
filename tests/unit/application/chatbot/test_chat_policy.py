"""어느 대화가 어느 역할로 가나, 그리고 잘못된 정책이 기동을 막나.

역할 선택은 옛날에 `profile_key(kind, scope)` 함수였습니다. 데이터로 옮겨서 축이 늘어도
코드가 안 바뀌지만, 대신 **갈 곳 없는 대화**와 **겹치는 역할**을 검증이 막아야 합니다.
"""

import pytest
from pydantic import ValidationError

from heymoa.application.policies.chat import ChatPolicy
from heymoa.domain.entities.chat import ChatKind, ChatScope, ChatTurn

LIMITS = {"history": {"demote_after": 4, "max_chars": 8000}, "orchestrator_steps": 6}

PROVIDERS = {
    "linear": {
        "model": "gpt-5",
        "prompt": "providers/linear",
        "max_steps": 8,
        "intents": {"create": {"tools": ["linear.write"]}},
    }
}


def _profile(**overrides: object) -> dict[str, object]:
    return {
        "context": "note_index",
        "orchestrator": {"model": "gpt-5", "prompt": "chat/workspace"},
        **overrides,
    }


def _policy(**profiles: dict[str, object]) -> ChatPolicy:
    return ChatPolicy.model_validate(
        {"limits": LIMITS, "providers": PROVIDERS, "profiles": profiles}
    )


def _turn(scope: ChatScope, kind: ChatKind) -> ChatTurn:
    return ChatTurn(
        chat_id="c1",
        message="질문",
        scope=scope,
        workspace_id="w1",
        chat_kind=kind,
        note_id="n1",
    )


ALL_AXES = _policy(
    meeting=_profile(when={"scope": "note", "kind": "shared"}, context="whole_note"),
    note=_profile(when={"scope": "note"}, context="whole_note"),
    workspace=_profile(when={}),
)
"""지금 `profiles.yml`과 같은 모양입니다. 조건 개수가 0·1·2로 갈립니다."""


@pytest.mark.parametrize(
    ("scope", "kind", "expected"),
    [
        (ChatScope.WORKSPACE, ChatKind.PERSONAL, "workspace"),
        (ChatScope.WORKSPACE, ChatKind.SHARED, "workspace"),
        (ChatScope.NOTE, ChatKind.SHARED, "meeting"),
        (ChatScope.NOTE, ChatKind.PERSONAL, "note"),
    ],
)
def test_역할은_scope와_kind가_함께_정한다(
    scope: ChatScope, kind: ChatKind, expected: str
) -> None:
    """**`scope`만으로는 안 갈립니다** — 공유 챗봇과 노트 개인 챗봇이 둘 다 `note`로 옵니다."""
    assert ALL_AXES.select(_turn(scope, kind)).key == expected


def test_조건을_더_많이_적은_쪽이_이긴다() -> None:
    """`meeting`과 `note`가 둘 다 걸리는 대화에서 좁은 쪽으로 갑니다."""
    resolved = ALL_AXES.select(_turn(ChatScope.NOTE, ChatKind.SHARED))

    assert resolved.spec.when.specificity == 2


def test_갈_곳_없는_대화가_있으면_거절한다() -> None:
    """**기동 때 막습니다.** 안 막으면 그 조합의 첫 요청에서 `max()`가 빈 목록으로 터집니다."""
    with pytest.raises(ValidationError, match="갈 역할이 없습니다"):
        _policy(note=_profile(when={"scope": "note"}))


def test_같은_대화에_역할이_겹치면_거절한다() -> None:
    """조건 개수가 같으면 어느 쪽이 이길지는 dict 순서입니다. 그건 정책이 아닙니다."""
    with pytest.raises(ValidationError, match="겹칩니다"):
        _policy(
            a=_profile(when={"scope": "note"}),
            b=_profile(when={"scope": "note"}),
            fallback=_profile(when={}),
        )


def test_없는_provider를_가리키면_거절한다() -> None:
    """모델에게 안 보이는 핸드오프 도구가 생겨서 그 역할이 조용히 아무것도 못 합니다."""
    with pytest.raises(ValidationError, match="없는 provider"):
        _policy(workspace=_profile(when={}, providers=["없음"]))


def test_안_쓰는_provider를_덮어쓰면_거절한다() -> None:
    """덮어쓴 값이 아무 데도 안 닿는데 고친 사람은 먹었다고 믿습니다."""
    with pytest.raises(ValidationError, match="안 쓰는 provider"):
        _policy(workspace=_profile(when={}, overrides={"linear": {"max_steps": 2}}))


def test_역할별_override가_provider에_얹힌다() -> None:
    policy = _policy(
        workspace=_profile(when={}, providers=["linear"], overrides={"linear": {"max_steps": 2}})
    )

    assert policy.select(_turn(ChatScope.WORKSPACE, ChatKind.PERSONAL)).providers[
        "linear"
    ].max_steps == 2


def test_override가_원본을_바꾸지_않는다() -> None:
    """**한 번 얹은 값이 다음 요청에 남으면** 다른 역할의 대화가 남의 예산으로 돕니다."""
    policy = _policy(
        workspace=_profile(when={}, providers=["linear"], overrides={"linear": {"max_steps": 2}})
    )

    policy.select(_turn(ChatScope.WORKSPACE, ChatKind.PERSONAL))

    assert policy.providers["linear"].max_steps == 8


def test_연동_안_된_provider는_안_내놓는다() -> None:
    """자격증명이 없는 곳으로 핸드오프하면 도구가 401로 실패합니다. 아예 안 보여줍니다."""
    resolved = _policy(workspace=_profile(when={}, providers=["linear"])).select(
        _turn(ChatScope.WORKSPACE, ChatKind.PERSONAL)
    )

    assert resolved.connected(()) == {}


def test_연동된_provider만_남긴다() -> None:
    resolved = _policy(workspace=_profile(when={}, providers=["linear"])).select(
        _turn(ChatScope.WORKSPACE, ChatKind.PERSONAL)
    )

    assert set(resolved.connected(("linear", "github"))) == {"linear"}
