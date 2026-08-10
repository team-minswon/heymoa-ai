"""도구를 여러 번 돈 채팅 턴이 무엇 때문에 느렸나 (APP-365).

Langfuse를 **읽기만** 합니다. 모델을 안 부르므로 과금되지 않고, 운영 서버가 안 떠 있어도
돕니다. `measure_chat_latency.py`가 턴을 새로 돌려 재는 것과 반대로, 이미 쌓인 trace를
사후에 갈라 봅니다.

trace 하나를 모델 호출 시간·도구 실행 시간·관측 사이 공백·반복 호출로 나누고, 그중
무엇이 총 소요를 먹었는지로 분류합니다. 분류 규칙은 `classify`에 있습니다.

실행:
  uv run python -m scripts.analyze_tool_loops --min-tools 2 --since 2026-07-01
"""

import argparse
import functools
import os
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from heymoa.domain.value_objects.tool_call import fingerprint

APPROVAL_WAIT = "승인 대기"
REPEATED_CALLS = "반복 호출"
SLOW_TOOLS = "도구 실행 느림"
SLOW_MODEL = "모델 호출 느림"
UNCLASSIFIED = "미분류"
FETCH_FAILED = "조회 실패"

APPROVAL_GAP_SECONDS = 30.0
"""이만큼 아무 관측도 없었으면 사람을 기다린 것으로 봅니다. 도구 루프가 아닙니다."""

SLOW_TOOL_SHARE = 0.3
SLOW_MODEL_SHARE = 0.5

FAILURE_CEILING = 0.2
"""조회 실패가 이 비율을 넘으면 표를 믿을 수 없습니다. 종료 코드로 알립니다."""

PAUSE_SECONDS = 4.0
"""요청 사이에 쉬는 시간입니다.

Langfuse가 `x-ratelimit-limit: 15`를 냅니다. 분당 15회라 4초입니다. 이보다 촘촘하게
돌리면 중간부터 전부 429가 나고, 그 trace들이 표에서 `조회 실패`로 남습니다.
"""

PAGE = 100
ANALYSIS_TAG = "analysis"
ROUNDTRIPS = "tool_roundtrips"
TOTAL_SECONDS = "total_seconds"


@dataclass(slots=True)
class Loop:
    """trace 하나를 층으로 가른 것입니다."""

    trace_id: str
    total_s: float
    tools: int
    gen_s: float = 0.0
    gen_n: int = 0
    tool_s: float = 0.0
    tool_n: int = 0
    gap_s: float = 0.0
    repeats: int = 0
    model: str = ""
    category: str = ""

    @property
    def calls_per_tool(self) -> float:
        """도구 하나에 모델 호출이 몇 개 붙었나. 줄일 여지가 여기 있습니다."""
        return self.gen_n / max(self.tool_n, 1)


def classify(loop: Loop) -> str:
    """무엇이 이 턴을 먹었나. 겹치면 위가 이깁니다.

    승인 대기가 가장 위인 것은 그것이 도구 루프가 아니기 때문입니다. 떼어 놓지 않으면
    나머지 비율이 전부 그만큼 작아집니다.
    """
    if loop.gap_s >= APPROVAL_GAP_SECONDS:
        return APPROVAL_WAIT
    if loop.repeats > 0:
        return REPEATED_CALLS
    if loop.total_s <= 0:
        return UNCLASSIFIED
    if loop.tool_s / loop.total_s >= SLOW_TOOL_SHARE:
        return SLOW_TOOLS
    if loop.gen_s / loop.total_s >= SLOW_MODEL_SHARE:
        return SLOW_MODEL
    return UNCLASSIFIED


def measure(
    trace_id: str, total_s: float, tools: int, observations: Sequence[Mapping[str, Any]]
) -> Loop:
    generations = [each for each in observations if each.get("type") == "GENERATION"]
    calls = [each for each in observations if each.get("type") == "TOOL"]
    loop = Loop(
        trace_id=trace_id,
        total_s=total_s,
        tools=tools,
        gen_s=sum(_span(each) for each in generations),
        gen_n=len(generations),
        tool_s=sum(_span(each) for each in calls),
        tool_n=len(calls),
        gap_s=_gap(observations),
        repeats=_repeats(calls),
        model=_model(generations),
    )
    loop.category = classify(loop)
    return loop


def collect(
    client: Any,
    entries: Iterable[tuple[str, float, int]],
    sleep: Callable[[float], None] = time.sleep,
) -> list[Loop]:
    """trace마다 관측을 받아 층으로 가릅니다.

    **한 건의 실패가 나머지를 끊지 않습니다.** 실패한 것은 빼지 않고 `조회 실패` 행으로
    남깁니다. 조용히 빼면 분모가 줄어 분류 비율이 거짓말을 합니다.
    """
    rows = []
    for trace_id, total_s, tools in entries:
        try:
            observations = read_observations(client, trace_id, sleep)
        except Exception as exc:  # noqa: BLE001 — 한 건이 터져도 전수 조회는 계속 갑니다.
            print(f"  {trace_id} 조회 실패: {exc}", file=sys.stderr)
            rows.append(
                Loop(trace_id=trace_id, total_s=total_s, tools=tools, category=FETCH_FAILED)
            )
            continue
        rows.append(measure(trace_id, total_s, tools, observations))
        sleep(PAUSE_SECONDS)
    return rows


