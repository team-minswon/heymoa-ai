# 운영 배포

`dev`에 push하면 CD가 EC2에서 `deploy.sh`를 돌린다. 여기 적는 것은 CD가 못 하는 최초 준비와
사람이 손댈 때 쓰는 명령이다. 왜 이런 구조인지는
[spec](../docs/issues/APP-192-prod-deployment/spec.md)에 있다.

리소스 ID와 네트워크는 Linear 「AWS (아키텍처 / 비용 / 성능 / 권한)」 문서가 갖는다.

## 최초 한 번

EC2에 리포가 없으면 CD가 돌 자리가 없다. private 리포라 clone에 인증이 필요한데, 이
한 번만 사람이 한다.

```bash
aws ssm start-session --profile swn --target i-08691b15dcf1359d5
```

붙은 뒤 deploy key를 만들어 GitHub에 등록한다.

```bash
sudo -u ubuntu ssh-keygen -t ed25519 -N '' -f /home/ubuntu/.ssh/id_ed25519
sudo cat /home/ubuntu/.ssh/id_ed25519.pub
```

출력된 공개키를 GitHub의 `team-minswon/heymoa-ai` → Settings → Deploy keys에 붙인다.
쓰기 권한은 주지 않는다. 그다음 clone한다.

```bash
sudo -u ubuntu bash -lc '
  ssh-keyscan github.com >> ~/.ssh/known_hosts
  git clone git@github.com:team-minswon/heymoa-ai.git ~/heymoa-agent
'
```

DB도 한 번 만들어야 한다. 마스터 자격증명은 EC2가 IAM 역할로 읽는다.

```bash
H=heymoa-postgres.cb8mcs8m8yru.ap-northeast-2.rds.amazonaws.com
S=$(aws secretsmanager get-secret-value --region ap-northeast-2 \
      --secret-id 'rds!db-6e699368-28b6-44df-a65c-203c66dc1d32' \
      --query SecretString --output text)
export PGPASSWORD=$(echo "$S" | jq -r .password)
U=$(echo "$S" | jq -r .username); S=
p() { sudo docker run --rm -e PGPASSWORD="$PGPASSWORD" postgres:18-alpine \
        psql -h "$H" -U "$U" -d "$1" "${@:2}"; }
p postgres -c "CREATE DATABASE heymoa_ai"
p heymoa_ai -c "CREATE EXTENSION IF NOT EXISTS vector"
unset PGPASSWORD
```

`CREATE EXTENSION`을 여기서 미리 하는 이유는 그것만 `rds_superuser` 권한을 요구하기
때문이다. alembic의 `0001`은 `IF NOT EXISTS`라 그냥 통과한다.

## 배포

CD가 자동으로 한다. `dev`에 push하면 `cd.yml`이 `deploy/send.sh`를 부른다.

**GitHub Actions가 안 뜰 때는 손으로 같은 것을 보낸다.** `send.sh`가 SSM 명령을 보내고
끝날 때까지 기다린다 — CD와 같은 파일이라 둘이 갈라지지 않는다. 자격증명만 먼저 얻는다.

```bash
aws login            # 또는 AWS_PROFILE=...
./deploy/send.sh
```

박스에 직접 들어가 있다면 스크립트를 바로 돌려도 된다. 이때는 `send.sh`가 하는 git 갱신을
사람이 해야 한다.

```bash
sudo -u ubuntu bash -lc 'cd ~/heymoa-agent && git pull && ./deploy/deploy.sh'
```

`deploy.sh`는 받기·빌드·마이그레이션·교체·헬스체크를 순서대로 한다. 빌드가 실패하면
거기서 멈추고 기존 컨테이너는 계속 돈다.

**교체한 뒤 헬스체크가 60초 안에 통과하지 못하면 이전 이미지로 되돌린다.** 되돌리기 위해
빌드 **전에** 현재 `heymoa-ai:local`의 이미지 ID를 잡아둔다 — 빌드가 같은 태그를 덮어써서
그 뒤에는 이전 이미지를 가리킬 이름이 없다.

| 상황 | 결과 |
|---|---|
| 헬스체크 통과 | 배포 성공 |
| 실패 + 이전 이미지 있음 | 되돌리고 **exit 1**. 서비스는 이전 버전으로 산다 |
| 실패 + 첫 배포 | 그대로 두고 exit 1. 원래 뜬 것이 없어 끊긴 트래픽도 없다 |
| 되돌린 뒤에도 실패 | 앱 밖(DB·시크릿·네트워크) 문제다. 사람이 봐야 한다 |

