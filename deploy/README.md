# 운영 배포 — ECS Fargate (APP-552)

`dev`에 push하면 `cd.yml`이 ARM64 이미지를 ECR `heymoa-ai`에 올리고, 태스크 정의 새 리비전을 등록하고,
마이그레이션을 일회성 태스크로 돌린 뒤, 서비스 `heymoa/heymoa-ai`를 갱신하고, 프롬프트를 등록한다.
왜 이 구조인지는 docs repo `projects/PRO-43-서버-이중화/spec/APP-552/spec.md`에 있다.

| 무엇 | 값 |
|---|---|
| 클러스터 · 서비스 | `heymoa` · `heymoa-ai` (Fargate, 한 대, ARM64, 1 vCPU · 4 GiB) |
| 태스크 정의 | [`ecs/task-definition.json`](ecs/task-definition.json) — **환경변수·시크릿·헬스체크의 정본.** `IMAGE_PLACEHOLDER`를 CD가 채운다 |
| 이름 | ECS Service Connect. server는 `http://heymoa-ai:8000`으로 부른다 (네임스페이스 `heymoa`) |
| 네트워크 | server와 같은 공용 서브넷·공용 IP(NAT 없음)·같은 SG `heymoa-ecs-task-sg`. Valkey·RDS 인바운드가 이 SG를 허용한다 |
| 롤 | 실행 `heymoa-ecs-execution-role`(시크릿 주입) · 태스크 `heymoa-ai-task-role`(앱이 기동 때 시크릿을 스스로 읽는다) · 배포 `heymoa-ai-deploy-role`(GitHub OIDC) |
| 로그 | CloudWatch `/ecs/heymoa-ai`, 14일. Service Connect 프록시는 `service-connect/` 접두어 |
| 종료 | `stopTimeout 120`. 도는 턴을 마칠 시간이다 (PRO-44) |

## 시크릿

앱은 지금처럼 **기동할 때** `heymoa/ai/prod`와 `rds!db-…`를 읽는다. 값을 바꾼 뒤에는 태스크를 새로 띄우면 된다.

```bash
aws ecs update-service --cluster heymoa --service heymoa-ai --force-new-deployment
```

프로세스 시작 **전에** 필요한 둘만 ECS가 환경변수로 주입한다 — 태스크 정의의 `secrets`.

| 환경변수 | 어디서 | 왜 주입인가 |
|---|---|---|
| `OTEL_EXPORTER_OTLP_HEADERS` | `heymoa/ai/prod`의 같은 이름 키 (`Authorization=Basic …`) | `opentelemetry-instrument`가 시작 시점에 읽는다. `GRAFANA_CLOUD_OTLP_TOKEN` 키는 EC2 `deploy.sh`가 쓰던 것이고 값이 같다 |
| `VALKEY_PASSWORD` | `heymoa/valkey/auth` 통째 | Valkey 클라이언트가 설정에서 읽는다 (PRO-44) |

## 손으로 할 때

CD와 같은 순서를 같은 명령으로 한다. 자격증명을 먼저 얻는다 (`AWS_PROFILE=heymoa`).

```bash
# 이미지 (로컬 ARM64에서)
SHA=$(git rev-parse HEAD); REG=110080810555.dkr.ecr.ap-northeast-2.amazonaws.com
aws ecr get-login-password | docker login --username AWS --password-stdin $REG
docker buildx build --platform linux/arm64 --provenance=false -f infra/Dockerfile -t $REG/heymoa-ai:$SHA --push .

# 리비전
sed "s|IMAGE_PLACEHOLDER|$REG/heymoa-ai:$SHA|" deploy/ecs/task-definition.json > /tmp/td.json
aws ecs register-task-definition --cli-input-json file:///tmp/td.json --query 'taskDefinition.revision'

# 마이그레이션 (일회성 태스크. cd.yml의 run_once와 같다)
aws ecs run-task --cluster heymoa --launch-type FARGATE --task-definition heymoa-ai:<rev> \
  --network-configuration 'awsvpcConfiguration={subnets=[subnet-0b7a79a21fbaf14df,subnet-0677c2d75152dc14a],securityGroups=[sg-089179d9e8038f959],assignPublicIp=ENABLED}' \
  --overrides '{"containerOverrides":[{"name":"heymoa-ai","command":["alembic","upgrade","head"]}]}'

# 교체
aws ecs update-service --cluster heymoa --service heymoa-ai --task-definition heymoa-ai:<rev>
```

되돌리기는 이전 리비전으로 `update-service`. 서킷 브레이커가 새 태스크가 못 뜨면 스스로 되돌린다.
**되돌아가는 것은 앱뿐이다.** 마이그레이션은 적용된 채로 남는다 — 파괴적 마이그레이션은 앱 배포와 분리해 두 번에 올린다.

## 상태

```bash
aws ecs describe-services --cluster heymoa --services heymoa-ai --query 'services[0].deployments[0].[rolloutState,rolloutStateReason]'
aws logs tail /ecs/heymoa-ai --since 10m --follow
```

## 막혔을 때

| 증상 | 볼 곳 |
|---|---|
| 태스크가 `STOPPED` | `describe-tasks`의 `stoppedReason`. 시크릿 주입 실패면 실행 롤의 `heymoa-ecs-secrets-read` |
| `AccessDeniedException` 로그 | 태스크 롤 `heymoa-ai-task-role`의 시크릿 읽기 |
| server가 `heymoa-ai`를 못 푼다 | server 서비스의 Service Connect가 켜져 있나, 같은 네임스페이스인가. 태스크 SG의 8000 자기 참조 인바운드 |
| Valkey 연결 거부 | `heymoa-valkey-sg`의 6379 인바운드에 `heymoa-ecs-task-sg` |
| `exec format error` | x86에서 구운 이미지다. ARM64 러너/`--platform linux/arm64` |

## EC2 시절 파일

`compose.yml` · `deploy.sh` · `send.sh`는 EC2 `i-08691b15dcf1359d5`의 것이다. 전환이 확인되면 인스턴스를 종료하면서 같이 지운다.
그 전까지는 되돌릴 자리로 남겨 둔다 — server 시크릿 `ANALYSIS_AI_BASE_URL`을 사설 IP로 되돌리고 인스턴스를 켜면 옛 경로가 산다.
