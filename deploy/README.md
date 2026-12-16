# 운영 배포 — 홈서버

**이미지는 자동, 배포는 사람이 한다.**

- `image.yml` — `dev`·`main` push 마다 x86_64 이미지를 `ghcr.io/team-minswon/heymoa-ai:<커밋 SHA>` 에 올린다. 배포는 안 한다
- 배포 — 홈서버의 `~/Workspace/HeyMoa` 에서 한다. 구성은 그 폴더의 `compose.yml`, 설정은 `env/` 가 정본이다

이미지 저장소는 비공개라 홈서버에서 `docker login ghcr.io` 를 한 번 해 두어야 한다.

```bash
cd ~/Workspace/HeyMoa
export AI_IMAGE=ghcr.io/team-minswon/heymoa-ai:<커밋 SHA>
docker pull "$AI_IMAGE"
docker compose run --rm --no-deps ai python -m scripts.check_settings   # 빠진 키가 있으면 이름을 찍고 멈춘다
docker compose run --rm --no-deps ai-migrate
docker compose run --rm --no-deps ai-prompts
docker compose up -d --no-deps --wait ai
```

앞 단계가 실패하면 뒤를 돌리지 않는다. 끝나면 `.env` 의 `AI_IMAGE` 도 같은 값으로 바꾼다. 되돌리기는 옛 이미지로 같은
순서를 밟는다. 옛 이미지가 DB 의 새 revision 을 몰라 마이그레이션이 실패하면 그 단계만 건너뛴다. 마이그레이션은
되돌아가지 않으므로, 파괴적 마이그레이션은 앱 배포와 분리해 두 번에 올린다.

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

## 설정

**어느 키가 꼭 있어야 하는지는 코드가 정본이다** — `settings.py` 의 `REQUIRED_IN_PROD` 표식. 값은 홈서버의 `env/ai.env`,
`env/ai.otel.env`, `env/ai.secrets.env` 에 있다. 바꾼 뒤에는 컨테이너를 다시 만들어야 반영된다.

`ai` 서비스의 `stop_grace_period` 는 120초여야 한다. 도는 채팅 턴을 마칠 시간이고, 짧으면 교체할 때 답변이 끊긴다.

## 상태

```bash
docker compose ps ai
docker logs --since 10m -f heymoa-ai-1
```
