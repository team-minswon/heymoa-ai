"""할 일 목록을 고치고, 결과를 붙이고, 다음에 돌 할 일을 고릅니다. 실행은 부르는 쪽이 합니다."""

from collections.abc import Collection, Sequence

from heymoa.application.dto.chat_plan import Todo, TodoResult

__all__ = ["ready", "revise_plan", "settle"]


def revise_plan(current: Sequence[Todo], asked: Sequence[Todo]) -> list[Todo]:
    """목록을 새것으로 바꿉니다. done 으로 다시 적은 할 일은 앞서 붙은 발견을 지키고, 나머지는 발견을 비웁니다.

    같은 번호가 두 번이면 앞의 것만 둡니다. 번호가 겹치면 결과를 어느 할 일에 붙일지 정할 수 없습니다.
    """
    found = {each["id"]: each["finding"] for each in current}
    unique = {each["id"]: each for each in reversed(asked)}
    kept = [unique[key] for key in dict.fromkeys(each["id"] for each in asked)]
    return [
        Todo(**{**each, "finding": found.get(each["id"], "") if each["status"] == "done" else ""})
        for each in kept
    ]


UNAVAILABLE = "이 턴에 쓸 수 없는 탐색이라 돌리지 않았습니다."


def settle(
    plan: Sequence[Todo],
    results: Sequence[TodoResult],
    workers: Collection[str],
    *,
    unavailable: str = UNAVAILABLE,
) -> list[Todo]:
    """끝난 탐색의 결과를 할 일에 붙이고, 못 도는 대기 할 일을 실패나 막힘으로 바꿉니다.

    `workers` 에 없는 탐색을 맡긴 할 일은 실패입니다. 앞 할 일이 실패·막힘이거나, 목록에 없는 할 일을
    기다리거나, 서로를 기다리는 할 일은 막힘입니다. 그대로 두면 아무것도 고를 수 없는데 대기가 남아
    계획이 끝나지 않습니다.
    """
    by_id: dict[str, TodoResult] = {each["id"]: each for each in results}
    for each in plan:
        if each["status"] == "pending" and each["worker"] not in workers:
            by_id[each["id"]] = TodoResult(id=each["id"], status="failed", finding=unavailable)
    settled = [
        Todo(
            **{
                **each,
                "status": by_id[each["id"]]["status"],
                "finding": by_id[each["id"]]["finding"],
                "outcome": by_id[each["id"]].get("outcome", ""),
            }
        )
        if each["id"] in by_id
        else each
        for each in plan
    ]
    runnable = {each["id"] for each in settled if each["status"] == "done"}
    pending = [each for each in settled if each["status"] == "pending"]
    while grown := [
        each["id"]
        for each in pending
        if each["id"] not in runnable and set(each["depends_on"]) <= runnable
    ]:
        runnable.update(grown)
    return [
        Todo(**{**each, "status": "blocked"})
        if each["status"] == "pending" and each["id"] not in runnable
        else each
        for each in settled
    ]


def ready(plan: Sequence[Todo], limit: int) -> list[Todo]:
    """앞 할 일이 다 끝난 대기 할 일을 목록 순서로 `limit` 개까지 고릅니다."""
    done = {each["id"] for each in plan if each["status"] == "done"}
    waiting = [
        each for each in plan if each["status"] == "pending" and set(each["depends_on"]) <= done
    ]
    return waiting[:limit]
