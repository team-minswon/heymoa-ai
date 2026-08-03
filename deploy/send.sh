#!/usr/bin/env bash
# EC2의 heymoa-ai에 배포 명령을 보내고 끝날 때까지 기다립니다.
#
# **CI와 사람이 같은 것을 씁니다.** 여기 있는 SSM 명령이 두 벌이 되면 한쪽만 고쳐진
# 채로 배포가 돕니다. `cd.yml`은 자격증명만 OIDC로 얻고 이 파일을 부릅니다.
#
# 사람이 직접 돌릴 때는 자격증명을 먼저 얻습니다 (`aws login` 또는 AWS_PROFILE).
# GitHub Actions가 결제로 안 뜰 때의 우회로이기도 합니다.
#
#   ./deploy/send.sh
set -euo pipefail

readonly REGION="${AWS_REGION:-ap-northeast-2}"
readonly INSTANCE_ID="${INSTANCE_ID:-i-08691b15dcf1359d5}"
readonly BRANCH="${DEPLOY_BRANCH:-dev}"
readonly POLL_SECONDS=10
readonly POLL_TRIES=120

# SSM은 root로 붙습니다. 리포가 ubuntu 소유라 그대로 git을 돌리면 dubious ownership으로 막힙니다.
#
# **스크립트를 부르기 전에 여기서 먼저 받습니다.** `deploy.sh`도 안에서 fetch를 하지만,
# EC2의 클론이 그 파일이 없던 시절 커밋에 있으면 실행 자체가 `No such file or directory`로
# 끝나서 안쪽 fetch에 도달하지 못합니다.
#
# **`checkout -f`와 `clean -fd`가 필요합니다.** 그냥 `checkout`은 로컬 수정이 있으면 거기서
# 멈추고 뒤의 `reset --hard`에 도달하지 못합니다. 실제로 첫 배포가 손으로 고쳐둔
# `deploy/compose.yml` 때문에 그렇게 실패했습니다. 배포는 박스에 무엇이 남아 있든 같은
# 결과를 내야 합니다.
remote_command="cd /home/ubuntu/heymoa-agent \
&& git fetch --prune origin ${BRANCH} \
&& git checkout -f ${BRANCH} \
&& git reset --hard origin/${BRANCH} \
&& git clean -fd \
&& ./deploy/deploy.sh"

invocation() {
    aws ssm get-command-invocation \
        --region "${REGION}" --command-id "$1" --instance-id "${INSTANCE_ID}" \
        --query "$2" --output text 2>/dev/null
}

echo "== ${BRANCH}를 ${INSTANCE_ID}에 올립니다"
command_id="$(
    aws ssm send-command \
        --region "${REGION}" \
        --instance-ids "${INSTANCE_ID}" \
        --document-name AWS-RunShellScript \
        --comment "deploy ${BRANCH}" \
        --timeout-seconds 1200 \
        --parameters "commands=[\"runuser -l ubuntu -c \\\"${remote_command}\\\"\"]" \
        --query Command.CommandId --output text
)"
echo "   CommandId: ${command_id}"

status=Pending
for _ in $(seq 1 "${POLL_TRIES}"); do
    status="$(invocation "${command_id}" Status || echo Pending)"
    case "${status}" in
        Success | Failed | Cancelled | TimedOut) break ;;
    esac
    sleep "${POLL_SECONDS}"
done

echo "== stdout"
invocation "${command_id}" StandardOutputContent || true

if [ "${status}" != "Success" ]; then
    echo "== stderr" >&2
    invocation "${command_id}" StandardErrorContent >&2 || true
    echo "배포가 실패했습니다: ${status}" >&2
    exit 1
fi

echo "배포 완료"