class UnavailableError(Exception):
    """그 trace의 관측을 못 받았습니다."""


def read_observations(
    client: Any, trace_id: str, sleep: Callable[[float], None]
) -> list[dict[str, Any]]:
    """그 trace의 관측을 페이지 끝까지 받습니다. 빈 결과는 성공이 아닙니다.

    **한 쪽이라도 못 받으면 올립니다.** 도구를 여러 번 돈 턴은 관측이 쉽게 100을 넘고,
    받은 데까지로 층을 가르면 뒤쪽 모델 호출이 빠져서 그 trace가 「빠른 턴」으로 남습니다.
    """
    collected: list[dict[str, Any]] = []
    page = 1
    while True:
        payload = _observation_page(client, trace_id, page, sleep)
        collected += payload.get("data") or []
        if page >= int(payload.get("meta", {}).get("totalPages") or 1):
            break
        page += 1
        sleep(PAUSE_SECONDS)
    if not collected:
        raise UnavailableError("관측이 없습니다")
    return collected


def _page(get: Callable[[], Any], sleep: Callable[[float], None], what: str) -> Mapping[str, Any]:
    """한 쪽을 받습니다. 한 번 재시도하고 그래도 안 되면 올립니다.

    관측이든 점수든 같은 API의 같은 속도 제한을 맞습니다. 한쪽만 재시도하면 조사가
    거기서 통째로 죽고, 그때 표는 "그런 턴이 적었다"로 읽힙니다.
    """
    for attempt in range(2):
        response = get()
        if response.status_code == 200:
            body = response.json()
            return body if isinstance(body, Mapping) else {}
        if attempt == 0:
            sleep(_retry_after(response))
    raise UnavailableError(f"{what}이 HTTP {response.status_code}입니다")


def _observation_page(
    client: Any, trace_id: str, page: int, sleep: Callable[[float], None]
) -> Mapping[str, Any]:
    return _page(
        lambda: client.get(
            "/api/public/observations",
            params={"traceId": trace_id, "limit": PAGE, "page": page},
        ),
        sleep,
        f"관측 {page}쪽",
    )


def _retry_after(response: Any) -> float:
    """서버가 얼마나 쉬라고 했나. 안 알려주면 기본 간격만큼 쉽니다."""
    headers: Mapping[str, Any] = getattr(response, "headers", None) or {}
    try:
        return float(headers.get("retry-after", ""))
    except (TypeError, ValueError):
        return PAUSE_SECONDS


def chat_candidates(scores: Iterable[Mapping[str, Any]], min_tools: int) -> dict[str, int]:
    """도구를 충분히 돈 채팅 trace만 남깁니다.

    분석 배치는 전사를 섹션별로 도는 것이라 원래 깁니다. 태그로 가릅니다.
    """
    picked = {}
    for score in scores:
        tags = (score.get("trace") or {}).get("tags") or []
        if ANALYSIS_TAG in tags:
            continue
        tools = int(score.get("value") or 0)
        if tools >= min_tools:
            picked[str(score.get("traceId"))] = tools
    return picked


def too_many_failures(rows: Sequence[Loop]) -> bool:
    """실패한 조사를 성공으로 내지 않습니다."""
    if not rows:
        return True
    failed = sum(1 for row in rows if row.category == FETCH_FAILED)
    return failed / len(rows) > FAILURE_CEILING


def table(rows: Sequence[Loop]) -> str:
    header = (
        "| trace | total_s | tools | gen_s (n) | tool_s (n) | gap_s | repeats | gen/tool "
        "| model | 분류 |"
    )
    lines = [header, "|" + "---|" * 10]
    for row in sorted(rows, key=lambda each: -each.total_s):
        lines.append(
            f"| {row.trace_id[:8]} | {row.total_s:.1f} | {row.tools} "
            f"| {row.gen_s:.1f} ({row.gen_n}) | {row.tool_s:.1f} ({row.tool_n}) "
            f"| {row.gap_s:.1f} | {row.repeats} | {row.calls_per_tool:.2f} "
            f"| {row.model or '—'} | {row.category} |"
        )
    return "\n".join(lines)


def summary(rows: Sequence[Loop]) -> str:
    counts: dict[str, int] = {}
    for row in rows:
        counts[row.category] = counts.get(row.category, 0) + 1
    ordered = sorted(counts.items(), key=lambda item: -item[1])
    return " · ".join(f"{name} {count}건" for name, count in ordered)


