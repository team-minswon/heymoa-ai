# APP-560 교차 리뷰

PR #158 · base `pro-46/제품-AI-코드-기반-실험-체계-통합` (`ce1b1a40`) · 작성 Claude · 리뷰 Codex CLI

diff 에서 뺀 것: `datasets/cards`·`datasets/index`(변환 산출)·`docs/archive/ontology`(원본 사본)·아티팩트 HTML.

| 회차 | HEAD | 범위 | P1 | P2 | 수용 | 반려 | 남은 P1·P2 |
|---|---|---|---|---|---|---|---|
| 1 | `833b642c` | 전체 | 0 | 4 | 4 | 0 | 0 (반영 뒤) |

## 회차 1

| 지적 | 처리 |
|---|---|
| [P2][blocking] 사전 검사가 주입한 정책이 아니라 배포 정책으로 덮어쓰기를 봄 | 수용. `require_ready`·`problems_of` 가 기준 정책을 받고 실행이 주입할 정책을 넘김 |
| [P2][blocking] 카드 `fetch` 대로 시리즈 하나만 받으면 `notes` 가 아홉을 다 요구하며 멈춤 | 수용. 받아 둔 시리즈만 옮기고 하나도 없으면 멈춤 |
| [P2][local] 객체 값 안의 오타 키(`analysis.limits` 에 `retryy`)가 조용히 사라짐 | 수용. 재현함. 객체를 통째로 덮어쓰는 값을 거부 |
| [P2][local] 없는 경로로 `ami` 를 돌리면 `ami-meetings-0` 카드를 만들고 성공 | 수용. 재현함. 회의가 없으면 쓰기 전에 멈춤 |
