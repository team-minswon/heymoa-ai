"""실패 로그에 오류가 난 우리 코드 위치를 남깁니다. 메시지 본문은 싣지 않습니다."""

import traceback

from pydantic import ValidationError

__all__ = ["failure_where", "first_stack", "raise_site", "schema_fields"]

_OURS = "heymoa."
_MAX_FIELDS = 5

_stacked: set[tuple[str, str, str]] = set()
"""스택을 이미 남긴 (위치, 가장 안쪽 줄, 예외 종류)입니다. 코드 위치라 개수가 코드 줄 수를 넘지 않습니다."""


def failure_where(error: BaseException) -> str:
    """`where=` 위치에, 스키마 거절이면 `fields=` 를, 예상 못 한 예외면 처음 한 번 스택을 붙입니다."""
    return f"where={raise_site(error)}{schema_fields(error)}{first_stack(error)}"


def first_stack(error: BaseException) -> str:
    """예상 못 한 예외의 스택을 그 위치에서 처음 한 번만 냅니다. 메시지와 소스 줄은 뺍니다."""
    if type(error).__module__.startswith(_OURS) or isinstance(error, ValidationError):
        return ""
    frames = traceback.extract_tb(error.__traceback__)
    innermost = f"{frames[-1].filename}:{frames[-1].lineno}" if frames else ""
    key = (raise_site(error), innermost, type(error).__qualname__)
    if key in _stacked:
        return ""
    _stacked.add(key)
    lines = [f"  {frame.filename}:{frame.lineno} in {frame.name}" for frame in frames]
    return "\nTraceback (most recent call last):\n" + "\n".join([*lines, type(error).__name__])


def raise_site(error: BaseException) -> str:
    """예외가 난 우리 코드의 안쪽 두 프레임을 찾습니다."""
    sites = [
        f"{frame.f_globals['__name__'].rsplit('.', 1)[-1]}.{frame.f_code.co_name}:{line}"
        for frame, line in traceback.walk_tb(error.__traceback__)
        if str(frame.f_globals.get("__name__", "")).startswith(_OURS)
    ]
    return ">".join(sites[-2:]) or "unknown"


def schema_fields(error: BaseException) -> str:
    """스키마 거절이면 걸린 필드와 오류 종류를 ` fields=` 로 냅니다. 입력 값과 지어낸 키는 가립니다."""
    if not isinstance(error, ValidationError):
        return ""
    failures = error.errors(include_url=False, include_context=False, include_input=False)
    return " fields=" + ",".join(
        _field(item["loc"], item["type"]) for item in failures[:_MAX_FIELDS]
    )


def _field(loc: tuple[int | str, ...], kind: str) -> str:
    if kind == "extra_forbidden":
        loc = (*loc[:-1], "?")
    return f"{'.'.join(map(str, loc))}:{kind}"
