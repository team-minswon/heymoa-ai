"""콜백 대상 판정. 주소를 받을지, 내부 토큰을 실을지를 이 한 곳이 정합니다."""

import pytest

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.application.policies.callback import TrustedOrigins, parse_origin

TOKEN = "internal-token"  # noqa: S105


@pytest.fixture
def trusted() -> TrustedOrigins:
    return TrustedOrigins.of(["https://server", "http://localhost:8080"], TOKEN)


@pytest.mark.parametrize(
    "url",
    [
        "https://server/internal/v1/callbacks/analyses/01J",  # 경로 무시
        "https://server:443/cb",  # 기본 포트 명시 vs 생략
        "https://Server/cb",  # 호스트 대소문자
        "http://localhost:8080/cb",  # 비기본 포트 일치
    ],
)
def test_신뢰하는_출처면_토큰을_싣는다(trusted: TrustedOrigins, url: str) -> None:
    target = trusted.target_for(url)
    assert target is not None and target.token == TOKEN


@pytest.mark.parametrize(
    "url",
    [
        "https://elsewhere/cb",  # 다른 호스트
        "http://server/cb",  # scheme가 다름
        "https://server:9000/cb",  # 포트가 다름
    ],
)
def test_신뢰하지_않는_출처면_토큰_없이_보낸다(trusted: TrustedOrigins, url: str) -> None:
    target = trusted.target_for(url)
    assert target is not None and target.token is None


@pytest.mark.parametrize("url", ["ftp://server/cb", "https://server:port/cb", "그냥문자열"])
def test_출처로_읽을_수_없으면_거절한다(trusted: TrustedOrigins, url: str) -> None:
    assert trusted.target_for(url) is None


def test_신뢰_목록에_읽을_수_없는_주소가_있으면_기동에서_막는다() -> None:
    with pytest.raises(ValueError, match="출처로 읽을 수 없는 주소"):
        TrustedOrigins.of(["https://server", "ftp://server"], TOKEN)


def test_크리덴셜은_값이_아니라_도구_이름만_드러낸다() -> None:
    assert repr(ToolCredentialsDto({"linear": "secret-abc"})) == "ToolCredentials(tools=['linear'])"


@pytest.mark.parametrize(
    ("listed", "url"),
    [
        ("http://server", "http://server/internal/v1/callbacks/analyses/01J"),  # 경로 무시
        ("https://server", "https://server:443/cb"),  # 기본 포트 명시 vs 생략
        ("https://server:443", "https://server/cb"),
        ("http://server", "http://server:80/cb"),
        ("http://Server", "http://server/cb"),  # 호스트 대소문자
        ("http://server:9000", "http://server:9000/cb"),  # 비기본 포트 일치
    ],
)
def test_같은_출처로_본다(listed: str, url: str) -> None:
    assert TrustedOrigins.of([listed], TOKEN).trusts(url)


@pytest.mark.parametrize(
    ("listed", "url"),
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
def test_다른_출처로_본다(listed: str, url: str) -> None:
    assert not TrustedOrigins.of([listed], TOKEN).trusts(url)


def test_잘못된_포트는_예외가_아니라_불일치다() -> None:
    """`urlsplit(...).port`는 숫자 아님·범위 밖에서 `ValueError`를 던집니다.

    그대로 새면 라우트가 400 대신 500을 냅니다. 파싱 불가 URL은 어떤 출처와도 안 같습니다.
    """
    assert parse_origin("http://server:abc/cb") is None
