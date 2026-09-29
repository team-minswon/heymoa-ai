from heymoa.infrastructure.policies.loading import load_policies


def test_live_prompt는_안건과_질의를_새_명제로_만들지_않습니다() -> None:
    prompt = load_policies().prompt_fallbacks["live/context"]

    assert "새 명제의 kind는 위 다섯 종류뿐" in prompt
    assert "AGENDA와 QUESTION을 만들지 않습니다" in prompt
    assert "그 상태를 ISSUE로 정규화합니다" in prompt
    assert "- QUESTION:" not in prompt
    assert "- AGENDA:" not in prompt


def test_live_prompt의_ISSUE는_지금_다룰_현안입니다() -> None:
    prompt = load_policies().prompt_fallbacks["live/context"]

    assert (
        "- ISSUE: 지금 다뤄야 할 쟁점·현안입니다. 이 회의·이 제품의 지금 상태에 매인 문제·막힘입니다."
        in prompt
    )


def test_live_prompt의_INSIGHT는_회의를_떠나서도_쓸모_있는_지식입니다() -> None:
    prompt = load_policies().prompt_fallbacks["live/context"]

    assert (
        "- INSIGHT: 지식이 될 수 있는 정보입니다. 이 회의를 떠나서도 쓸모가 있는 원인·제약·판단 기준·시사점입니다."
        in prompt
    )


def test_live_prompt는_일반_지식을_INSIGHT에서_빼지_않습니다() -> None:
    prompt = load_policies().prompt_fallbacks["live/context"]

    assert "일반 지식·기능 설명·예시는 INSIGHT가 아닙니다" not in prompt


def test_live_prompt의_ACTION_ITEM은_기한을_요구하지_않습니다() -> None:
    prompt = load_policies().prompt_fallbacks["live/context"]

    assert "- ACTION_ITEM: 누가 무엇을 할지." in prompt


def test_live_prompt는_남은_수치를_ISSUE로_봅니다() -> None:
    prompt = load_policies().prompt_fallbacks["live/context"]

    assert "수치가 남은 것을 가리키면 ISSUE입니다" in prompt


def test_live_prompt는_온_수치를_STATUS_REPORT로_봅니다() -> None:
    prompt = load_policies().prompt_fallbacks["live/context"]

    assert "수치가 온 것을 가리키면 STATUS_REPORT입니다" in prompt


def test_live_prompt는_해결과_완료를_기존_후보의_REPLACE로_냅니다() -> None:
    prompt = load_policies().prompt_fallbacks["live/context"]

    assert "새 STATUS_REPORT가 아니라 그 후보의 REPLACE입니다" in prompt
