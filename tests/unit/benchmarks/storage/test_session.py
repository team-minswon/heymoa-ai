"""SSO 세션과 버킷 점검입니다. boto 오류를 우리 말로 옮기고 자격 증명을 싣지 않습니다."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import boto3
import pytest
from botocore.exceptions import SSOTokenLoadError, UnauthorizedSSOTokenError
from botocore.stub import Stubber

from benchmarks.settings import BenchmarkEnv
from benchmarks.storage.errors import BucketAccessError, ProfileMissingError, SessionExpiredError
from benchmarks.storage.session import AccessCheck, AwsClients, check_access, open_clients

PROFILE = "heymoa-sso"
BUCKET = "heymoa-benchmarks-test"
ARN = "arn:aws:sts::123456789012:assumed-role/Benchmark/min"
FAKE_KEY_ID = "AKIAFAKEDONOTLEAK000"
FAKE_SECRET = "fake-secret-do-not-leak"  # noqa: S105 — 결과·오류에 나오면 안 되는 표식입니다
FAKE_TOKEN = "fake-session-token-do-not-leak"  # noqa: S105


@pytest.fixture
def stubbed() -> Iterator[tuple[AwsClients, Stubber, Stubber]]:
    session = boto3.Session(
        aws_access_key_id=FAKE_KEY_ID,
        aws_secret_access_key=FAKE_SECRET,
        aws_session_token=FAKE_TOKEN,
        region_name="ap-northeast-2",
    )
    clients = AwsClients(profile=PROFILE, sts=session.client("sts"), s3=session.client("s3"))
    with Stubber(clients.sts) as sts, Stubber(clients.s3) as s3:
        yield clients, sts, s3


def _caller(sts: Stubber) -> None:
    sts.add_response(
        "get_caller_identity",
        {"UserId": "AROAFAKE:min", "Account": "123456789012", "Arn": ARN},
    )


class _ExpiredSts:
    def __init__(self, error: Exception) -> None:
        self._error = error

    def get_caller_identity(self) -> dict[str, Any]:
        raise self._error


def _expired(error: Exception) -> AwsClients:
    return AwsClients(profile=PROFILE, sts=_ExpiredSts(error), s3=object())


def test_점검은_호출자와_계정과_버킷을_돌려준다(
    stubbed: tuple[AwsClients, Stubber, Stubber],
) -> None:
    clients, sts, s3 = stubbed
    _caller(sts)
    s3.add_response("head_bucket", {}, {"Bucket": BUCKET})

    assert check_access(clients, BUCKET) == AccessCheck(
        caller_arn=ARN, account="123456789012", bucket=BUCKET
    )


def test_점검_결과에_자격_증명이_없다(stubbed: tuple[AwsClients, Stubber, Stubber]) -> None:
    clients, sts, s3 = stubbed
    _caller(sts)
    s3.add_response("head_bucket", {}, {"Bucket": BUCKET})

    shown = repr(check_access(clients, BUCKET))

    assert not [w for w in (FAKE_KEY_ID, FAKE_SECRET, FAKE_TOKEN) if w in shown]


def test_버킷_권한이_없으면_버킷_오류다(stubbed: tuple[AwsClients, Stubber, Stubber]) -> None:
    clients, sts, s3 = stubbed
    _caller(sts)
    s3.add_client_error("head_bucket", service_error_code="403", http_status_code=403)

    with pytest.raises(BucketAccessError):
        check_access(clients, BUCKET)


def test_버킷_오류에_자격_증명이_없다(stubbed: tuple[AwsClients, Stubber, Stubber]) -> None:
    clients, sts, s3 = stubbed
    _caller(sts)
    s3.add_client_error("head_bucket", service_error_code="403", http_status_code=403)

    with pytest.raises(BucketAccessError) as raised:
        check_access(clients, BUCKET)

    assert not [w for w in (FAKE_KEY_ID, FAKE_SECRET, FAKE_TOKEN) if w in str(raised.value)]


def test_STS가_만료_토큰을_거절하면_세션_만료다(
    stubbed: tuple[AwsClients, Stubber, Stubber],
) -> None:
    clients, sts, _ = stubbed
    sts.add_client_error(
        "get_caller_identity", service_error_code="ExpiredToken", http_status_code=403
    )

    with pytest.raises(SessionExpiredError):
        check_access(clients, BUCKET)


@pytest.mark.parametrize(
    "error",
    [UnauthorizedSSOTokenError(), SSOTokenLoadError(error_msg="token file missing")],
)
def test_SSO_토큰이_만료되면_세션_만료다(error: Exception) -> None:
    with pytest.raises(SessionExpiredError):
        check_access(_expired(error), BUCKET)


def test_세션_만료는_그_프로필의_로그인_명령을_안내한다() -> None:
    with pytest.raises(SessionExpiredError) as raised:
        check_access(_expired(UnauthorizedSSOTokenError()), BUCKET)

    assert f"aws sso login --profile {PROFILE}" in str(raised.value)


@pytest.fixture
def empty_aws_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = tmp_path / "config"
    config.write_text("", encoding="utf-8")
    monkeypatch.setenv("AWS_CONFIG_FILE", str(config))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "credentials"))
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    monkeypatch.delenv("AWS_DEFAULT_PROFILE", raising=False)


@pytest.mark.usefixtures("empty_aws_config")
def test_없는_프로필은_프로필_오류다() -> None:
    env = BenchmarkEnv(_env_file=None, aws_profile="missing-profile", results_bucket=BUCKET)

    with pytest.raises(ProfileMissingError):
        open_clients(env)


@pytest.mark.usefixtures("empty_aws_config")
def test_클라이언트는_설정의_리전으로_붙는다() -> None:
    env = BenchmarkEnv(_env_file=None, aws_region="ap-northeast-2", results_bucket=BUCKET)

    assert open_clients(env).s3.meta.region_name == "ap-northeast-2"
