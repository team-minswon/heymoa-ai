"""프롬프트의 슬롯에 근거를 끼우는 자리입니다. 캐시 축(첫 슬롯 앞까지가 Stable)이 여기서 갈립니다."""

from langchain_core.messages import HumanMessage

from heymoa.infrastructure.llm.prompts.template import assemble, insert_before_slots, slot_names


def _texts(messages: tuple[object, ...]) -> list[str]:
    return [str(getattr(message, "content", "")) for message in messages]


def test_슬롯_앞까지가_배포마다_바뀌는_자리다() -> None:
    fixed, shared = assemble("지시\n\n{{notes}}", {"notes": "목록"})

    assert (_texts(fixed), _texts(shared)) == (["지시"], ["목록"])


def test_슬롯이_없으면_섹션이_지시_뒤에_순서대로_붙는다() -> None:
    """슬롯을 모르는 옛 프롬프트 버전도 예전과 같은 모양으로 돌아야 합니다."""
    fixed, shared = assemble("지시", {"scope": "범위", "notes": "목록"})

    assert (_texts(fixed), _texts(shared)) == (["지시"], ["범위", "목록"])


def test_슬롯이_안_부른_섹션은_버리지_않고_뒤에_붙는다() -> None:
    _, shared = assemble("지시\n{{notes}}", {"notes": "목록", "searched": "검색"})

    assert _texts(shared) == ["목록", "검색"]


def test_빈_섹션은_슬롯을_비우고_뒤에도_안_붙는다() -> None:
    _, shared = assemble("지시\n\n{{scope}}\n\n{{notes}}", {"scope": "", "notes": "목록"})

    assert _texts(shared) == ["목록"]


def test_모르는_슬롯은_비운다() -> None:
    """운영 프롬프트의 오타로 턴이 죽지 않습니다. 섹션은 뒤에 붙어 잃지 않습니다."""
    fixed, shared = assemble("지시\n{{typo}}", {"notes": "목록"})

    assert (_texts(fixed), _texts(shared)) == (["지시"], ["목록"])


def test_뒤에_붙는_메시지_종류는_부르는_쪽이_정한다() -> None:
    """분석은 전사를 사람 메시지로 넘겨 왔습니다. 슬롯이 없으면 그 모양 그대로입니다."""
    _, shared = assemble("지시", {"transcript": "전사"}, trailing=HumanMessage)

    assert isinstance(shared[0], HumanMessage)


def test_슬롯_이름을_읽는다() -> None:
    assert slot_names("{{ scope }} {{notes}} {{scope}}") == ("scope", "notes")


def test_슬롯_뒤의_지시는_매_실행_바뀌는_자리로_넘어간다() -> None:
    """캐시는 앞에서부터 일치하는 구간만 먹습니다. 슬롯을 중간에 두면 그 뒤의 지시도
    매 턴 근거와 함께 새로 실려, `Stable` 에 남겨 두면 캐시 접두사가 실제와 어긋납니다."""
    fixed, shared = assemble("앞 지시\n\n{{notes}}\n\n뒤 지시", {"notes": "목록"})

    assert (_texts(fixed), _texts(shared)) == (["앞 지시"], ["목록\n\n뒤 지시"])


def test_안내_절은_첫_슬롯_앞에_끼운다() -> None:
    """첫 슬롯 앞이 캐시가 먹는 자리입니다. 슬롯 뒤에 끼우면 안내 절이 매 턴 캐시를 놓칩니다."""
    fixed, _ = assemble(
        insert_before_slots("지시\n\n# 근거\n{{scope}}", "# 지금 화면\n안내"), {"scope": "자료"}
    )

    assert "# 지금 화면" in str(fixed[0].content)


def test_슬롯이_없는_지시문에도_안내_절이_빠지지_않는다() -> None:
    """근거 자리가 없는 지시문이어도 안내 절은 지시 뒤에 붙어야 합니다."""
    assert insert_before_slots("지시", "# 지금 화면\n안내").endswith("# 지금 화면\n안내\n")


def test_채운_본문의_메시지_종류는_부르는_쪽이_정한다() -> None:
    """입력이 호출마다 바뀌는 자리는 사람 메시지로 보내야 지시문까지 캐시를 다시 씁니다."""
    _, shared = assemble("지시\n{{input}}", {"input": "입력"}, filled_as=HumanMessage)

    assert isinstance(shared[0], HumanMessage)
