#!/usr/bin/env bash
# 파일럿 채팅 채점: APP-1690 코드(실비 상한)로 sol(주장 포함)·qwen4-max(등급만). 판정자마다 폴더 사본.
W=/home/min/Projects/HeyMoa/model-sweep
g() { local R=$1 j=$2 cap=$3; shift 3; local n=$(basename $j) L=$W/logs/grade-$(basename $R)-$(basename $j).log
  [ -d $R-$n ] || cp -rf $R $R-$n
  ( cd /home/min/Projects/HeyMoa/heymoa-ai-app-1690; set -a; . ./.env; . ~/.secret/openrouter.env; set +a
    export LLM_API_KEY=$HEYMOA_EXPERIMENT_KEY GATEWAY_BASE_URL=https://openrouter.ai/api/v1 BENCHMARK_RESULTS_BUCKET=
    uv run python -m benchmarks grade $R-$n --paid --judge-source gateway --judge-model $j --max-usd $cap \
      --pricing $W/pricing.yaml --datasets /home/min/Projects/HeyMoa/fr-datasets --ledger $W/ledger-$(basename $R)-$n.jsonl "$@" ) > $L 2>&1
  echo "$(basename $R) $n exit $? | $(grep -v 자리표시 $L | tail -2 | tr '\n' ' ')"; }
for e in ${RUNS:-e028-ms-chat-scope3-2026-11-20-chat e029-ms-pilot2-chat-2026-11-20-chat}; do
  g $W/results/$e openai/gpt-6-sol 12
  g $W/results/$e qwen/qwen4-max 4 --grades-only
done
