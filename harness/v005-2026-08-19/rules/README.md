# rules — 무엇을 언제 읽나

구현 원칙을 주제별 문서로 나눈 색인입니다. `../heymoa-server` 하네스의 rules
구조와 같은 방식입니다.

**결정 전** — 무엇을 만들지 정하는 단계:

| 하려는 일 | 먼저 읽는 것 |
|---|---|
| 아직 무엇을 만들지 흐릿하다 | [`brainstorming.md`](brainstorming.md) |
| 사용자 요구의 전제가 흐릿하다 | [`grill-me.md`](grill-me.md) |
| plan.md 를 쓰거나 검토한다 | [`writing-a-plan.md`](writing-a-plan.md) |
| 결정을 기록하려 한다 | [`writing-an-adr.md`](writing-an-adr.md) |

**구현 중** — 코드를 쓰는 단계:

| 하려는 일 | 먼저 읽는 것 |
|---|---|
| 코드를 쓴다 · 배치를 정한다 | [`writing-code.md`](writing-code.md) |
| 의존을 만들고 잇는다 | [`di.md`](di.md) |
| LangGraph 로 그래프·노드를 만진다 | [`langgraph.md`](langgraph.md) |
| `/internal` API 를 만들거나 고친다 | [`api.md`](api.md) |
| server 와 주고받는 스키마·오류를 다룬다 | [`contracts.md`](contracts.md) |
| ai 쪽 DB 에 저장·질의·인덱스·임베딩을 넣는다 | [`persistence.md`](persistence.md) |
| async 루프·워커·취소를 다룬다 | [`concurrency.md`](concurrency.md) |
| 자격 증명·워크스페이스 경계를 지난다 | [`security.md`](security.md) |

**구현 후** — PR 을 열기 전에 훑는 것:

| 하려는 일 | 먼저 읽는 것 |
|---|---|
| diff 에서 slop 을 걷어낸다 | [`ai-slop.md`](ai-slop.md) |
| 관측·메트릭이 따라왔는지 본다 | [`observability.md`](observability.md) |
| 테스트를 쓰거나 돌린다 | [`testing.md`](testing.md) |

**언제나**:

| 하려는 일 | 먼저 읽는 것 |
|---|---|
| 직군이 무엇을 받고 내는지 본다 | [`dividing-the-work.md`](dividing-the-work.md) |
| 문서를 어디에 쓸지 정한다 | [`docs-layout.md`](docs-layout.md) |
| 그림과 표를 고른다 | [`visualize.md`](visualize.md) |

이 하네스에서는 계측하지 않습니다. `heymoa-harness` 플러그인의 `transition.sh` 가
`measurements.tsv`에 기록합니다. 레포 하네스에 계측 코드를 다시 들이지 않습니다.

하네스 수정과 실험 실행은 Linear 이슈 없이 바로 합니다 (정본: CLAUDE.md). 관문은 `harness/` 를
건드린 PR diff 를 사람이 보는 것이고, **리뷰가 본 SHA 와 병합되는 SHA 가 같아야**
합니다. 리뷰 뒤에 커밋이 더 얹혔으면 변경된 HEAD는 다시 검토해야 합니다
(v005 회차에서 실제로 난 사고입니다).
