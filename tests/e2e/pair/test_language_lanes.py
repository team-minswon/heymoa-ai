"""저장된 영어 회의 언어가 실시간·분석 모델 호출과 callback을 통과하는지 확인합니다."""

import json
from collections.abc import Callable
from typing import Any

import pytest

from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.policies.loading import load_policies
from tests.e2e.pair.conftest import wait_until
from tests.e2e.pair.test_meeting_analysis_lane import ALL_REGIONS, _settled_regions

pytestmark = [pytest.mark.e2e, pytest.mark.pair]

Sql = Callable[[str], str]
Api = Callable[..., tuple[int, Any]]


def _saw_english(inputs: list[Any], prompt: str, text: str = "") -> bool:
    prefix = json.dumps(prompt[:80], ensure_ascii=False)[1:-1]
    return any(
        prefix in json.dumps(item, ensure_ascii=False)
        and text in json.dumps(item, ensure_ascii=False)
        for item in inputs
    )


def test_영어_회의_snapshot이_영어_분류로_적용됩니다(
    seed: Callable[..., None],
    server_sql: Sql,
    server_internal_api: Api,
    fake_model: Callable[..., dict[str, Any]],
) -> None:
    prefix, note = "0K9GVJT2E1", "0K9GVJT2E1N01"
    seed(prefix, "init")
    server_sql(f"UPDATE notes SET language='en' WHERE id='{note}'")
    since = fake_model("/seen")["count"]
    utterance = "We will release the English build on Friday."
    seed(prefix, "say", utterance)
    applied = wait_until(
        lambda: server_sql(
            f"SELECT count(*) > 0 FROM transcript_analysis_runs WHERE note_id='{note}' AND end_sequence >= 2 AND completed_at IS NOT NULL AND rejection_reason IS NULL"
        ),
        lambda value: value == "t",
    )
    status, snapshot = server_internal_api(
        f"/internal/v1/notes/{note}/transcript-analysis-snapshot?afterSequence=1&toSequence=2"
    )
    seen = fake_model(f"/seen?since={since}")["inputs"]
    prompt = load_policies(language=Language.EN).prompt_fallbacks["live/context"]
    assert (
        status,
        snapshot["data"]["language"],
        applied,
        _saw_english(seen, prompt, utterance),
    ) == (200, "en", "t", True)


def test_영어_회의의_분석_캡처와_영어_모델_결과가_server에_반영됩니다(
    seed: Callable[..., None],
    server_sql: Sql,
    server_api: Api,
    fake_model: Callable[..., dict[str, Any]],
) -> None:
    prefix, note = "0K9GVJT2E2", "0K9GVJT2E2N01"
    seed(prefix, "init")
    server_sql(f"UPDATE notes SET language='en' WHERE id='{note}'")
    seed(prefix, "say", "The rollout checklist is assigned to the release team.")
    seed(prefix, "meeting")
    seed(prefix, "diarize")
    since = fake_model("/seen")["count"]
    status, _ = server_api("POST", f"/v1/notes/{note}/meeting-end")
    assert status == 200
    regions = _settled_regions(server_sql, note, ALL_REGIONS)
    captured = server_sql(
        f"SELECT string_agg(DISTINCT request_body::jsonb->>'language', ',') FROM meeting_analysis_requests WHERE note_id='{note}'"
    )
    seen = fake_model(f"/seen?since={since}")["inputs"]
    prompt = load_policies(language=Language.EN).prompt_fallbacks["meeting/meeting-overview"]
    headline = server_sql(
        f"SELECT count(*) FROM meeting_analysis_requests q, jsonb_array_elements(q.callback_body::jsonb->'regions') r WHERE q.note_id='{note}' AND r->>'region'='SUMMARY' AND r->'result'->>'headline'='Pair meeting headline'"
    )
    assert (captured, regions, _saw_english(seen, prompt), headline) == (
        "en",
        ALL_REGIONS,
        True,
        "1",
    )
