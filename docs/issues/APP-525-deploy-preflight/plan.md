# APP-525 배포 사전 검사

spec: docs `docs/app-525/deploy-preflight @ a7b5353` (`projects/_미분류/APP-525/spec.md`).

```mermaid
flowchart LR
  A[필수 표식 8 필드] --> B[missing_in_prod] --> C[scripts.check_settings] --> D[deploy.yml 마이그레이션 앞 run_once] --> E[문서]
```

| 단계 | 자리 |
|---|---|
| 표식 `REQUIRED_IN_PROD` 와 판정 `missing_in_prod` | `infrastructure/config/settings.py` |
| 진입점 | `scripts/check_settings.py` (`register_prompts` 옆) |
| 배포 순서 | `.github/workflows/deploy.yml`, `deploy/README.md` |
| 문서 | `gates.md` ⑥, 07-26 ADR superseded, `.env.example` 머리 |

**이 PR 에서 뺀 것: 자동 배포(`workflow_call`).** spec 은 같은 이슈에 묶었으나, 09-29 사용자가
운영 배포를 막으라고 지시한 뒤라 사람 게이트를 없애는 변경은 확인을 받고 붙인다. 검사가 먼저
들어가므로 spec 이 걱정한 "검사 없는 자동 배포" 창은 생기지 않는다.
