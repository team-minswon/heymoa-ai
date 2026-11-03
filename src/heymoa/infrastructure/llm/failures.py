"""게이트웨이 실패를 값 하나로 번역합니다. 재시도 여부와 기록은 그 값을 읽습니다.

**1차 근거는 예외 본문입니다.** 스트림이 시작된 뒤의 실패는 200 과 헤더가 이미 나가서
상태 코드로 오지 않고 본문에 실립니다. 우리 호출은 전부 스트림이라 상태 코드만 보는
분류는 절반만 동작합니다.

**번역이 유일한 입구입니다.** provider 원문과 걸린 입력은 여기서 전부 버려집니다 —
값에 담기지 않으면 로그에도 예외 문자열에도 trace 에도 안 남습니다.
"""

import asyncio
import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import httpx
import openai
from langchain_core.exceptions import OutputParserException

__all__ = [
    "PROVIDER_FAILURES",
    "BLOCKED_FINISH_REASONS",
    "FailureKind",
    "GatewayFailure",
    "GatewayStreamStoppedError",
    "translate",
    "check_blocked_output",
]

TIMEOUTS = (
    TimeoutError,
    asyncio.TimeoutError,
    openai.APITimeoutError,
    httpx.TimeoutException,
)

CONNECTIONS = (openai.APIConnectionError, httpx.TransportError)

PROVIDER_FAILURES = (openai.APIError, *TIMEOUTS, *CONNECTIONS)
"""게이트웨이(채팅 · 임베딩)가 답하지 못한 실패입니다. 응답 상태 · 시간 초과 · 연결을 다 덮습니다."""


class FailureKind(StrEnum):
    """게이트웨이가 실제로 쓰는 구분입니다. 무거운 것부터 적습니다 — 이 순서가 이력을 접는 순서입니다."""

    CREDIT_EXHAUSTED = "credit_exhausted"
    PROVIDER_NOT_ALLOWED = "provider_not_allowed"
    PERMISSION_DENIED = "permission_denied"
    MODERATION_BLOCKED = "moderation_blocked"
    MODEL_UNAVAILABLE = "model_unavailable"
    PROVIDER_BUSY = "provider_busy"
    TIMEOUT = "timeout"
    CONNECTION = "connection"
    INVALID_PROMPT = "invalid_prompt"
    OUTPUT_INVALID = "output_invalid"
    UNKNOWN = "unknown"


_RETRYABLE = frozenset(
    {
        FailureKind.MODEL_UNAVAILABLE,
        FailureKind.PROVIDER_BUSY,
        FailureKind.TIMEOUT,
        FailureKind.CONNECTION,
        FailureKind.OUTPUT_INVALID,
    }
)
"""**잔액 소진과 허용 목록 불일치는 여기 없습니다.** 다시 불러도 같은 답입니다.

여기서 재시도는 그 호출 안에서 곧바로 다시 부르는 것입니다. 다음 주기에 그 자리가
자연히 다시 오는 것은 재시도가 아니라 다음 시도입니다.
"""

_ORDER = tuple(FailureKind)


@dataclass(frozen=True, slots=True)
class GatewayFailure:
    """실패 하나를 우리 말로 옮긴 것입니다. provider 원문은 담기지 않습니다."""

    kind: FailureKind
    status: int | None = None
    provider: str | None = None
    finish_reason: str | None = None

    @property
    def retryable(self) -> bool:
        return self.kind in _RETRYABLE


BLOCKED_FINISH_REASONS = frozenset({"content_filter", "refusal"})
"""provider 가 답을 막고 끝낸 이유입니다. 같은 입력을 다시 보내도 같은 답이라 재시도하지 않습니다."""


class GatewayStreamStoppedError(Exception):
    """게이트웨이 스트림이 답 없이 끝났습니다(`response.failed`·막힌 `response.incomplete`).

    **원문은 담지 않습니다.** 끝난 이유·오류 갈래·provider 이름처럼 어휘로 된 값만 듭니다.
    """

    def __init__(
        self, *, finish_reason: str | None, error_type: str | None, provider: str | None
    ) -> None:
        super().__init__("게이트웨이 스트림이 답 없이 끝났습니다")
        self.finish_reason = finish_reason
        self.error_type = error_type
        self.provider = provider

    def to_failure(self) -> GatewayFailure:
        """막힌 끝은 차단이고, 나머지는 오류 갈래를 따릅니다. 갈래가 없으면 빈 스트림과 같게 재시도합니다."""
        if self.finish_reason in BLOCKED_FINISH_REASONS:
            kind = FailureKind.MODERATION_BLOCKED
        else:
            kind = _TYPED_FAILURES.get(self.error_type or "", FailureKind.OUTPUT_INVALID)
        return GatewayFailure(kind, provider=self.provider, finish_reason=self.finish_reason)


def check_blocked_output(message: Any) -> None:
    """정상 종료된 refusal도 파싱 실패로 재시도하지 않습니다. 거절 본문은 보관하지 않습니다."""
    metadata = getattr(message, "response_metadata", {})
    reasons = (metadata.get("finish_reason"), metadata.get("native_finish_reason"))
    blocked = next((r for r in reasons if isinstance(r, str) and r in BLOCKED_FINISH_REASONS), None)
    content = getattr(message, "content", ())
    refused = getattr(message, "additional_kwargs", {}).get("refusal") or (
        isinstance(content, list)
        and any(
            isinstance(block, dict)
            and (
                block.get("type") == "refusal"
                or (
                    block.get("type") == "non_standard"
                    and isinstance(block.get("value"), dict)
                    and "refusal" in block["value"]
                )
            )
            for block in content
        )
    )
    if blocked or refused:
        raise GatewayStreamStoppedError(
            finish_reason=blocked or "refusal", error_type=None, provider=None
        )


