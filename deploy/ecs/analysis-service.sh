#!/usr/bin/env bash
# 분석 서비스(heymoa-ai-analysis)를 만들고 두 서비스에 CPU 오토스케일링을 겁니다(APP-855).
# 운영 인프라를 바꾸므로 기본은 실행할 명령만 출력합니다. 출력을 확인한 뒤 --apply 로 실행합니다.
#
#   analysis-service.sh <배포된 이미지의 커밋 SHA 40자> [--apply]
#
# 실행 순서: 이 스크립트(--apply) → deploy.yml 을 같은 SHA 로. 배포가 분석 서비스를 보고 기존 서비스의
# 분석 큐를 끕니다. 되돌리기: 분석 서비스를 0으로 줄이고 이전 SHA 로 배포합니다.
set -euo pipefail

sha="${1:?커밋 SHA 40자가 필요합니다}"
apply="${2:-}"
if ! printf '%s' "${sha}" | grep -Eq '^[0-9a-f]{40}$'; then
  echo "커밋 SHA 40자(소문자 hex)여야 합니다: ${sha}" >&2
  exit 2
fi

CLUSTER=heymoa
REGION=ap-northeast-2
REGISTRY=110080810555.dkr.ecr.${REGION}.amazonaws.com
NETWORK="awsvpcConfiguration={subnets=[subnet-0b7a79a21fbaf14df,subnet-0677c2d75152dc14a],securityGroups=[sg-089179d9e8038f959],assignPublicIp=ENABLED}"
# 채팅 이름(heymoa-ai)을 게시하지 않고 클라이언트로만 붙습니다. 게시하면 채팅이 분석 서비스로 갑니다.
NAMESPACE=arn:aws:servicediscovery:${REGION}:110080810555:namespace/ns-nhdgylwl7dkoomk2
here="$(cd "$(dirname "$0")" && pwd)"

run() {
  printf '%q ' "$@"
  printf '\n'
  if [ "${apply}" = "--apply" ]; then
    "$@"
  fi
}

work="$(mktemp -d)"
"${here}/derive-task-definitions.sh" "${here}/task-definition.json" split "${work}"
sed "s|IMAGE_PLACEHOLDER|${REGISTRY}/heymoa-ai:${sha}|" "${work}/heymoa-ai-analysis.json" > "${work}/analysis-image.json"
mv "${work}/analysis-image.json" "${work}/heymoa-ai-analysis.json"

# 배포 역할은 지금 heymoa-ai 서비스만 갱신·조회할 수 있습니다. 분석 서비스를 더합니다.
# 아래 문서는 heymoa-ai-ecs-deploy 인라인 정책 전체를 다시 씁니다(10-03 읽은 정책에 서비스 하나를 더한 것).
DEPLOY_POLICY='{"Version":"2012-10-17","Statement":[
{"Effect":"Allow","Action":["ecs:RegisterTaskDefinition","ecs:DescribeTaskDefinition","ecs:DescribeTasks","ecs:ListTasks"],"Resource":"*"},
{"Effect":"Allow","Action":["ecs:UpdateService","ecs:DescribeServices"],"Resource":["arn:aws:ecs:ap-northeast-2:110080810555:service/heymoa/heymoa-ai","arn:aws:ecs:ap-northeast-2:110080810555:service/heymoa/heymoa-ai-analysis"]},
{"Effect":"Allow","Action":"ecs:RunTask","Resource":"arn:aws:ecs:ap-northeast-2:110080810555:task-definition/heymoa-ai:*"},
{"Effect":"Allow","Action":"iam:PassRole","Resource":["arn:aws:iam::110080810555:role/heymoa-ecs-execution-role","arn:aws:iam::110080810555:role/heymoa-ai-task-role"]}]}'
run aws iam put-role-policy --role-name heymoa-ai-deploy-role --policy-name heymoa-ai-ecs-deploy \
  --policy-document "${DEPLOY_POLICY}"

run aws ecs register-task-definition --region "${REGION}" \
  --cli-input-json "file://${work}/heymoa-ai-analysis.json"
run aws ecs create-service --region "${REGION}" --cluster "${CLUSTER}" \
  --service-name heymoa-ai-analysis --task-definition heymoa-ai-analysis \
  --desired-count 1 --launch-type FARGATE --network-configuration "${NETWORK}" \
  --deployment-configuration "deploymentCircuitBreaker={enable=true,rollback=true}" \
  --service-connect-configuration "enabled=true,namespace=${NAMESPACE}"
# 분석 태스크가 실제로 뜰 때까지 기다립니다. 뜨기 전에 배포하면 배포가 한 서비스 모드를 고릅니다.
run aws ecs wait services-stable --region "${REGION}" --cluster "${CLUSTER}" \
  --services heymoa-ai-analysis

scale() {
  local service="$1" min="$2" max="$3"
  run aws application-autoscaling register-scalable-target --region "${REGION}" \
    --service-namespace ecs --scalable-dimension ecs:service:DesiredCount \
    --resource-id "service/${CLUSTER}/${service}" --min-capacity "${min}" --max-capacity "${max}"
  run aws application-autoscaling put-scaling-policy --region "${REGION}" \
    --service-namespace ecs --scalable-dimension ecs:service:DesiredCount \
    --resource-id "service/${CLUSTER}/${service}" --policy-name cpu-60 \
    --policy-type TargetTrackingScaling \
    --target-tracking-scaling-policy-configuration \
    '{"TargetValue":60.0,"PredefinedMetricSpecification":{"PredefinedMetricType":"ECSServiceAverageCPUUtilization"},"ScaleOutCooldown":60,"ScaleInCooldown":300}'
}
# 범위는 사용자 결정(10-03)입니다. 실시간·채팅 2~6, 분석 1~3.
scale heymoa-ai 2 6
scale heymoa-ai-analysis 1 3

if [ "${apply}" != "--apply" ]; then
  echo "# 위 명령은 출력만 했습니다. 확인한 뒤 --apply 로 실행합니다." >&2
fi
