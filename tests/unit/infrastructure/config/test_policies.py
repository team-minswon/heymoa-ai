"""패키지에 담긴 yml이 실제로 읽히고, 프롬프트 이름이 서로 맞는가.

정책 자체의 규칙(순환 거절·역할 겹침 거절)은 `application/policies`가 갖고 그쪽에서 봅니다.
여기서 보는 것은 **파일이 패키지에 실려 있고 지금 코드로 파싱된다**는 것뿐입니다.
휠에서 yml이 빠지면 기동이 `FileNotFoundError`로 죽습니다.
"""

from heymoa.infrastructure.config.policies import (
    load_analysis_policy,
    load_chat_policy,
    load_prompts,
)


def test_섹션_정책이_패키지에서_읽힌다() -> None:
    assert load_analysis_policy().sections


def _budgets() -> dict[str, float]:
    policy = load_analysis_policy()
    return {section.key: policy.limits_for(section).timeout_seconds for section in policy.sections}


def test_insights만_예산이_넉넉하다() -> None:
    """25초로는 실제 회의 전사를 못 끝내서 이 섹션만 예외를 받았습니다.

    근거와 되돌리는 조건은 `docs/issues/APP-328-insights-section-timeout/spec.md`에 있습니다.
    """
    assert _budgets()["insights"] == 60


def test_나머지_섹션은_기본_예산을_쓴다() -> None:
    """올리면 이 둘의 회귀가 늦게 드러납니다. 예외는 insights 하나뿐입니다."""
    assert {key: value for key, value in _budgets().items() if key != "insights"} == {
        "overview": 25,
        "action_items": 25,
    }


def test_insights의_재시도는_기본_그대로다() -> None:
    """예산만 올렸습니다. 재시도를 같이 건드리면 최악 시간이 또 달라집니다."""
    policy = load_analysis_policy()
    insights = next(section for section in policy.sections if section.key == "insights")
    assert policy.limits_for(insights).retry == policy.limits.retry


def test_역할_정책이_패키지에서_읽힌다() -> None:
    assert load_chat_policy().profiles


def test_프롬프트_fallback이_패키지에서_읽힌다() -> None:
    assert load_prompts()


CODE_PROMPTS = {"chat/rejection"}
"""yml이 아니라 코드 상수로 있는 이름입니다 (`agent/builder.py`의 `REJECTION_PROMPT`).

거절 문구는 역할마다 다를 이유가 없어서 정책에 안 넣었습니다. 이름을 여기 베껴 적는
이유는 이 파일이 그래프 모듈을 import하지 않기 위해서고, 상수가 바뀌면 그쪽 테스트가 잡습니다.
"""


def _used_prompts() -> set[str]:
    chat = load_chat_policy()
    return (
        {section.prompt for section in load_analysis_policy().sections}
        | {spec.orchestrator.prompt for spec in chat.profiles.values()}
        | {spec.prompt for spec in chat.providers.values()}
        | CODE_PROMPTS
    )


def test_모든_프롬프트_이름에_fallback이_있다() -> None:
    """**없으면 그 노드가 첫 호출에서 `KeyError`로 죽습니다.**

    Langfuse를 켜도 마찬가지입니다. fallback은 조회 실패 대비가 아니라 인자라서
    이름이 없으면 조회를 시작하지도 못합니다.
    """
    assert _used_prompts() <= set(load_prompts())


def test_안_쓰는_fallback이_없다() -> None:
    """남아 있으면 프롬프트를 고치러 온 사람이 안 쓰는 것을 고칩니다."""
    assert set(load_prompts()) - _used_prompts() == set()


PROVIDER_PROMPTS = ("providers/linear", "providers/github")
"""도구를 여러 번 도는 자리입니다. 여기 서술 규칙만 본문까지 못박습니다.

호출마다 한 문장씩 알리게 하면 한 handoff에 최대 `max_steps`번 나갑니다. 그것을 첫 호출
앞 한 번과 국면 전환으로 줄인 것이 `docs/issues/APP-355-preamble-trim/spec.md`이고,
이 변경의 회귀를 잡는 자동 검사가 아래 셋뿐입니다. eval에는 provider handoff 케이스가 없습니다.
"""


def _narration(name: str) -> list[str]:
    """자리 설명인 첫 줄 뒤에 오는 서술 규칙입니다. 그 뒤는 자리마다 다릅니다."""
    return load_prompts()[name].strip().splitlines()[1:3]


def test_provider가_호출마다_알리라고_시키지_않는다() -> None:
    assert not [name for name in PROVIDER_PROMPTS if "도구를 부르기 전에" in load_prompts()[name]]


def test_provider가_첫_도구_앞에서는_알린다() -> None:
    assert [name for name in PROVIDER_PROMPTS if "첫 도구" in load_prompts()[name]] == list(
        PROVIDER_PROMPTS
    )


def test_provider_둘의_서술_규칙이_같다() -> None:
    """두 자리가 같은 규칙을 씁니다. 갈리면 한쪽만 고친 것입니다."""
    assert _narration("providers/linear") == _narration("providers/github")
