from heymoa.application.dto.live.dispatch import PreparedAttempt
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.domain.value_objects.live_dispatch import AttemptStatus

NOTE = parse_tsid("01JAAAAAAAAAA")
OTHER_NOTE = parse_tsid("01JBBBBBBBBBB")
RUN_1 = parse_tsid("01JCCCCCCCCCC")
RUN_2 = parse_tsid("01JDDDDDDDDDD")


def attempt(
    *,
    note_id: Tsid = NOTE,
    run_key: Tsid = RUN_1,
    from_sequence: int = 1,
    to_sequence: int = 3,
    snapshot_key: str | None = "note:3",
    payload: bytes | None = b'{"segments":[1,2,3]}',
    payload_hash: str | None = "sha256:prepared",
    status: AttemptStatus = AttemptStatus.PREPARED,
    retry_count: int = 0,
    failure: str | None = None,
) -> PreparedAttempt:
    return PreparedAttempt(
        run_key,
        note_id,
        from_sequence,
        to_sequence,
        snapshot_key,
        payload,
        payload_hash,
        status,
        retry_count,
        failure,
    )


def retry(
    *,
    note_id: Tsid = NOTE,
    run_key: Tsid = RUN_1,
    retry_count: int = 1,
    failure: str = "일시 실패",
) -> PreparedAttempt:
    return attempt(
        note_id=note_id,
        run_key=run_key,
        snapshot_key=None,
        payload=None,
        payload_hash=None,
        status=AttemptStatus.RETRYABLE_FAILURE,
        retry_count=retry_count,
        failure=failure,
    )
