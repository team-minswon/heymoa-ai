"""실험이 어느 표본을 쟀는지 색인에서 지문으로 셉니다.

본문(`store/`)은 기계마다 있고 없고가 갈리지만 색인은 커밋됩니다. 색인 행의 `content_sha` 로 두 실행이
같은 표본을 쟀는지 본문 없이 대조합니다. **색인의 값을 그대로 믿지 않습니다** — 띄우기 전에 샘플 본문은
`content_sha`(`find_stale_sample_cases`)로, store 본문은 `body_sha`(`find_stale_store_sessions`)로 다시
해시해 색인과 맞춰 봅니다.
"""

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from enum import StrEnum
from pathlib import Path
from typing import Any

import rfc8785

from benchmarks.datasets.card import DatasetCard
from benchmarks.datasets.loading import Origin, TranscriptSession, case_id_of
from benchmarks.datasets.validate import load_index

__all__ = [
    "BodyCheck",
    "body_check",
    "body_sha_of",
    "dataset_fingerprint",
    "find_stale_sample_cases",
    "find_stale_store_sessions",
    "load_index_rows",
    "sample_split",
]

_ID_KEYS = ("case_id", "session_id", "unit_id")
"""색인 행의 단위 식별자 이름입니다. 데이터셋 하나는 이 중 하나만 씁니다."""

_FINGERPRINT_WITH_BODY_SHA = 2
"""`body_sha` 를 세는 지문 정의의 판 번호입니다. 판 번호가 없는 지문은 `content_sha` 만 셉니다."""


class BodyCheck(StrEnum):
    """띄우기 전 검사가 실행이 읽은 본문을 무엇으로 색인과 대조했나입니다."""

    SAMPLE_CONTENT_SHA = "sample_content_sha"
    STORE_BODY_SHA = "store_body_sha"
    UNVERIFIED = "unverified"
    """store 색인에 `body_sha` 가 없어 본문을 대조하지 못했습니다. 막지 않고 기록에 남깁니다."""


