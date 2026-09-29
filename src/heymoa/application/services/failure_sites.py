"""실패 로그에 오류가 난 우리 코드 위치를 남깁니다. 메시지 본문은 싣지 않습니다.

우리가 내는 메시지는 규칙 문장이지만 `date.fromisoformat`·`int` 같은 표준 라이브러리의
`ValueError` 와 `ValidationError` 는 거절한 모델 출력이나 회의 본문을 메시지에 그대로 담습니다.
"""

import traceback

from pydantic import ValidationError

__all__ = ["failure_where", "first_stack", "is_ours", "raise_site", "schema_fields"]

_OURS = "heymoa."
_MAX_FIELDS = 5

_stacked: set[tuple[str, str, str]] = set()
"""스택을 이미 남긴 (위치, 가장 안쪽 줄, 예외 종류)입니다. 코드 위치라 개수가 코드 줄 수를 넘지 않습니다."""


def failure_where(error: BaseException) -> str:
    """`where=` 위치에, 스키마 거절이면 `fields=` 를, 예상 못 한 예외면 처음 한 번 스택을 붙입니다."""
    return f"where={raise_site(error)}{schema_fields(error)}{first_stack(error)}"


def first_stack(error: BaseException) -> str:
    """예상 못 한 예외의 스택을 그 위치에서 처음 한 번만 냅니다. 메시지와 소스 줄은 뺍니다.

    우리 패키지가 정의한 예외와 스키마 거절은 분류된 실패라 스택이 필요 없습니다. `exc_info=` 를 쓰지 않는 것은
    그것이 파일과 OTLP 양쪽에 메시지를 싣기 때문입니다.
    """
    if is_ours(error) or isinstance(error, ValidationError):
        return ""
    frames = traceback.extract_tb(error.__traceback__)
    innermost = f"{frames[-1].filename}:{frames[-1].lineno}" if frames else ""
    key = (raise_site(error), innermost, type(error).__qualname__)
    if key in _stacked:
        return ""
    _stacked.add(key)
    lines = [f"  {frame.filename}:{frame.lineno} in {frame.name}" for frame in frames]
    return "\nTraceback (most recent call last):\n" + "\n".join([*lines, type(error).__name__])


def is_ours(error: BaseException) -> bool:
    """우리 패키지가 정의한 예외인지입니다. 이미 우리 말로 분류된 실패라 다시 옮기지 않습니다."""
    return type(error).__module__.startswith(_OURS)


def raise_site(error: BaseException) -> str:
    """예외가 난 우리 코드의 안쪽 두 프레임입니다. 두 프레임이라 공용 검사의 호출자도 보입니다."""
    sites = [
        f"{frame.f_globals['__name__'].rsplit('.', 1)[-1]}.{frame.f_code.co_name}:{line}"
        for frame, line in traceback.walk_tb(error.__traceback__)
        if str(frame.f_globals.get("__name__", "")).startswith(_OURS)
    ]
    return ">".join(sites[-2:]) or "unknown"


def schema_fields(error: BaseException) -> str:
    """스키마 거절이면 걸린 필드와 오류 종류를 ` fields=` 로 냅니다. 입력 값은 뺍니다.

    `extra_forbidden` 의 마지막 위치는 모델이 지어낸 키라 모델 출력 본문일 수 있어 가립니다.
    """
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
