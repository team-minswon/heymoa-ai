# 운영 배포 — ECS Fargate (APP-552)

heymoa-server 와 같은 모양이다. **이미지는 자동, 배포는 사람이 누른다.**

- `image.yml` — `dev`·`main` push 마다 ARM64 이미지를 ECR `heymoa-ai:<sha>` 에 올린다. 배포는 안 한다
- `deploy.yml` — Actions 에서 **Deploy** 를 열어 커밋 SHA 40자를 넣고 실행한다. 태스크 정의 새 리비전 등록 →
  마이그레이션 일회성 태스크 → 서비스 `heymoa/heymoa-ai` 갱신 → 프롬프트 등록. 되돌리기도 같은 칸에 옛 SHA

왜 이 구조인지는 docs repo `projects/PRO-43-서버-이중화/spec/APP-552/spec.md` 에 있다.

| 무엇 | 값 |
|---|---|
| 클러스터 · 서비스 | `heymoa` · `heymoa-ai` (Fargate, 한 대, ARM64, 1 vCPU · 4 GiB) |
| 태스크 정의 | [`ecs/task-definition.json`](ecs/task-definition.json) — **환경변수·시크릿·헬스체크의 정본.** `IMAGE_PLACEHOLDER`를 CD가 채운다 |
| 이름 | ECS Service Connect. server는 `http://heymoa-ai:8000`으로 부른다 (네임스페이스 `heymoa`) |
| 네트워크 | server와 같은 공용 서브넷·공용 IP(NAT 없음)·같은 SG `heymoa-ecs-task-sg`. Valkey·RDS 인바운드가 이 SG를 허용한다 |
| 롤 | 실행 `heymoa-ecs-execution-role`(시크릿 주입) · 태스크 `heymoa-ai-task-role`(앱이 기동 때 시크릿을 스스로 읽는다) · 배포 `heymoa-ai-deploy-role`(GitHub OIDC) |
| 로그 | CloudWatch `/ecs/heymoa-ai`, 14일. Service Connect 프록시는 `service-connect/` 접두어 |
| 종료 | `stopTimeout 120`. 도는 턴을 마칠 시간이다 (PRO-44) |

### 되돌린 앱과의 호환

새 앱이 안 읽게 된 칸을 지우기 전 한 배포 동안, 되돌린 옛 앱이 그 칸을 읽는다. 어디까지
맞춰 줄지는 이렇게 가른다.

| 칸의 성질 | 새 앱이 | 예 |
|---|---|---|
| 틀어지면 **영구히** 남는 것 — 상태, revision, 표식, 어느 모델로 만들었나 | 실제 값으로 같이 쓴다 | `candidate_index.revision`·`status`, `metadata.embedding_abandoned`, `embedding_model` |
| 삽입 자리에서 값을 이미 쥐고 있어 같이 쓰는 비용이 없는 것 | 같이 쓴다 | `transcript_units.segment_ids`, `metadata.start_ms` |
| 다음 피드 페이지나 재색인이 **스스로 채우는** 파생 값 | 안 쓴다. 옛 앱의 유지 코드를 한 배포용으로 되살리지 않는다 | `candidate_index.evidence`·`evidence_sequences` |

셋째 줄의 대가는 **배포가 실패한 순간 진행 중이던 회의**에 갇힌다. 되돌린 옛 앱은 그 사이
받은 근거로 순위를 못 매겨 그 후보가 다음 revision 까지 선별에서 밀릴 수 있다. 데이터
손실은 아니고 다음 revision 이 채운다. 이 표를 넘는 호환 요구는 리뷰에서 반려한다.

## 시크릿

앱은 지금처럼 **기동할 때** `heymoa/ai/prod`와 `rds!db-…`를 읽는다. 값을 바꾼 뒤에는 태스크를 새로 띄우면 된다.

```bash
aws ecs update-service --cluster heymoa --service heymoa-ai --force-new-deployment
```

프로세스 시작 **전에** 필요한 둘만 ECS가 환경변수로 주입한다 — 태스크 정의의 `secrets`.

| 환경변수 | 어디서 | 왜 주입인가 |
|---|---|---|
| `OTEL_EXPORTER_OTLP_HEADERS` | `heymoa/ai/prod`의 같은 이름 키 (`Authorization=Basic …`) | `opentelemetry-instrument`가 시작 시점에 읽는다. 옛 `GRAFANA_CLOUD_OTLP_TOKEN` 키는 EC2 `deploy.sh` 몫이었고 그 스크립트와 함께 쓰임이 사라져 **2026-09-04 에 시크릿에서 지웠다** |
| `VALKEY_PASSWORD` | `heymoa/valkey/auth` 통째 | Valkey 클라이언트가 설정에서 읽는다 (PRO-44) |