@dataclass(slots=True)
class _Reader:
    """Langfuse 공개 API를 basic auth로 읽습니다."""

    base_url: str
    auth: tuple[str, str]
    client: Any = field(default=None)

    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        return self.client.get(self.base_url + path, params=params, auth=self.auth, timeout=30)


def _scores(
    reader: _Reader,
    name: str,
    since: str | None,
    sleep: Callable[[float], None] = time.sleep,
) -> list[dict[str, Any]]:
    """점수를 페이지 끝까지 받습니다.

    **한 쪽이라도 못 받으면 올립니다.** 받은 데까지로 표를 내면 분모가 조용히 줄어서,
    "이 기간에 그런 턴이 적었다"로 읽힙니다.
    """
    collected: list[dict[str, Any]] = []
    page = 1
    while True:
        params: dict[str, Any] = {"name": name, "limit": PAGE, "page": page}
        if since:
            params["fromTimestamp"] = _timestamp(since)
        payload = _page(
            functools.partial(reader.get, "/api/public/v2/scores", params=params),
            sleep,
            f"점수 {name} {page}쪽",
        )
        collected += payload.get("data") or []
        if page >= int(payload.get("meta", {}).get("totalPages") or 1):
            break
        page += 1
        sleep(PAUSE_SECONDS)
    return collected


def _entries(reader: _Reader, min_tools: int, since: str | None) -> list[tuple[str, float, int]]:
    candidates = chat_candidates(_scores(reader, ROUNDTRIPS, since), min_tools)
    totals = {
        str(score.get("traceId")): float(score.get("value") or 0)
        for score in _scores(reader, TOTAL_SECONDS, since)
    }
    return [(trace_id, totals.get(trace_id, 0.0), tools) for trace_id, tools in candidates.items()]


def _timestamp(since: str) -> str:
    """`2026-07-01`을 API가 받는 형태로 늘립니다. 날짜만 주면 400이 납니다."""
    return since if "T" in since else f"{since}T00:00:00Z"


def _span(observation: Mapping[str, Any]) -> float:
    latency = observation.get("latency")
    if isinstance(latency, int | float):
        return float(latency)
    start, end = _at(observation, "startTime"), _at(observation, "endTime")
    return 0.0 if start is None or end is None else max((end - start).total_seconds(), 0.0)


def _gap(observations: Sequence[Mapping[str, Any]]) -> float:
    """관측이 하나도 없던 가장 긴 구간입니다. 겹친 구간은 공백이 아닙니다."""
    spans = sorted(
        (start, end)
        for start, end in ((_at(each, "startTime"), _at(each, "endTime")) for each in observations)
        if start is not None and end is not None
    )
    longest = 0.0
    reached: datetime | None = None
    for start, end in spans:
        if reached is not None:
            longest = max(longest, (start - reached).total_seconds())
        reached = max(reached, end) if reached is not None else end
    return longest


def _repeats(calls: Sequence[Mapping[str, Any]]) -> int:
    """같은 도구를 같은 인자로 다시 부른 횟수입니다. 첫 호출은 안 셉니다."""
    seen: set[str] = set()
    count = 0
    for call in calls:
        mark = fingerprint(str(call.get("name")), call.get("input"))
        if mark in seen:
            count += 1
        seen.add(mark)
    return count


def _model(generations: Sequence[Mapping[str, Any]]) -> str:
    names = [str(each.get("model")) for each in generations if each.get("model")]
    return max(set(names), key=names.count) if names else ""


def _at(observation: Mapping[str, Any], key: str) -> datetime | None:
    raw = observation.get(key)
    if not isinstance(raw, str):
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="도구를 여러 번 돈 채팅 턴을 분류합니다")
    parser.add_argument("--min-tools", type=int, default=2)
    parser.add_argument("--since", default=None, help="ISO 날짜. 예: 2026-07-01")
    return parser.parse_args()


def main() -> int:
    import httpx

    public, secret = os.environ.get("LANGFUSE_PUBLIC_KEY"), os.environ.get("LANGFUSE_SECRET_KEY")
    if not public or not secret:
        print("LANGFUSE 키가 없습니다. 아무것도 안 합니다.", file=sys.stderr)
        return 1

    arguments = _arguments()
    base = os.environ.get("LANGFUSE_BASE_URL", "https://cloud.langfuse.com")
    with httpx.Client() as http:
        reader = _Reader(base_url=base, auth=(public, secret), client=http)
        try:
            rows = collect(reader, _entries(reader, arguments.min_tools, arguments.since))
        except UnavailableError as exc:
            print(f"후보를 다 못 받았습니다: {exc}", file=sys.stderr)
            return 1

    if not rows:
        print("조건에 맞는 trace가 없습니다.", file=sys.stderr)
        return 1
    print(summary(rows))
    print()
    print(table(rows))
    if too_many_failures(rows):
        print(
            f"\n조회 실패가 {FAILURE_CEILING:.0%}를 넘습니다. 표를 믿을 수 없습니다.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
