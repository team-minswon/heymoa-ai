"""origin 비교. notifier의 토큰 방어와 요청 검증이 같이 쓰는 보안 경계 판단입니다."""

import pytest

from heymoa_ai.infrastructure.heymoa_server.origin import same_origin


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("http://server", "http://server/internal/v1/callbacks/analyses/01J"),  # 경로 무시
        ("https://server", "https://server:443/cb"),  # 기본 포트 명시 vs 생략
        ("https://server:443", "https://server/cb"),
        ("http://server", "http://server:80/cb"),
        ("http://Server", "http://server/cb"),  # 호스트 대소문자
        ("http://server:9000", "http://server:9000/cb"),  # 비기본 포트 일치
    ],
)
def test_같은_origin으로_본다(a: str, b: str) -> None:
    assert same_origin(a, b)


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("http://server", "https://server/cb"),  # scheme 다름
        ("http://server", "http://attacker.example/cb"),  # host 다름
        ("http://server", "http://server:9000/cb"),  # 포트 다름
        ("https://server", "http://server:443/cb"),  # 443이어도 scheme이 다르면 다름
        ("http://server", "http://server:abc/cb"),  # 포트가 숫자가 아님
        ("http://server", "http://server:99999/cb"),  # 포트 범위 밖
        ("http://server", "http://server:0/cb"),  # 명시된 0은 기본포트가 아님
    ],
)
def test_다른_origin으로_본다(a: str, b: str) -> None:
    assert not same_origin(a, b)


def test_잘못된_포트는_예외가_아니라_불일치다() -> None:
    """`urlsplit(...).port`는 숫자 아님·범위 밖에서 ValueError를 던집니다. 그대로 새면
    라우트가 400 대신 500을 냅니다. 파싱 불가 URL은 어떤 origin과도 안 같습니다.
    """
    assert not same_origin("http://server:abc/cb", "http://server")
    # 양쪽 다 파싱 불가여도 True가 되면 안 됩니다 — 신뢰 origin이 될 수 없습니다.
    assert not same_origin("http://a:zzz", "http://b:zzz")
