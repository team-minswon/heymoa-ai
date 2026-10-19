"""명시된 명제 원천의 판만 후보 조회 wire로 투영합니다."""

from typing import Any

import httpx


def proposal_candidates(changes: list[dict[str, Any]], params: httpx.QueryParams) -> dict[str, Any]:
    revisions = {
        (row["proposalId"], row["revision"]): row
        for change in changes
        for row in change.get("revisions", [])
    }
    latest: dict[str, int] = {}
    for identifier, revision in revisions:
        latest[identifier] = max(latest.get(identifier, revision), revision)
    ids = [value for group in params.get_list("candidateIds") for value in group.split(",")]
    versions = [
        int(value) for group in params.get_list("candidateRevisions") for value in group.split(",")
    ]
    keys = list(zip(ids, versions, strict=True))
    after = int(params.get("afterCandidateIndex", "0"))
    limit = int(params["limit"])
    current = params.get("currentOnly", "true") == "true"
    selected = [
        (index, revisions[key])
        for index, key in enumerate(keys[after:], start=after)
        if key in revisions and (not current or key[1] == latest[key[0]])
    ][: limit + 1]
    next_index = selected[limit - 1][0] + 1 if len(selected) > limit else None
    return {
        "proposals": [
            {
                key: row[key]
                for key in (
                    "proposalId",
                    "revision",
                    "kind",
                    "status",
                    "closeReason",
                    "content",
                    "createdSequence",
                )
            }
            for _, row in selected[:limit]
        ],
        "nextCandidateIndex": next_index,
        "examinedThroughCandidateIndex": selected[-1][0] + 1
        if next_index is not None
        else len(keys),
        "batchExhausted": next_index is None,
    }