**되돌아가는 것은 앱뿐이다.** 마이그레이션은 적용된 채로 남는다 — 자동 downgrade는 데이터를
지울 수 있어 사람이 판단한다. 우리 마이그레이션은 추가가 대부분이라 이전 앱이 새 스키마
위에서 대체로 돈다. **파괴적 마이그레이션(컬럼 삭제·타입 변경)은 이 전제를 깨므로 앱 배포와
분리해 두 번에 나눠 올린다.**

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

`heymoa/ai/prod`에 JSON 하나로 있다. 앱이 **기동할 때마다** 읽으므로 값을 바꾼 뒤에는
재시작만 하면 된다.

```bash
docker restart heymoa-ai
```

⚠️ **`GRAFANA_CLOUD_OTLP_TOKEN`만 예외다. 재시작으로는 안 바뀐다.** 이 값은 앱이 아니라
`deploy.sh`가 읽어 컨테이너 환경변수로 넣으므로, `docker restart`는 기존 컨테이너의 낡은
값을 그대로 들고 다시 뜬다. **OTLP가 계속 401로 실패하는데 앱은 멀쩡히 도는** 모양이 되고,
관측이 죽은 것을 관측할 방법이 없다. 이 토큰을 바꿨으면 재배포한다.

```bash
./deploy/deploy.sh
```

이렇게 갈린 이유는 `opentelemetry-instrument`가 **프로세스 시작 시점에** 그 값을 읽기
때문이다. 앱이 lifespan에서 읽는 것으로는 이미 늦다.

DB 자격증명은 여기 없다. RDS 관리형 시크릿(`rds!db-…`)이 7일마다 회전하고, 앱이 그것도
기동할 때 읽는다. 회전 뒤 DB 연결이 깨지면 같은 `docker restart` 하나로 회복된다.

**`LANGFUSE_BASE_URL`은 비밀이 아니지만 여기 둔다.** 설정 소스 순서가
`환경변수 → Secrets Manager`(`config.py`)라 compose에 같은 키를 넣으면 시크릿을 조용히
덮는다. 그러면 시크릿에서 리전을 바꿔도 안 먹고, `docker restart` 하나로 끝날 일이
재배포가 된다. 한 값은 한 곳에만 둔다. compose에 넣으려다 되돌린 적이 있다 (APP-250).

## 상태

```bash
docker ps --filter name=heymoa-ai
docker logs --tail 200 -f heymoa-ai
curl --fail http://127.0.0.1:8000/health
```

Session Manager로 붙으면 `ssm-user`이고, 이 계정은 docker 그룹에 있어 위 명령이 `sudo` 없이
된다. 소스는 `/home/ubuntu/heymoa-agent`에 있고 `ssm-user`는 들어갈 수 없다 — 배포가 CD로
도니 소스를 직접 볼 일은 없다.

## 로그

CloudWatch 로그 그룹 **`/heymoa/app`**, 스트림 **`heymoa-ai`**로 나간다. heymoa-server가
쓰는 그룹을 같이 쓰고 스트림 이름으로 갈린다. 보관은 30일이다.

`docker logs`도 그대로 된다 — Docker의 dual logging이 원격 전송과 로컬 조회를 같이 유지한다.

**전달은 non-blocking이다.** CloudWatch가 느려져도 앱이 멈추지 않는 대신, 버퍼(4MB)가 차면
로그를 버린다. 관측이 관측 대상을 죽이지 않게 한 대가다.

**인스턴스가 둘 이상이 되면** 두 컨테이너가 같은 스트림에 써서 섞인다. 그때는
`awslogs-stream`에 인스턴스 ID를 붙인다.

heymoa-server에서 닿는지 보려면 heymoa-app EC2에서 확인한다.

```bash
curl --fail http://10.30.16.181:8000/health
```

## 막혔을 때

| 증상 | 볼 곳 |
|---|---|
| `AccessDeniedException` | EC2 IAM 역할 `heymoa-ai-ec2-role`의 시크릿 두 개 읽기 권한 |
| DB 인증 실패 | 회전 직후일 수 있다. `docker restart` 먼저 |
| server가 못 붙음 | `heymoa-ai-sg`의 8000 인바운드, compose의 `0.0.0.0` 바인딩 |
| CD가 SSM에서 멈춤 | SSM Agent가 Online인지. `aws ssm describe-instance-information` |
| 빌드 중 OOM | swap이 붙어 있는지. `free -m` |
