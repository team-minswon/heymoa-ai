"""결과 보관 테스트가 붙이는 메모리 AWS 대역입니다. 실제 버킷은 지울 수 없어 쓰지 않습니다."""

import io
from typing import Any, BinaryIO

from botocore.exceptions import ClientError, UnauthorizedSSOTokenError

__all__ = ["ACCOUNT", "ARN", "BUCKET", "PROFILE", "MemoryS3", "MemorySts"]

PROFILE = "heymoa-sso"
BUCKET = "heymoa-benchmarks-test"
ACCOUNT = "123456789012"
ARN = f"arn:aws:sts::{ACCOUNT}:assumed-role/Benchmark/min"


class MemorySts:
    def __init__(self) -> None:
        self.expired = False

    def get_caller_identity(self) -> dict[str, Any]:
        if self.expired:
            raise UnauthorizedSSOTokenError()
        return {"UserId": "AROAFAKE:min", "Account": ACCOUNT, "Arn": ARN}


class MemoryS3:
    """저장소가 부르는 메서드만 흉내 냅니다. 목록은 두 개씩 끊어 이어받기를 태웁니다."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.puts = 0
        self.failing: set[str] = set()
        self.failing_gets: set[str] = set()
        self.expired = False

    def head_bucket(self, *, Bucket: str) -> dict[str, Any]:  # noqa: N803
        return {}

    def put_object(self, *, Bucket: str, Key: str, Body: bytes | BinaryIO) -> dict[str, Any]:  # noqa: N803
        if self.expired:
            raise UnauthorizedSSOTokenError()
        if Key in self.failing:
            raise ClientError({"Error": {"Code": "AccessDenied", "Message": ""}}, "PutObject")
        self.puts += 1
        self.objects[Key] = Body if isinstance(Body, bytes) else Body.read()
        return {"VersionId": f"v{self.puts}"}

    def list_objects_v2(self, **params: Any) -> dict[str, Any]:
        keys = sorted(k for k in self.objects if k.startswith(params["Prefix"]))
        start = int(params.get("ContinuationToken", "0"))
        page = keys[start : start + 2]
        more = start + 2 < len(keys)
        response: dict[str, Any] = {
            "KeyCount": len(page),
            "Contents": [{"Key": k} for k in page],
            "IsTruncated": more,
        }
        if more:
            response["NextContinuationToken"] = str(start + 2)
        return response

    def get_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:  # noqa: N803
        if Key in self.failing_gets:
            raise ClientError({"Error": {"Code": "InternalError", "Message": ""}}, "GetObject")
        return {"Body": io.BytesIO(self.objects[Key])}
