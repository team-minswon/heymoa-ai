#!/usr/bin/env bash
# 짝 실행에 회의 하나를 심고, 발화를 한 줄씩 흘려 넣습니다.
#
# **세션을 매번 되살립니다.** heymoa-server 의 워치독이 유휴 세션을 `INTERRUPTED` 로
# 끊고 그러면 discovery 에서 그 회의가 사라집니다. 손으로 확인할 때 제일 자주 밟는 함정이라
# 발화를 넣기 전에 항상 되살립니다.
#
#   ./infra/seed-pair.sh init            회의와 첫 발화
#   ./infra/seed-pair.sh say "본문"       발화 하나 추가
#   ./infra/seed-pair.sh meeting         참여자·안건을 심고 전사 세션을 닫습니다
#   ./infra/seed-pair.sh diarize         화자 분리 성공(라벨·매핑·화자 지정)
#   ./infra/seed-pair.sh diarize-failed  화자 분리 실패
#   ./infra/seed-pair.sh state           양쪽 원장 대조
#
# `PAIR_PREFIX` 로 회의를 가릅니다(id 앞 열 자리). 회의 뒤 분석은 회의를 끝내므로 실시간 lane 이
# 쓰는 기본 회의와 섞지 않습니다.
#
# **id 는 canonical TSID 모양이어야 합니다.** 아무 문자열이나 넣으면 heymoa-ai 가 응답
# 파싱에서 거절하고 lane 이 `BLOCKED_CONTRACT` 로 멈춥니다 — 손으로 심을 때 밟는 함정입니다.
#
# segment id 는 sequence 를 16진수 세 자리로 붙입니다. 한 자리로 접으면 16개마다 같은 id 가
# 나와서 근거가 엉뚱한 발화를 가리킵니다.
set -euo pipefail

