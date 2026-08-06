"""같은 도구 호출인가를 한 규칙으로 판정합니다.

이 규칙이 갈리면 루프가 막은 것과 로그가 센 것이 달라집니다. provider 중단 판정,
직결 도구 반복 차단, 지표의 `tool_repeats`가 전부 이 함수를 씁니다.
"""

from heymoa.domain.value_objects.tool_call import fingerprint


def test_이름과_인자가_같으면_같은_지문이다() -> None:
    assert fingerprint("search", {"q": "회의"}) == fingerprint("search", {"q": "회의"})


def test_인자_키_순서만_달라도_같은_지문이다() -> None:
    """모델이 같은 조회를 낸 것을 키 순서 때문에 다르게 세면 반복이 안 잡힙니다."""
    assert fingerprint("search", {"a": 1, "b": 2}) == fingerprint("search", {"b": 2, "a": 1})


def test_인자가_다르면_다른_지문이다() -> None:
    assert fingerprint("search", {"q": "회의"}) != fingerprint("search", {"q": "일정"})


def test_이름이_다르면_다른_지문이다() -> None:
    assert fingerprint("search", {"q": "회의"}) != fingerprint("read", {"q": "회의"})


def test_직렬화가_안_되는_인자도_지문이_난다() -> None:
    """계측과 차단이 인자 때문에 터지면 안 됩니다."""
    assert fingerprint("search", {"q": object()})


def test_인자가_없어도_지문이_난다() -> None:
    assert fingerprint("list_repos", None) == fingerprint("list_repos", None)
