#!/usr/bin/env bash
# 사용: run.sh run <정의>  |  run.sh grade <결과 폴더> <판정 모델> <상한> [원장 이름]
set -euo pipefail
W=/home/min/Projects/HeyMoa/model-sweep
cd /home/min/Projects/HeyMoa/heymoa-ai-exp-model-sweep
set -a; . ./.env; . ~/.secret/openrouter.env; set +a
export LLM_API_KEY=$HEYMOA_EXPERIMENT_KEY GATEWAY_BASE_URL=https://openrouter.ai/api/v1 BENCHMARK_RESULTS_BUCKET=
C="--pricing $W/pricing.yaml --datasets /home/min/Projects/HeyMoa/fr-datasets"
case $1 in
  run) exec uv run python -m benchmarks run "$2" --paid $C --ledger "$W/ledger-run-$(basename "$2" .yaml).jsonl" \
         --results "$W/results" --cassettes "${CASSETTES:-$W/cassettes}" ;;
  grade) exec uv run python -m benchmarks grade "$2" --paid --judge-source gateway --judge-model "$3" \
         --max-usd "$4" $C --ledger "$W/ledger-$(basename "$2")-$(basename "$3").jsonl" "${@:5}" ;;
esac
