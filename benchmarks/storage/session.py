"""SSO 프로필로 boto3 클라이언트를 열고, 호출자 역할과 버킷 접근을 확인합니다. 버킷에 쓰지 않습니다.

`AwsClients`·`AccessCheck` 는 두 함수의 반환값이라 같은 파일에 둡니다.
"""

from dataclasses import dataclass
from typing import Any

import boto3
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    NoCredentialsError,
    ProfileNotFound,
    SSOError,
    TokenRetrievalError,
)

from benchmarks.settings import BenchmarkEnv
from benchmarks.storage.errors import (
    BucketAccessError,
    ProfileMissingError,
    SessionExpiredError,
    StorageError,
)

__all__ = [
    "SESSION_ERRORS",
    "AccessCheck",
    "AwsClients",
    "check_access",
    "error_code",
    "open_clients",
]

SESSION_ERRORS = (SSOError, TokenRetrievalError, NoCredentialsError)
"""로그인을 다시 하면 풀리는 boto 오류입니다. SSO 토큰 만료·토큰 파일 없음·자격 증명 없음."""

_EXPIRED_CODES = frozenset({"ExpiredToken", "ExpiredTokenException", "InvalidClientTokenId"})
"""STS 가 낡은 임시 자격 증명을 거절할 때의 응답 코드입니다(AWS 가 정한 이름)."""


@dataclass(frozen=True, slots=True)
class AwsClients:
    """결과 보관이 쓰는 클라이언트 둘과 그것을 연 프로필입니다. 프로필은 로그인 안내에 씁니다."""

    profile: str
    sts: Any
    s3: Any


@dataclass(frozen=True, slots=True)
class AccessCheck:
    """보관 점검 결과입니다. 자격 증명은 담지 않습니다."""

    caller_arn: str
    account: str
    bucket: str


def open_clients(env: BenchmarkEnv) -> AwsClients:
    """`.env` 의 프로필·리전으로 클라이언트를 엽니다. 결과 보관의 boto3 클라이언트는 여기서만 만듭니다.

    Raises:
        ProfileMissingError: 프로필이 AWS 설정에 없습니다.
    """
    try:
        session = boto3.Session(
            profile_name=env.aws_profile or None, region_name=env.aws_region or None
        )
    except ProfileNotFound as exc:
        # 프로필을 비우면 boto3 가 AWS_PROFILE 을 씁니다. 안내는 실제로 찾은 이름으로 합니다.
        raise ProfileMissingError(str(exc.kwargs.get("profile", env.aws_profile))) from exc
    return AwsClients(profile=env.aws_profile, sts=session.client("sts"), s3=session.client("s3"))


def check_access(clients: AwsClients, bucket: str) -> AccessCheck:
    """`sts get-caller-identity` 와 `s3 head-bucket` 을 차례로 부릅니다.

    Raises:
        SessionExpiredError: 로그인 세션이 없거나 만료됐습니다.
        BucketAccessError: 버킷이 없거나 역할에 권한이 없습니다.
        StorageError: 그 밖에 AWS 에 닿지 못했습니다.
    """
    try:
        caller = clients.sts.get_caller_identity()
    except ClientError as exc:
        if error_code(exc) in _EXPIRED_CODES:
            raise SessionExpiredError(clients.profile) from exc
        raise StorageError(f"호출자 확인이 실패했습니다(응답 {error_code(exc)}).") from exc
    except BotoCoreError as exc:
        raise _session_or_storage_error(exc, clients.profile) from exc
    try:
        clients.s3.head_bucket(Bucket=bucket)
    except ClientError as exc:
        raise BucketAccessError(bucket, error_code(exc)) from exc
    except BotoCoreError as exc:
        raise _session_or_storage_error(exc, clients.profile) from exc
    return AccessCheck(caller_arn=str(caller["Arn"]), account=str(caller["Account"]), bucket=bucket)


def error_code(exc: ClientError | BotoCoreError) -> str:
    """오류를 가리키는 코드 한 마디입니다. 본문 메시지는 싣지 않습니다."""
    if isinstance(exc, ClientError):
        return str(exc.response.get("Error", {}).get("Code", "unknown"))
    return type(exc).__name__


def _session_or_storage_error(exc: BotoCoreError, profile: str) -> StorageError:
    if isinstance(exc, SESSION_ERRORS):
        return SessionExpiredError(profile)
    return StorageError(f"AWS 에 닿지 못했습니다({error_code(exc)}).")
