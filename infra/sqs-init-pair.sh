#!/bin/sh
# ministack 에 짝의 큐를 만듭니다. server 가 `queue-not-found-strategy: FAIL` 이라 앱은 안 만들고,
# 없으면 발행이 기동 뒤 첫 전송에서 터집니다. heymoa-lab 의 aws-init.sh 와 같은 방식입니다.
# 이미지의 aws 는 v1 이라 `--no-cli-pager` 를 쓰지 않습니다.
set -eu
EP="http://ministack:4566"
q() { aws --endpoint-url "$EP" --region "$AWS_REGION" sqs "$@"; }

# server 가 보내기만 하는 큐입니다. 짝에는 받는 쪽이 없어 DLQ 를 두지 않습니다.
for name in heymoa-outbound heymoa-media heymoa-ai; do
  q create-queue --queue-name "$name" >/dev/null
done

# 운영 heymoa-meeting-analysis·heymoa-project-analysis 와 같은 값 — 소비자 visibility 120초,
# maxReceiveCount 20(APP-756, APP-786).
for name in heymoa-meeting-analysis heymoa-project-analysis; do
  q create-queue --queue-name "$name-dlq" >/dev/null
  arn=$(q get-queue-attributes --queue-url "$EP/000000000000/$name-dlq" \
        --attribute-names QueueArn --query 'Attributes.QueueArn' --output text)
  q create-queue --queue-name "$name" --attributes \
    "{\"RedrivePolicy\":\"{\\\"deadLetterTargetArn\\\":\\\"$arn\\\",\\\"maxReceiveCount\\\":\\\"20\\\"}\",\"VisibilityTimeout\":\"120\"}" >/dev/null
done
echo "큐 준비됨"
