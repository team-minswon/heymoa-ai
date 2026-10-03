"""화면에 나간 줄에 섞인 회의록 번호와 내부 말을 세기만 하나(APP-848)."""

from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.infrastructure.agent.chatbot.stream.wording import (
    count_internal_terms,
    count_reference_numbers,
)


def test_번호표에_있는_근거_번호만_센다() -> None:
    """표에 없는 같은 꼴과 다른 낱말 속 글자는 사용자가 쓴 말일 수 있습니다."""
    references = ChatReferences()
    references.notes.add_item("0NOTE1")
    references.projects.add_item("0PROJ1")

    assert count_reference_numbers("N1·P1 에서 찾고 N2·K1 과 SN1·N12 는 모릅니다", references) == 2


def test_내부_말을_센다() -> None:
    assert count_internal_terms("전사의 후보 구간을 한 걸음씩 읽고 명제도 봅니다") == 4


def test_번호_바로_뒤에_조사가_붙어도_센다() -> None:
    """한글은 정규식의 낱말 글자라, 낱말 경계로 끊으면 「N1의」 같은 화면 말을 놓칩니다."""
    references = ChatReferences()
    references.notes.add_item("0NOTE1")

    assert count_reference_numbers("N1의 결정을 볼게요", references) == 1


def test_영문_낱말_속_번호는_세지_않는다() -> None:
    references = ChatReferences()
    references.projects.add_item("0PROJ1")
    references.projects.add_item("0PROJ2")

    assert count_reference_numbers("P2P 연결과 P2a 는 번호가 아닙니다", references) == 0


def test_다른_낱말_속_내부_말_글자는_세지_않는다() -> None:
    assert count_internal_terms("안전사고와 발걸음, 걸음마·전사자·홉스, 아홉 건을 찾아볼게요") == 0


def test_겹친_조사가_붙은_내부_말도_센다() -> None:
    assert count_internal_terms("전사에서는 찾고 명제로도 볼게요") == 2


def test_조사를_길게_이어_붙여도_바로_끝난다() -> None:
    """정규식이 조사 분해를 되돌아가며 찾으면 반복 25번에 5초, 200번이면 끝나지 않습니다.

    선형이면 마이크로초라 문턱을 2초로 넉넉히 둡니다. 스케줄링 지연으로 흔들리지 않게 하려는 것입니다.
    """
    import time

    started = time.perf_counter()
    count_internal_terms("전사" + "이나" * 200 + "자")

    assert time.perf_counter() - started < 2
