#!/usr/bin/env bash
# 원본 태스크 정의 하나에서 heymoa-ai 와 heymoa-ai-analysis 정의를 만듭니다(APP-855).
# 분석용 파일을 따로 두지 않는 것은 두 벌이 어긋나지 않게 하려는 것입니다.
#
#   derive-task-definitions.sh <원본.json> <single|split> <출력 폴더>
#
# single: 분석 서비스가 아직 없을 때. heymoa-ai.json 하나를 원본 그대로(분석 큐도 켠 채) 씁니다.
# split:  heymoa-ai.json 은 분석 큐를 끄고, heymoa-ai-analysis.json 은 분석 큐 둘만 켭니다.
set -euo pipefail

source_json="$1"
mode="$2"
out="$3"

# 채팅·실시간 서비스는 일부 trace 만 Langfuse 로 보냅니다. 회의 분석은 전부 보냅니다(사용자 결정 10-03).
LIVE_SAMPLE_RATE="0.25"
ANALYSIS_SAMPLE_RATE="1.0"

# 환경 변수를 이름으로 덮어씁니다. 없으면 더합니다.
set_env='def set_env($pairs):
  .containerDefinitions[0].environment |=
    (map(select(.name as $n | $pairs | has($n) | not))
     + ($pairs | to_entries | map({name: .key, value: .value})));'

mkdir -p "${out}"
case "${mode}" in
  single)
    cp "${source_json}" "${out}/heymoa-ai.json"
    ;;
  split)
    jq "${set_env} set_env({
          \"ANALYSIS_CONSUMER_ENABLED\": \"false\",
          \"PROJECT_CONSUMER_ENABLED\": \"false\",
          \"LANGFUSE_SAMPLE_RATE\": \"${LIVE_SAMPLE_RATE}\"
        })" "${source_json}" > "${out}/heymoa-ai.json"
    jq "${set_env} .family = \"heymoa-ai-analysis\"
        | (.containerDefinitions[0].environment[] | select(.name == \"OTEL_RESOURCE_ATTRIBUTES\") | .value) |= . + \",heymoa.role=analysis\"
        | set_env({
          \"ANALYSIS_CONSUMER_ENABLED\": \"true\",
          \"PROJECT_CONSUMER_ENABLED\": \"true\",
          \"LIVE_CONTEXT_ENABLED\": \"false\",
          \"SQS_CONSUMER_ENABLED\": \"false\",
          \"LANGFUSE_SAMPLE_RATE\": \"${ANALYSIS_SAMPLE_RATE}\"
        })" "${source_json}" > "${out}/heymoa-ai-analysis.json"
    ;;
  *)
    echo "모드는 single 이나 split 이어야 합니다: ${mode}" >&2
    exit 2
    ;;
esac