COMPOSE=(docker compose -f "$(dirname "$0")/compose.pair.yml")
PREFIX=${PAIR_PREFIX:-0K9GVJT2C4}
NOTE=${PREFIX}N01
SESSION=${PREFIX}S01
MEMBER=0K9GVJT2C4B01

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
      INSERT INTO users (id, name, email, created_at, updated_at)
        VALUES ('$MEMBER','민수','pair-member@example.com', now(), now()) ON CONFLICT DO NOTHING;
      INSERT INTO workspace_members (id, workspace_id, user_id, role, created_at, updated_at)
        VALUES ('0K9GVJT2C4M01','0K9GVJT2C4W01','$MEMBER','MEMBER', now(), now()) ON CONFLICT DO NOTHING;
      INSERT INTO notes (id, project_id, title, created_at, updated_at, meeting_status, audio_retained, meeting_started_by_user_id)
        VALUES ('$NOTE','0K9GVJT2C4P01','짝 회의', now(), now(), 'IN_PROGRESS', false, '$MEMBER') ON CONFLICT DO NOTHING;
      INSERT INTO transcription_sessions (id, note_id, status, ready_expires_at, started_at, created_at, updated_at)
        VALUES ('$SESSION','$NOTE','ACTIVE', now() + interval '2 hours', now(), now(), now()) ON CONFLICT DO NOTHING;"
    "$0" say "목요일에 배포하기로 합니다"
    ;;
  say)
    # 시간 게이트(pair.yml live.gate.time_threshold_seconds)를 이미 지난 발화로 심어 바로 배치가 섭니다
    revive
    server_sql -q -c "
      INSERT INTO transcript_segments
        (id, transcription_session_id, sequence, text, started_at_ms, ended_at_ms, created_at, updated_at, note_id)
      SELECT
        '$PREFIX' || lpad(upper(to_hex(coalesce(max(sequence), 0) + 1)), 3, '0'), '$SESSION',
        coalesce(max(sequence), 0) + 1, \$\$${2:?발화 본문을 주세요}\$\$,
        coalesce(max(ended_at_ms), 0), coalesce(max(ended_at_ms), 0) + 2000,
        now() - interval '40 seconds', now(), '$NOTE'
      FROM transcript_segments WHERE note_id = '$NOTE';"
    ;;
  meeting)
    # 회의 종료는 활성 전사 세션이 있으면 409 라 세션을 닫습니다. 화자 분리는 diarize 가 따로 심습니다
    server_sql -q -c "
      INSERT INTO note_participants (id, note_id, user_id, created_at, updated_at)
        VALUES ('${PREFIX}Q01','$NOTE','$MEMBER', now(), now()) ON CONFLICT DO NOTHING;
      INSERT INTO note_agendas (id, note_id, content, created_by, created_at, updated_at)
        VALUES ('${PREFIX}G01','$NOTE','배포 일정','$MEMBER', now(), now()) ON CONFLICT DO NOTHING;
      UPDATE transcription_sessions SET status='INTERRUPTED', ended_at=now(), end_reason='HEARTBEAT_TIMEOUT',
        updated_at=now() WHERE id='$SESSION';"
    ;;
  diarize-failed)
    # 업체가 실패로 끝낸 화자 분리입니다. 서버는 매핑 전에 끝내므로 발화에 화자 라벨이 붙지 않습니다
    server_sql -q -c "
      INSERT INTO diarization_jobs (id, note_id, stage, outcome, merged_resampled, created_at, updated_at)
        VALUES ('${PREFIX}D01','$NOTE','AWAITING_REVIEW','FAILED', false, now(), now()) ON CONFLICT DO NOTHING;"
    ;;
  diarize)
    # 화자 분리를 흉내 냅니다(qa.md Q1 의 가짜 SUCCEEDED). 회의 종료 뒤 종료 경계까지 반영이 끝나면
    # 서버가 스스로 한 번 요청합니다
    server_sql -q -c "
      UPDATE transcript_segments SET speaker_label = 'S' || (2 - sequence % 2) WHERE note_id = '$NOTE';
      INSERT INTO diarization_jobs (id, note_id, stage, outcome, merged_resampled, created_at, updated_at, mapped_at)
        VALUES ('${PREFIX}D01','$NOTE','CONFIRMED','SUCCEEDED', false, now(), now(), now()) ON CONFLICT DO NOTHING;
      INSERT INTO diarization_segment_mappings (job_id, segment_id, speaker_label)
        SELECT '${PREFIX}D01', id, speaker_label FROM transcript_segments WHERE note_id = '$NOTE'
        ON CONFLICT DO NOTHING;
      INSERT INTO speaker_assignments (id, note_id, speaker_label, participant_id, edited_by_user_id, created_at, updated_at)
        VALUES ('${PREFIX}H01','$NOTE','S1','${PREFIX}Q01','$MEMBER', now(), now()) ON CONFLICT DO NOTHING;
      UPDATE transcription_sessions SET status='INTERRUPTED', ended_at=now(), end_reason='HEARTBEAT_TIMEOUT',
        updated_at=now() WHERE id='$SESSION';"
    ;;
  state)
    echo "── heymoa-ai 진행"
    ai_sql -c "SELECT watermark_sequence, boundary_sequence, lane_status FROM live_context_progress"
    echo "── heymoa-ai attempt"
    ai_sql -c "SELECT run_key, from_sequence, to_sequence, status FROM live_context_attempts ORDER BY run_key"
    echo "── heymoa-server run"
    server_sql -c "SELECT id, start_sequence, end_sequence, completed_at IS NOT NULL AS completed, rejection_reason FROM transcript_analysis_runs ORDER BY start_sequence"
    echo "── heymoa-server 명제"
    server_sql -c "SELECT proposal_id, revision, kind, status, close_reason, left(content, 30) AS content FROM proposals ORDER BY proposal_id, revision"
    ;;
  *)
    echo "init | say <본문> | meeting | diarize | diarize-failed | state" >&2
    exit 2
    ;;
esac