def translate(exc: BaseException) -> GatewayFailure:
    """예외 사슬 전체에서 가장 무거운 갈래를 냅니다.

    게이트웨이는 provider 를 차례로 시도하고 **전부 실패한 이력을 배열로 함께 줍니다.**
    마지막 것만 보면 갈래를 잘못 잡습니다.
    """
    return _heaviest(found for each in _chain(exc) for found in _of(each))


def _of(exc: BaseException) -> Iterator[GatewayFailure]:
    if isinstance(exc, TIMEOUTS):
        yield GatewayFailure(FailureKind.TIMEOUT)
    elif isinstance(exc, CONNECTIONS):
        yield GatewayFailure(FailureKind.CONNECTION)
    elif isinstance(exc, GatewayStreamStoppedError):
        yield exc.to_failure()
    elif isinstance(exc, OutputParserException):
        yield GatewayFailure(FailureKind.OUTPUT_INVALID)
    elif isinstance(exc, ValueError) and exc.args == ("No generations found in stream.",):
        yield GatewayFailure(FailureKind.OUTPUT_INVALID)
    if isinstance(exc, openai.APIError):
        status = exc.response.status_code if isinstance(exc, openai.APIStatusError) else None
        yield from _from_body(exc.body, status)


def _from_body(body: Any, status: int | None) -> Iterator[GatewayFailure]:
    """본문 하나와 그 안의 이전 시도 이력 전부를 냅니다."""
    if not isinstance(body, Mapping):
        if status is not None:
            yield GatewayFailure(_by_status(status, {}), status)
        return
    code = _int(body.get("code")) or status
    metadata = _metadata(body)
    yield GatewayFailure(_by_code(body, metadata, code), code, _provider(metadata))
    for previous in metadata.get("previous_errors", []):
        yield from _from_body(previous, None)


def _metadata(body: Mapping[str, Any]) -> Mapping[str, Any]:
    found = body.get("metadata")
    return found if isinstance(found, Mapping) else {}


def _by_code(
    body: Mapping[str, Any], metadata: Mapping[str, Any], status: int | None
) -> FailureKind:
    if _blocked_code(body) or _blocked_raw(metadata.get("raw")):
        return FailureKind.MODERATION_BLOCKED
    typed = body.get("error_type") or metadata.get("error_type")
    if isinstance(typed, str):
        return _TYPED_FAILURES.get(typed, FailureKind.UNKNOWN)
    if body.get("code") == "invalid_prompt":
        return FailureKind.INVALID_PROMPT
    return _by_status(status, metadata)


_TYPED_FAILURES = {
    "invalid_prompt": FailureKind.INVALID_PROMPT,
    "authentication": FailureKind.PERMISSION_DENIED,
    "permission_denied": FailureKind.PERMISSION_DENIED,
    "payment_required": FailureKind.CREDIT_EXHAUSTED,
    "content_policy_violation": FailureKind.MODERATION_BLOCKED,
    "content_filter": FailureKind.MODERATION_BLOCKED,
    "refusal": FailureKind.MODERATION_BLOCKED,
    "rate_limit_exceeded": FailureKind.PROVIDER_BUSY,
    "provider_overloaded": FailureKind.PROVIDER_BUSY,
    "provider_unavailable": FailureKind.MODEL_UNAVAILABLE,
    "server": FailureKind.MODEL_UNAVAILABLE,
    "timeout": FailureKind.TIMEOUT,
}


def _blocked_code(body: Mapping[str, Any]) -> bool:
    return any(
        body.get(key) in ("content_filter", "content_policy_violation", "refusal")
        for key in ("code", "type", "error_type")
    )


def _blocked_raw(raw: Any) -> bool:
    """되비친 본문은 버리고 제공사가 명시한 오류 코드만 읽습니다."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (ValueError, RecursionError):
            return False
    if not isinstance(raw, Mapping):
        return False
    error = raw.get("error", raw)
    return isinstance(error, Mapping) and _blocked_code(error)


def _by_status(status: int | None, metadata: Mapping[str, Any]) -> FailureKind:
    """**못 알아본 실패는 `UNKNOWN` 입니다.** 기본값이 재시도 안 하는 쪽이라, 모르는
    실패가 지금보다 나빠지지 않습니다."""
    if status == 402:
        return FailureKind.CREDIT_EXHAUSTED
    if status == 404:
        return FailureKind.PROVIDER_NOT_ALLOWED
    if status == 403:
        return _forbidden(metadata)
    if status == 401:
        return FailureKind.PERMISSION_DENIED
    if status == 502:
        return FailureKind.MODEL_UNAVAILABLE
    if status in {408, 409, 429} or (status is not None and status >= 500):
        return FailureKind.PROVIDER_BUSY
    return FailureKind.UNKNOWN


def _forbidden(metadata: Mapping[str, Any]) -> FailureKind:
    """차단은 걸린 입력을 되비춰 줍니다. 그 자리가 있으면 moderation 입니다."""
    blocked = "reasons" in metadata or "flagged_input" in metadata
    return FailureKind.MODERATION_BLOCKED if blocked else FailureKind.PERMISSION_DENIED


def _provider(metadata: Mapping[str, Any]) -> str | None:
    name = metadata.get("provider_name")
    return name if isinstance(name, str) else None


def _heaviest(found: Iterator[GatewayFailure]) -> GatewayFailure:
    return min(
        found, key=lambda each: _ORDER.index(each.kind), default=GatewayFailure(FailureKind.UNKNOWN)
    )


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) else None


def _chain(exc: BaseException) -> Iterator[BaseException]:
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        if current.__cause__ is not None:
            current = current.__cause__
        elif current.__suppress_context__:
            current = None
        else:
            current = current.__context__
