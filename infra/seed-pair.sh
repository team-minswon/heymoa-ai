#!/usr/bin/env bash
# 짝 실행에 회의 하나를 심고, 발화를 한 줄씩 흘려 넣습니다.
#
# **세션을 매번 되살립니다.** heymoa-server 의 워치독이 유휴 세션을 `INTERRUPTED` 로
# 끊고 그러면 discovery 에서 그 회의가 사라집니다. 손으로 확인할 때 제일 자주 밟는 함정이라
# 발화를 넣기 전에 항상 되살립니다.
#
#   ./infra/seed-pair.sh init            회의와 첫 발화
#   ./infra/seed-pair.sh say "본문"       발화 하나 추가
#   ./infra/seed-pair.sh state           양쪽 원장 대조
#
# **id 는 canonical TSID 모양이어야 합니다.** 아무 문자열이나 넣으면 heymoa-ai 가 응답
# 파싱에서 거절하고 lane 이 `BLOCKED_CONTRACT` 로 멈춥니다 — 손으로 심을 때 밟는 함정입니다.
#
# segment id 는 sequence 를 16진수 세 자리로 붙입니다. 한 자리로 접으면 16개마다 같은 id 가
# 나와서 근거가 엉뚱한 발화를 가리킵니다.
set -euo pipefail

COMPOSE=(docker compose -f "$(dirname "$0")/compose.pair.yml")
NOTE=0K9GVJT2C4N01
SESSION=0K9GVJT2C4S01

server_sql() { "${COMPOSE[@]}" exec -T server-db psql -U heymoa -d heymoa -v ON_ERROR_STOP=1 "$@"; }
ai_sql() { "${COMPOSE[@]}" exec -T ai-db psql -U heymoa -d heymoa_ai -v ON_ERROR_STOP=1 "$@"; }

revive() {
  server_sql -q -c "
    UPDATE transcription_sessions SET status='ACTIVE', ended_at=NULL, end_reason=NULL,
      ready_expires_at = now() + interval '2 hours', updated_at = now() WHERE id='$SESSION';
    UPDATE notes SET meeting_status='IN_PROGRESS', updated_at=now() WHERE id='$NOTE';"
}

case "${1:-state}" in
  init)
    server_sql -q -c "
      INSERT INTO workspaces (id, name, created_at, updated_at)
        VALUES ('0K9GVJT2C4W01','짝', now(), now()) ON CONFLICT DO NOTHING;
      INSERT INTO projects (id, workspace_id, name, created_at, updated_at)
        VALUES ('0K9GVJT2C4P01','0K9GVJT2C4W01','짝', now(), now()) ON CONFLICT DO NOTHING;
      INSERT INTO notes (id, project_id, title, created_at, updated_at, meeting_status, audio_retained)
        VALUES ('$NOTE','0K9GVJT2C4P01','짝 회의', now(), now(), 'IN_PROGRESS', false) ON CONFLICT DO NOTHING;
      INSERT INTO transcription_sessions (id, note_id, status, ready_expires_at, started_at, created_at, updated_at)
        VALUES ('$SESSION','$NOTE','ACTIVE', now() + interval '2 hours', now(), now(), now()) ON CONFLICT DO NOTHING;"
    "$0" say "목요일에 배포하기로 합니다"
    ;;
  say)
    revive
    server_sql -q -c "
      INSERT INTO transcript_segments
        (id, transcription_session_id, sequence, text, started_at_ms, ended_at_ms, created_at, updated_at, note_id)
      SELECT
        '0K9GVJT2C4' || lpad(upper(to_hex(coalesce(max(sequence), 0) + 1)), 3, '0'), '$SESSION',
        coalesce(max(sequence), 0) + 1, \$\$${2:?발화 본문을 주세요}\$\$,
        coalesce(max(ended_at_ms), 0), coalesce(max(ended_at_ms), 0) + 2000,
        now() - interval '30 seconds', now(), '$NOTE'
      FROM transcript_segments WHERE note_id = '$NOTE';"
    ;;
  state)
    echo "── heymoa-ai 진행"
    ai_sql -c "SELECT watermark_sequence, boundary_sequence, lane_status FROM live_context_progress"
    echo "── heymoa-ai attempt"
    ai_sql -c "SELECT run_key, from_sequence, to_sequence, status FROM live_context_attempts ORDER BY run_key"
    echo "── heymoa-server run"
    server_sql -c "SELECT run_key, status, from_sequence, to_sequence, applied_count FROM context_classification_runs ORDER BY applied_at NULLS FIRST"
    echo "── heymoa-server 후보"
    server_sql -c "SELECT id, kind, status FROM context_candidates"
    ;;
  *)
    echo "init | say <본문> | state" >&2
    exit 2
    ;;
esac
