"""패키지에 담긴 yml이 실제로 읽히고, 프롬프트 이름이 서로 맞는가.

정책 자체의 규칙(순환 거절·역할 겹침 거절)은 `application/policies`가 갖고 그쪽에서 봅니다.
여기서 보는 것은 **파일이 패키지에 실려 있고 지금 코드로 파싱된다**는 것뿐입니다.
휠에서 yml이 빠지면 기동이 `FileNotFoundError`로 죽습니다.
"""

import re

from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.infrastructure.policies.loading import load_policies

CODE_PROMPTS = {
    "providers/rejection",
    "chat/duplicate",
    "chat/refusal",
    "chat/repair",
    "explorers/retry",
}
"""이름은 정책 yml 이 아니라 코드 상수에 있고 본문은 `prompts.yml` 에 있는 프롬프트입니다
(`agent/builder.py`의 `REJECTION_PROMPT`·`DUPLICATE_PROMPT`·`REFUSAL_PROMPT`·`RETRY_PROMPT`,
`orchestrator/repair.py`의 `REPAIR_PROMPT`).

거절 문구와 중복 조회 안내는 역할마다 다를 이유가 없어서 정책에 안 넣었습니다. 이름을 여기 베껴 적는
이유는 이 파일이 그래프 모듈을 import하지 않기 위해서고, 상수가 바뀌면 그쪽 테스트가 잡습니다.
"""


def _prompt() -> str:
    return load_policies().prompt_fallbacks[ClassificationPolicy().prompt]


def _used_prompts() -> set[str]:
    chat = load_policies().chat
    return (
        {spec.orchestrator.prompt for spec in chat.profiles.values()}
        | {chat.delegation.direct_prompt}
        | {spec.guide for spec in chat.profiles.values() if spec.guide}
        | {spec.prompt for spec in chat.explorers.values()}
        | {spec.prompt for spec in chat.providers.values()}
        | {chat.web_search.prompt}
        | {ClassificationPolicy().prompt, load_policies().live.precision_judge.prompt}
        | {
            load_policies().meeting_analysis.assignments.prompt,
            load_policies().meeting_analysis.project_relations.prompt,
            load_policies().meeting_analysis.agenda_reading.prompt,
            load_policies().meeting_analysis.agenda_prose.prompt,
            load_policies().meeting_analysis.meeting_overview.prompt,
            load_policies().meeting_analysis.decision_synthesis.prompt,
            load_policies().meeting_analysis.agenda_reconciliation.prompt,
            load_policies().meeting_analysis.meeting_links.candidate.prompt,
            load_policies().meeting_analysis.meeting_links.verify.prompt,
            load_policies().meeting_analysis.meeting_links.agenda.prompt,
            load_policies().agendas.live.prompt,
            load_policies().agendas.final.prompt,
            load_policies().agendas.relation.prompt,
            load_policies().agendas.closing.prompt,
        }
        | CODE_PROMPTS
    )


def test_모든_프롬프트_이름에_fallback이_있다() -> None:
    """**없으면 그 노드가 첫 호출에서 `KeyError`로 죽습니다.**

    DB 원천도 마찬가지입니다. yml 은 대체 본문이자 배포가 활성화하는 정본이라, 이름이 없으면
    대체도 활성화도 못 합니다.
    """
    assert _used_prompts() <= set(load_policies().prompt_fallbacks)


def test_안_쓰는_fallback이_없다() -> None:
    """남아 있으면 프롬프트를 고치러 온 사람이 안 쓰는 것을 고칩니다."""
    assert set(load_policies().prompt_fallbacks) - _used_prompts() == set()


PROVIDER_PROMPTS = ("providers/linear", "providers/github", "providers/heymoa")
"""도구를 여러 번 도는 자리입니다. 여기 서술 규칙만 본문까지 못박습니다.

호출마다 한 문장씩 알리게 하면 한 handoff에 최대 `max_steps`번 나갑니다. 그것을 첫 호출
앞 한 번과 국면 전환으로 줄인 것이 `docs/issues/APP-355-preamble-trim/spec.md`이고,
이 변경의 회귀를 잡는 자동 검사가 아래 셋뿐입니다. eval에는 provider handoff 케이스가 없습니다.
"""


def _narration(name: str) -> list[str]:
    """「한 문장」으로 알리는 서술 규칙 줄입니다. 역할 줄과 서비스별 줄은 자리마다 다릅니다."""
    lines = load_policies().prompt_fallbacks[name].splitlines()
    return [line for line in lines if "한 문장" in line]


def test_provider가_호출마다_알리라고_시키지_않는다() -> None:
    assert not [
        name
        for name in PROVIDER_PROMPTS
        if "도구를 부르기 전에" in load_policies().prompt_fallbacks[name]
    ]


def test_provider가_첫_도구_앞에서는_알린다() -> None:
    assert [
        name for name in PROVIDER_PROMPTS if "첫 도구" in load_policies().prompt_fallbacks[name]
    ] == list(PROVIDER_PROMPTS)


def test_provider_둘의_서술_규칙이_같다() -> None:
    """두 자리가 같은 규칙을 씁니다. 갈리면 한쪽만 고친 것입니다."""
    assert _narration("providers/linear") == _narration("providers/github")


def test_live_context_classifier_prompt가_스키마가_강제하는_것을_다시_말하지_않는다() -> None:
    """이 문자열들이 되살아나면 그것은 스키마가 못 하는 일을 프롬프트가 떠맡는다는 뜻입니다.

    `strict=True` 로 스키마가 전달되지 않던 시절의 우회책이 6줄이었고, 그때 delta 를 100%
    잃었습니다. 다시 자라지 않게 막습니다.
    """
    prompt = _prompt()

    for banned in (
        "expectedTargetRevision",  # 필드가 없다 — snapshot 이 아는 값이다
        "contextAnchors",  # 필드가 없다
        "쓰지 않는 필드는 null",  # strict 모드가 강제한다
        "역할은 type이 아니라 role",  # 스키마가 role enum 으로 강제한다
        "raw delta 최대 7개",  # maxItems 가 강제한다
        "semantic unit 최대 7개",
    ):
        assert banned not in prompt, f"스키마가 강제하는 것을 프롬프트가 다시 말한다: {banned}"


def test_prompt는_wire_연산_이름을_쓰지_않는다() -> None:
    """모델이 고르는 것은 배열과 mode 이고, wire 연산은 `project` 가 파생합니다.
    프롬프트가 연산 이름을 쓰면 파생 규칙이 두 곳에 생겨 어긋날 때 알 수 없습니다.
    """
    prompt = _prompt()

    for operation in ("AMEND", "CORRECT", "REAFFIRM", "RETRACT", "RESOLVE"):
        # `RETRACTS` 는 근거 role 이라 남습니다. 낱말 경계로 가릅니다.
        assert not re.search(rf"\b{operation}\b", prompt), (
            f"wire 연산 이름이 프롬프트에 있다: {operation}"
        )


def test_안내_절은_기본_지시문의_줄을_다시_적지_않는다() -> None:
    """공통 규칙이 두 곳에 있으면 한쪽만 고쳐져 상황마다 규칙이 갈립니다."""
    policies = load_policies()
    base = {line for line in policies.prompt_fallbacks["chat/base"].splitlines() if line.strip()}
    guides = [spec.guide for spec in policies.chat.profiles.values() if spec.guide]
    repeated = {
        guide: base & set(policies.prompt_fallbacks[guide].splitlines()) for guide in guides
    }

    assert all(not lines for lines in repeated.values()), repeated
