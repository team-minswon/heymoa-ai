# 회의 뒤 분석 RELATIONS 구조 — 구현 순서

- 이슈: [APP-856](https://linear.app/minswon/issue/APP-856)
- spec: docs `origin/docs/app-856/relations-structure:projects/PRO-48-명제-관계-온톨로지-재정립/spec/APP-856/spec.md` @ `b0c8b58`
- 프로젝트 브랜치: 없음. `dev`로 바로 올린다
- APP 브랜치: `feat/app-856/relations-structure` ← `dev`
- 병합: APP → `dev`, PR 하나를 squash. 검사 넷·짝 검사·피어 리뷰 뒤
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. 서버 호출·callback 모양은 그대로다. 명제 id 대응은 `_ProposalReferenceBody`·`ProposalHeadBody`로 확인했다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | RELATIONS 구간 시간은 운영 Loki 로그다. 캐시 데우기를 뺀 근거(65.8% 동일)는 2026-08-31 게이트웨이 실측이다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | `measure_eligible` 호출자는 `ProjectCandidates` 하나(채팅은 `measure_axes`). `MeetingGeneration(…)`·`from_policy` 호출자는 container `analysis_lanes.py`, `benchmarks/meeting/run.py`·`benchmarks/project/run.py`, 테스트 다섯(`test_generation.py`·`test_evaluation_rubric.py`·`test_generation_boundary.py`·`test_meeting_execution.py`·`test_meeting_source_binding.py`). 마이그레이션 없음 |
| 되돌리기 | 복구 비용은 얼마인가 | 데이터를 쓰지 않는다. 단계마다 revert, 배포 뒤에는 이전 이미지 |
| 사람에게 물은 것 | spec의 열린 질문에 답이 났나 | 앞 52초의 정체는 배포 뒤 단계 로그로 본다. 범위 결정(세 항목, 캐시 데우기 제외)은 근거와 함께 이슈에 남겼다 |

## 건드리는 것

| 파일 | 지금 | 바뀐 뒤 |
|---|---|---|
| `application/interfaces/project_knowledge_index.py` | `measure_eligible(project_id, queries: tuple[str, ...], floor)` | `measure_eligible(project_id, proposals: tuple[MeetingProposal, ...], floor)` |
| `infrastructure/persistence/search/project_knowledge_index.py` | 질의 문장을 모두 임베딩 | `candidate_index`에서 id·revision·문장이 같은 임베딩을 읽고 없는 것만 산다 |
| `infrastructure/observability/project_knowledge_index.py` | 감싸개 | 인자 모양만 바뀐다 |
| `application/services/project_candidates.py` | 문장 튜플을 넘김 | 명제를 넘김 |
| `application/dto/meeting_analysis/relations_drafts.py` | (신규) | `RelationsDrafts`를 서비스에서 옮긴다(port가 서비스를 import하지 않게) |
| `application/interfaces/meeting_analysis.py` | `RelationRefiner` 등 | `RelationsDraftsGenerator.generate_drafts(job)` port |
| `application/services/meeting_relations_generation.py` | 세 단계를 차례로 `await` | 차례 실행 함수를 지우고 갈래 둘(`generate_assignment_drafts`·`generate_project_drafts`, 선택 실패 격리 포함)을 공개 |
| `infrastructure/agent/analysis/relations_drafts_graph.py` | (신규) | `LangGraphRelationsDrafts`. START에서 세 갈래로 갈라 합치고, 갈래 시간을 관측 콜백으로 넘긴다 |
| `application/services/meeting_generation.py` | `projects`·`refiner`·`assignment_window` | `relations: RelationsDraftsGenerator` |
| `infrastructure/container/analysis_lanes.py`·벤치마크 둘 | 셋을 꽂음 | `LangGraphRelationsDrafts`를 꽂음 |
| `infrastructure/agent/analysis/relation_refinement_graph.py` | 노드 넷, 시간 없음 | 노드 시간을 모아 끝에 관측 콜백으로 넘긴다 |
| `infrastructure/observability/meeting_analysis.py` | 영역·안건·다듬기 로그 | 두 그래프의 단계 시간 한 줄씩 |

## 테스트

| # | 막는 것 | 자리 | 판정 |
|---|---|---|---|
| T1 | 저장 임베딩을 잘못 쓰거나 안 쓰는 것 | 통합 `test_project_knowledge_index.py` | 저장본 맞음 / revision 다름 / 문장 다름 / 임베딩 빔 → 임베딩 대역 호출 3개. 축 값은 모두 새로 산 경우와 같다 |
| T2 | 세 갈래가 사실은 차례로 도는 것 | 단위 `tests/unit/infrastructure/agent/meeting_analysis/` | 세 대역이 셋 다 시작할 때까지 서로 기다린다. 차례로 돌면 시간 초과 |
| T3 | 선택 갈래 실패가 관계를 날리는 것 | 같은 자리 | 담당 실패·후보 모으기 실패 각각에서 관계 결과가 남는다 |
| T4 | 단계 로그 형식 | 단위 observability | 두 줄의 형식·단계 이름, 회의마다 한 번 |

## 순서

```mermaid
flowchart LR
    S1[1 임베딩 재사용] --> G[마지막 관문]
    S2[2 세 갈래 병렬 그래프] --> S3[3 단계 시간 로그]
    S3 --> G
```

### 1. 명제 임베딩 재사용
- 바꾸는 것: port 인자, Pg 어댑터, 감싸개, `ProjectCandidates`, 대역.
- 검증: T1, `uv run pytest tests/unit/application/meeting_analysis/test_project_candidates.py -m "not eval"`, 통합(`TEST_DATABASE_URL`).

### 2. 세 갈래 병렬 그래프
- 바꾸는 것: dto 이동, port, 갈래 함수 공개, 그래프, `MeetingGeneration`, container, 벤치마크 둘, 테스트 다섯. `test_generation.py`의 선택 실패 테스트는 T3로 옮긴다.
- 검증: T2·T3, 단위 전체, `lint-imports`.

### 3. 단계 시간 로그
- 바꾸는 것: 두 그래프의 시간 수집과 observer.
- 검증: T4.

## 마지막 관문

- 검사 넷 전체(`TEST_DATABASE_URL`로 통합 포함)와 `uv run ruff format --check .`
- `uv run pytest -m "pair and not eval"` — 이 브랜치로 `heymoa-ai:local`을 다시 빌드한 뒤

## 안 하는 것

- 팬아웃 캐시 데우기, 다듬기 호출 변경, 앞 52초의 원인 수정(spec 범위 밖).