def content_sha_of(path: Path) -> str:
    """단위 파일 하나의 본문 지문입니다. 파일 바이트의 sha256 이고, 샘플 색인의 `content_sha` 가 이 값입니다."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def body_sha_of(session: TranscriptSession) -> str:
    """로더가 store 에서 읽은 세션 하나의 본문 지문입니다. 색인의 `body_sha` 가 이 값입니다.

    `TranscriptSession.model_dump(mode="json")` 을 발화 `sequence` 순으로 두고, RFC 8785(JCS)로 적은
    UTF-8 바이트의 sha256 입니다. JCS 가 키를 정렬하므로 parquet 의 열 순서와 인코딩은 지문에 들지
    않고, 로더가 채우는 기본값(`source_sequence: null`)은 듭니다.
    """
    body = session.model_dump(mode="json")
    body["utterances"].sort(key=lambda line: line["sequence"])
    return hashlib.sha256(rfc8785.dumps(body)).hexdigest()


def load_index_rows(card: DatasetCard, *, root: Path) -> dict[str, dict[str, Any]]:
    """색인 행을 단위 식별자로 읽습니다. 식별자는 `case_id`·`session_id`·`unit_id` 중 행에 있는 것입니다.

    Raises:
        FileNotFoundError: 색인이 없습니다.
        KeyError: 식별자가 없는 행이 있습니다.
    """
    return {_id_of(row): row for row in load_index(card, root=root)}


def _id_of(row: Mapping[str, Any]) -> str:
    for key in _ID_KEYS:
        if key in row:
            return str(row[key])
    raise KeyError(f"색인 행에 단위 식별자가 없습니다: {sorted(row)}")


def find_stale_sample_cases(
    card: DatasetCard, rows: Mapping[str, Mapping[str, Any]], *, root: Path
) -> tuple[str, ...]:
    """샘플 본문이 색인의 `content_sha` 와 다른 케이스 id 를 이름순으로 찾습니다.

    로더가 읽는 `samples/<데이터셋>/*.json` 을 파일 이름(확장자 뺀 것)으로 색인 행에 비춥니다. 색인에
    행이 없는 파일도 다르다고 셉니다 — 지문에 안 들어간 본문을 실험이 읽게 되기 때문입니다.
    """
    folder = root / "samples" / card.name
    return tuple(
        case_id_of(path)
        for path in sorted(folder.glob("*.json"))
        if rows.get(case_id_of(path), {}).get("content_sha") != content_sha_of(path)
    )


def find_stale_store_sessions(
    rows: Mapping[str, Mapping[str, Any]], sessions: Sequence[TranscriptSession]
) -> tuple[str, ...]:
    """store 에서 읽은 세션과 색인의 `body_sha` 가 어긋난 단위 id 를 이름순으로 찾습니다.

    읽은 세션의 행에 `body_sha` 가 없거나 다르면 어긋난 것입니다. 색인에 `body_sha` 가 있는데 읽은
    세션이 없는 단위도 셉니다 — 지문에 든 본문을 실험이 못 읽은 것입니다. 발화가 없어 store 에 세션이
    없는 단위는 `body_sha` 도 없으므로 걸리지 않습니다.
    """
    read = {session.session_id: body_sha_of(session) for session in sessions}
    stale = {key for key, sha in read.items() if rows.get(key, {}).get("body_sha") != sha}
    gone = {key for key, row in rows.items() if "body_sha" in row and key not in read}
    return tuple(sorted(stale | gone))


def body_check(origin: str, rows: Mapping[str, Mapping[str, Any]]) -> BodyCheck:
    """띄우기 전 검사를 통과한 실행이 본문을 무엇으로 대조했나입니다.

    store 색인은 행 하나라도 `body_sha` 가 있어야 검사가 본문을 대조합니다. 샘플은 늘 대조합니다.
    """
    if origin != Origin.STORE:
        return BodyCheck.SAMPLE_CONTENT_SHA
    if any("body_sha" in row for row in rows.values()):
        return BodyCheck.STORE_BODY_SHA
    return BodyCheck.UNVERIFIED


def dataset_fingerprint(card: DatasetCard, rows: Mapping[str, Mapping[str, Any]]) -> str:
    """데이터셋 지문입니다.

    카드의 이름·크기와, 색인 행의 `(단위 식별자, content_sha)` 를 식별자 순으로 늘어놓은 목록을 JSON 으로
    적어 sha256 을 냅니다. 색인에 `body_sha` 가 하나라도 있으면 판 번호 `version: 2` 를 싣고 행마다
    `body_sha`(없으면 `null`)를 셋째 칸에 둡니다 — 원천이 같아도 변환이 달라진 본문이 같은 지문을 갖지
    않게 합니다. card가 `group_keys`를 선언하면 판 번호 3으로 source group 값까지 셉니다. 같은
    원천에서 파생한 case의 partition을 index 수정으로 바꿔도 지문이 유지되지 않습니다.
    expectation SHA가 있으면 판 번호 4로 정답·forbid 전체와 normalized template도 함께 셉니다.
    `body_sha`와 group key가 없는 색인의 지문은 예전 정의 그대로입니다.
    """
    body: dict[str, object]
    if card.group_keys and any("expectation_sha256" in row for row in rows.values()):
        body = {
            "version": 4,
            "name": card.name,
            "size": card.size,
            "group_keys": card.group_keys,
            "rows": sorted(
                (
                    key,
                    row.get("content_sha"),
                    row.get("body_sha"),
                    row.get("expectation_sha256"),
                    row.get("normalized_template_sha256"),
                    tuple(row.get(group_key) for group_key in card.group_keys),
                )
                for key, row in rows.items()
            ),
        }
    elif card.group_keys:
        body = {
            "version": 3,
            "name": card.name,
            "size": card.size,
            "group_keys": card.group_keys,
            "rows": sorted(
                (
                    key,
                    row.get("content_sha"),
                    row.get("body_sha"),
                    tuple(row.get(group_key) for group_key in card.group_keys),
                )
                for key, row in rows.items()
            ),
        }
    elif any("body_sha" in row for row in rows.values()):
        body = {
            "version": _FINGERPRINT_WITH_BODY_SHA,
            "name": card.name,
            "size": card.size,
            "rows": sorted(
                (key, row.get("content_sha"), row.get("body_sha")) for key, row in rows.items()
            ),
        }
    else:
        body = {
            "name": card.name,
            "size": card.size,
            "rows": sorted((key, row.get("content_sha")) for key, row in rows.items()),
        }
    return hashlib.sha256(json.dumps(body, ensure_ascii=False).encode()).hexdigest()


def sample_split(
    rows: Mapping[str, Mapping[str, Any]], case_ids: Iterable[str]
) -> dict[str, str | None]:
    """실행이 돈 케이스의 분할 이름·케이스 목록 지문·이름을 못 정한 이유입니다.

    분할은 색인의 `split` 열에서 읽습니다. 열이 없거나 케이스가 여러 분할에 걸치면 이름을 비우고 이유를
    적습니다 — 분할을 모르는 실행을 `bench` 로 읽으면 튜닝에 쓴 표본으로 일반화를 주장하게 됩니다.
    케이스 목록 지문은 식별자를 정렬해 줄바꿈으로 이은 것의 sha256 입니다.
    """
    ids = sorted(case_ids)
    found = {rows.get(case_id, {}).get("split") for case_id in ids}
    named = sorted(str(split) for split in found if split)
    cases_sha = hashlib.sha256("\n".join(ids).encode()).hexdigest()
    if not named:
        return {"name": None, "cases_sha": cases_sha, "reason": "색인에 분할 열이 없습니다"}
    if len(found) > 1:
        spread = ", ".join(named + (["분할 없음"] if None in found else []))
        return {
            "name": None,
            "cases_sha": cases_sha,
            "reason": f"케이스가 여러 분할에 걸칩니다: {spread}",
        }
    return {"name": named[0], "cases_sha": cases_sha, "reason": None}