**어느 키가 꼭 있어야 하는지는 코드가 정본이다** — `settings.py` 의 `REQUIRED_IN_PROD` 표식. 배포가 마이그레이션 앞에서 `scripts.check_settings` 로 보고, 빠지면 키 이름을 찍고 멈춘다 (APP-525).

## 손으로 할 때 (Actions 가 안 뜰 때)

`deploy.yml` 과 같은 순서를 같은 명령으로 한다. 자격증명을 먼저 얻는다 (`AWS_PROFILE=heymoa`).

```bash
# 이미지 (로컬 ARM64에서)
SHA=$(git rev-parse HEAD); REG=110080810555.dkr.ecr.ap-northeast-2.amazonaws.com
aws ecr get-login-password | docker login --username AWS --password-stdin $REG
docker buildx build --platform linux/arm64 --provenance=false -f infra/Dockerfile -t $REG/heymoa-ai:$SHA --push .

# 리비전
sed "s|IMAGE_PLACEHOLDER|$REG/heymoa-ai:$SHA|" deploy/ecs/task-definition.json > /tmp/td.json
aws ecs register-task-definition --cli-input-json file:///tmp/td.json --query 'taskDefinition.revision'

# 일회성 태스크 (deploy.yml 의 run_once 와 같다). run-task 는 기다리지 않으므로 끝날 때까지 보고 종료 코드를 확인한다
run_once() {
  t=$(aws ecs run-task --cluster heymoa --launch-type FARGATE --task-definition heymoa-ai:<rev> \
    --network-configuration 'awsvpcConfiguration={subnets=[subnet-0b7a79a21fbaf14df,subnet-0677c2d75152dc14a],securityGroups=[sg-089179d9e8038f959],assignPublicIp=ENABLED}' \
    --overrides "{\"containerOverrides\":[{\"name\":\"heymoa-ai\",\"command\":$1}]}" --query 'tasks[0].taskArn' --output text)
  aws ecs wait tasks-stopped --cluster heymoa --tasks "$t"
  echo "출력: CloudWatch /ecs/heymoa-ai · ecs/heymoa-ai/${t##*/}"   # 수집이 늦어 아래가 비면 여기를 본다
  aws logs get-log-events --log-group-name /ecs/heymoa-ai --log-stream-name "ecs/heymoa-ai/${t##*/}" --query 'events[].message' --output text
  [ "$(aws ecs describe-tasks --cluster heymoa --tasks "$t" --query 'tasks[0].containers[0].exitCode' --output text)" = 0 ]
}
# 검사 → 마이그레이션 → 교체. 앞이 실패하면 뒤는 안 돈다. 빠진 키를 채우고 다시
run_once '["python","-m","scripts.check_settings"]' \
  && run_once '["alembic","upgrade","head"]' \
  && aws ecs update-service --cluster heymoa --service heymoa-ai --task-definition heymoa-ai:<rev>
```

되돌리기는 이전 리비전으로 `update-service`. 서킷 브레이커가 새 태스크가 못 뜨면 스스로 되돌린다.
EC2 경로는 없다 — 인스턴스·`heymoa-ai-sg`·`heymoa-ai-ec2-role` 을 2026-09-03 에 지웠다.
**되돌아가는 것은 앱뿐이다.** 마이그레이션은 적용된 채로 남는다 — 파괴적 마이그레이션은 앱 배포와 분리해 두 번에 올린다.

## 상태

```bash
aws ecs describe-services --cluster heymoa --services heymoa-ai --query 'services[0].deployments[0].[rolloutState,rolloutStateReason]'
aws logs tail /ecs/heymoa-ai --since 10m --follow
```

## 막혔을 때

| 증상 | 볼 곳 |
|---|---|
| 배포가 `Check required settings` 에서 멈춤 | 그 단계 로그에 빠진 키 이름이 있다. `heymoa/ai/prod` 에 채우고 다시 누른다 |
| 서킷 브레이커가 켜져 있나 | `aws ecs describe-services --cluster heymoa --services heymoa-ai --query 'services[0].deploymentConfiguration.deploymentCircuitBreaker'` |
| 태스크가 `STOPPED` | `describe-tasks`의 `stoppedReason`. 시크릿 주입 실패면 실행 롤의 `heymoa-ecs-secrets-read` |
| `AccessDeniedException` 로그 | 태스크 롤 `heymoa-ai-task-role`의 시크릿 읽기 |
| server가 `heymoa-ai`를 못 푼다 | server 서비스의 Service Connect가 켜져 있나, 같은 네임스페이스인가. 태스크 SG의 8000 자기 참조 인바운드 |
| Valkey 연결 거부 | `heymoa-valkey-sg`의 6379 인바운드에 `heymoa-ecs-task-sg` |
| `exec format error` | x86에서 구운 이미지다. ARM64 러너/`--platform linux/arm64` |
