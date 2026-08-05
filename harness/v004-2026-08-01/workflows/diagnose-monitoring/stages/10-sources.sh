#!/usr/bin/env bash
# flow:desc 무엇을 볼 수 있나
source "$FLOW_LIB"
# 없는 원천을 있는 척하면 발견이 거짓말이 됩니다
have=0
look() {
  if eval "$2" >/dev/null 2>&1; then flow_card "$1" "볼 수 있습니다"; have=$((have + 1))
  else flow_card "$1" "못 봅니다" "$3"; fi
}
look Langfuse 'grep -q "^LANGFUSE_SECRET_KEY=" .env' '.env 에 키가 없습니다'
look metrics  'test -s harness/metrics.tsv' '아직 안 쌓였습니다'
look 원장     'test -s harness/findings-ledger.md' '아직 안 쌓였습니다'
look OTel     'grep -q "^OTEL_EXPORTER_OTLP_ENDPOINT=" .env' '엔드포인트가 없습니다'
look AWS      'aws sts get-caller-identity' 'aws login 이 필요합니다'
look Docker   'docker compose ps' '띄운 것이 없습니다'
flow_log "볼 수 있는 원천 ${have}개"
[ "$have" -gt 0 ]
