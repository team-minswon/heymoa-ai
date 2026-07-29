"""콜백 대상 판정. 주소를 받을지, 내부 토큰을 실을지를 이 한 곳이 정합니다."""

import pytest

from heymoa.application.dto.credentials import ToolCredentials
from heymoa.application.policies.callback import TrustedOrigins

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
    assert repr(ToolCredentials({"linear": "secret-abc"})) == "ToolCredentials(tools=['linear'])"
