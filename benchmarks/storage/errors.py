"""결과 보관의 실패를 우리 말로 적습니다.

메시지에는 프로필·버킷·키·오류 코드만 싣습니다. boto 오류의 본문을 옮겨 적지 않아 자격 증명이
출력에 섞일 자리가 없습니다.
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from benchmarks.storage.s3 import StoredObject

__all__ = [
    "BucketAccessError",
    "InvalidKeyError",
    "NothingStoredError",
    "ProfileMissingError",
    "SessionExpiredError",
    "StorageError",
    "UploadError",
]

_SHOWN_FAILURES = 3


class StorageError(RuntimeError):
    """결과 보관이 실패했습니다. 로컬 결과는 그대로 남습니다."""


class InvalidKeyError(StorageError, ValueError):
    """버킷 키가 될 수 없는 이름입니다. 접두사를 벗어나거나 로컬 폴더 밖을 가리킵니다."""


class NothingStoredError(StorageError):
    """올릴 파일이나 받을 객체가 하나도 없습니다. 빈 결과를 성공으로 세지 않습니다."""


class ProfileMissingError(StorageError):
    def __init__(self, profile: str) -> None:
        super().__init__(
            f"AWS 프로필 `{profile}` 이 설정에 없습니다. `.env` 의 BENCHMARK_AWS_PROFILE 을 확인하세요."
        )


class SessionExpiredError(StorageError):
    """다시 로그인하면 풀립니다."""

    def __init__(self, profile: str) -> None:
        command = f"aws sso login --profile {profile}" if profile else "aws sso login"
        super().__init__(
            f"AWS 로그인 세션이 없거나 만료됐습니다. `{command}` 로 로그인한 뒤 다시 실행하세요."
        )


class BucketAccessError(StorageError):
    def __init__(self, bucket: str, code: str) -> None:
        super().__init__(
            f"버킷 `{bucket}` 에 접근하지 못했습니다(응답 {code}). "
            "BENCHMARK_RESULTS_BUCKET 과 SSO 역할 권한을 확인하세요."
        )


class UploadError(StorageError):
    """일부 파일을 못 올렸습니다. 나머지는 올라가 있고, 올리기만 다시 하면 됩니다.

    올라간 객체도 함께 담습니다. 안 담으면 부르는 쪽이 실제로 올라간 키의 버전을 영수증에 못 적습니다.
    """

    def __init__(self, failed: tuple[str, ...], stored: "tuple[StoredObject, ...]" = ()) -> None:
        self.failed = failed
        self.stored = stored
        shown = ", ".join(failed[:_SHOWN_FAILURES])
        more = f" 외 {len(failed) - _SHOWN_FAILURES}개" if len(failed) > _SHOWN_FAILURES else ""
        super().__init__(f"{len(failed)}개 파일을 올리지 못했습니다: {shown}{more}")
