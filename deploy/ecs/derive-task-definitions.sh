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

# 환경 변수를 이름으로 덮어씁니다. 없으면 더합니다.
set_env='def set_env($pairs):
  .containerDefinitions[0].environment |=
    (map(select(.name as $n | $pairs | has($n) | not))
     + ($pairs | to_entries | map({name: .key, value: .value})));'

# service.instance.id 는 역할마다 하나로 고정합니다(APP-1138). 비워 두면 프로세스마다 새 UUID 가 붙어
# 배포할 때마다 모든 시계열이 새로 생깁니다. 역할마다 태스크가 하나라 겹치지 않고, 배포 중 두 태스크가
# 잠깐 함께 돌 때만 카운터가 섞입니다. 태스크를 늘리면 태스크 id 로 바꿔야 합니다.
mkdir -p "${out}"
case "${mode}" in
  single)
    cp "${source_json}" "${out}/heymoa-ai.json"
    ;;
  split)
    jq "${set_env} set_env({
          \"ANALYSIS_CONSUMER_ENABLED\": \"false\"
        })" "${source_json}" > "${out}/heymoa-ai.json"
    jq "${set_env} .family = \"heymoa-ai-analysis\"
        | (.containerDefinitions[0].environment[] | select(.name == \"OTEL_RESOURCE_ATTRIBUTES\") | .value) |= (sub(\"service.instance.id=heymoa-ai\"; \"service.instance.id=heymoa-ai-analysis\") + \",heymoa.role=analysis\")
        | set_env({
          \"ANALYSIS_CONSUMER_ENABLED\": \"true\",
          \"LIVE_CONTEXT_ENABLED\": \"false\",
          \"SQS_CONSUMER_ENABLED\": \"false\"
        })" "${source_json}" > "${out}/heymoa-ai-analysis.json"
    ;;
  *)
    echo "모드는 single 이나 split 이어야 합니다: ${mode}" >&2
    exit 2
    ;;
esac
