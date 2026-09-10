# 회의 명제 클러스터와 명제 기반 요약 영역 — 구현 순서

- 이슈: [APP-577](https://linear.app/minswon/issue/APP-577)
- spec: docs `docs/app-577/meeting-summary-region:projects/PRO-34-회의-결과-확정과-프로젝트-연결/spec/APP-577/spec.md` @ `212b28e`
- 프로젝트 브랜치: `pro-34/meeting-results-project-links` ← `dev`
- APP 브랜치: `feat/app-577/meeting-summary-region` ← `pro-34/meeting-results-project-links` (`14748935`, APP-579 포함)
- 병합: APP → PRO 는 `merge-worktree.sh` squash(PR 없음, PRO 워크트리 `.worktrees/pro-34` 안에서). PRO → `dev` 는 PR rebase. 계약 미러는 spec 브랜치에 실려 `docs/pro-34/specs` 에 먼저 land 하고(레지스트리 `contractMirrors` — 이슈와 같은 흐름), docs `main` 에는 프로젝트 마감 PR 로 간다
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | docs `origin/main @ a85a469` 의 `contracts/specs/openapi3-ai.yml` 을 읽었다. `MeetingAnalysisRegion` enum 은 RELATIONS·EVALUATION 둘, `requestedRegions` 는 접수(1156행)·callback(1533행) 모두 `maxItems: 2`, `MeetingRegionBody` 는 성공 둘 + 실패 하나의 anyOf 다. 셋 다 이 이슈가 넓히는 자리이고 기존 값은 그대로 남는다. 미러는 APP-565 가 그랬듯 spec 브랜치 `docs/app-577/meeting-summary-region` 에 실린다(`docs/pro-34/specs` 는 이미 main 보다 `requestedByUserId` 만큼 앞서 있다). `tests/unit/presentation/test_contract.py` 는 `origin/main` 을 읽으므로 `maxItems` 2→3 은 PRO → main 전까지 그 검사와 어긋난다 — 순서 1 이 대조 ref 를 환경 변수로 뺀다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 미분류 0.23(73 중 17)은 세션 scratchpad 의 `measure.py` 가 APP-579 최종 코드로 여섯 회의를 실제 게이트웨이 모델에 돌린 값이다. 회차별 0.19–0.31 이고 6/6 성공, 버린 관계 4. 회의 셋은 `tests/fixtures/meeting_analysis/smoke/` 에 굳어 있고 나머지 셋은 순서 7 에서 굳힌다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | `AnalysisRegion` 을 쓰는 src 13곳을 셌다(아래 표). 보관은 `meeting_analysis.py` 가 `row.results` 를 영역 값 키의 JSON dict 로 두므로 마이그레이션 없음. 테스트 더블은 `tests/unit/application/meeting_analysis/test_generation.py` 의 `Generator`, `tests/unit/infrastructure/agent/meeting_analysis/conftest.py`, 통합 `test_meeting_source_binding.py` 의 가짜 출력, `tests/unit/infrastructure/server/test_meeting_notifier.py`. `MeetingRun.interrupt`·`record_region`·`MeetingAnalysisResponse._regions` 가 `AnalysisRegion` 을 순회하므로 enum 에 값만 더하면 따라온다 |
| 되돌리기 | 복구 비용은 얼마인가 | 서버가 SUMMARY 를 요청하기 전엔 아무것도 나가지 않는다. 기존 두 영역의 보관 본문은 순서 6 의 바이트 고정 테스트가 지킨다. Langfuse `meeting/summary` 는 읽히지 않는 이름으로 남을 뿐. 계약 미러는 더하기만이라 되돌릴 것이 없다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 판정 셋 재료는 답이 났다. 서버 이슈 번호는 열려 있으나 이 구현을 막지 않는다(서버 없이 생성). 상한의 첫 값은 순서 2 가 yml 에 두고 순서 7 의 eval 이 조정한다 — 사용자가 "상한은 목표가 아니라 한계선" 이라 정했다. RELATIONS 동반 요청 규칙과 관계 참조(삼중항)는 오늘 spec 에 더했다(`212b28e`) |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| docs `contracts/specs/openapi3-ai.yml` | 영역 enum 둘, `requestedRegions` maxItems 2, `MeetingRegionBody` anyOf 셋 | SUMMARY 추가, maxItems 3, `MeetingSummarySucceededBody`·`MeetingSummaryBody`(clusters·headline·lead·paragraphs)와 하위 스키마 13 추가. spec 브랜치 `docs/app-577/meeting-summary-region` 에 실린다 |
| `src/heymoa/domain/value_objects/meeting_summary.py` | (신규) | 프레임워크 없이 참인 요약 규칙 — 클러스터 안 종류 순서, 관계 종류 → 골격 칸(SUPPORTS_DECISION → 결정의 insights, REPORTS_PROGRESS → 대상의 progress, BACKGROUND·RESOLVES → 이슈의 background·resolved_by), 골격 밖 인사이트·현황은 observations, 미결은 OPEN 인 질문·이슈 |
| `src/heymoa/application/dto/meeting_analysis/result.py` | `AnalysisRegion` 둘, `MeetingResult` 가 영역 둘을 순회 | `SUMMARY` 셋째 값. `MeetingResult.summary` 필드(테스트만 쓰는 값이지만 영역 순회가 있어 함께) |
| `src/heymoa/application/dto/meeting_analysis/summary.py` | (신규) | 안쪽 말의 결과 — `MeetingCluster`(ordinal·agenda·members·relations·also·signals), `ClusterSet`(clusters), `ParagraphSlots`, `SummarySentence`, `SummaryParagraph`, `SummaryResult`(clustering·headline·lead·paragraphs), 모델 출력 라벨 그대로의 `SummaryDrafts`. 관계 참조는 (source, target, kind) 삼중항. 불변식은 `__post_init__` |
| `src/heymoa/application/policies/meeting_analysis.py` | `relations`·`evaluation` 호출과 `graph` 상한 | `summary: MeetingCall` 과 `SummaryLimits`(리드 문장 수·단락 문장 수·문장 길이·헤드라인 길이). 출력 스키마가 이 값을 읽는다 |
| `src/heymoa/infrastructure/policies/meeting-analysis.yml` | 두 호출 + graph | `summary:` 호출과 `limits:` 첫 값 |
| `src/heymoa/application/services/meeting_clusters.py` | (신규) | `build_clusters(inputs, graph: RelationGraph) -> ClusterSet` — 철회 제외, 안건 뿌리, BELONGS_TO 를 뺀 union-find, 뿌리 없는 성분, 다중 소속 `also`, UNCERTAIN 으로만 들어온 구성원 표시, 순서 신호, 정렬. `build_skeleton(cluster) -> (ParagraphSlots, open)`. 모델 호출 없음 |
| `src/heymoa/application/services/meeting_references.py` | `screen_relations`·`validate_evaluation` | `screen_summary(inputs, clusters, drafts) -> SummaryResult` 를 같은 꼴로 — 라벨 없는 문장, 다른 클러스터의 라벨, 표에 없는 라벨·관계 번호, 클러스터 참조 없는 헤드라인·리드는 `ValueError`(→ INVALID_OUTPUT). 관계 하나 단위 선별과 달리 요약은 문장 하나가 틀리면 영역 실패다 — 부분 문장을 성공으로 싣지 않는다는 spec 의 실패 표 |
| `src/heymoa/application/interfaces/meeting_analysis.py` | `MeetingGenerator.generate_region` | `generate_summary(inputs, clusters, run_id) -> SummaryDrafts` 를 따로 둔다. 입력 모양이 다르므로 한 메서드에 플래그로 넣지 않는다 |
| `src/heymoa/application/services/meeting_generation.py` | 영역을 순서대로 하나씩 생성 | RELATIONS 의 `RelationGraph` 를 루프 안에 들고 있다가 SUMMARY 에서 쓴다. RELATIONS 가 실패면 SUMMARY 는 같은 code·detail 의 `RegionFailure`. 정상 빈 회의는 빈 `SummaryResult`. 요청에 RELATIONS 없이 SUMMARY 만 오는 경우는 접수가 막으므로 여기선 `ValueError` |
| `src/heymoa/infrastructure/agent/analysis/summary_output.py` | (신규) | `SummaryOutput` — headline{text, clusters[int]}, lead[{text, clusters[int]}], paragraphs[{ordinal, topic|null, sentences[{text, proposals[라벨], relations[int]}]}]. 상한은 `Field(max_length·max_items)` 로 정책값을 읽어 만든다. enum 필드에 description 을 달지 않는다(`test_output_schemas.py` 가 본다) |
| `src/heymoa/infrastructure/rendering/meeting_summary.py` | (신규) | 클러스터별 렌더 — 구성원(라벨·종류·본문·상태·불확실 표시), 관계(`R#`·종류·이유), 골격 칸, 순서 신호, 구성원이 인용한 발화만. 클러스터 밖 명제와 전사 전체는 싣지 않는다 |
| `src/heymoa/infrastructure/agent/analysis/meeting.py` | `_invoke` 가 영역으로 spec·schema 를 고른다 | `generate_summary` 추가. `_invoke` 는 spec·schema·rendered 를 받는 꼴로 정리해 둘이 같이 쓴다 |
| `src/heymoa/infrastructure/policies/prompts.yml` | `meeting/relations`·`meeting/evaluation` | `meeting/summary` — 골격을 따라 쓰고 라벨로만 가리키며 숫자를 적지 않는다. Langfuse 재등록은 pro-34 → dev 때 한 번에 |
| `src/heymoa/infrastructure/persistence/meeting_archive.py` | `archive_region` 이 영역과 결과 종류 짝을 본다 | SUMMARY ↔ `SummaryResult` 짝 추가. `format_version: 1` 봉투 그대로 |
| `src/heymoa/infrastructure/server/schemas/meeting_results.py` | 관계·평가 본문과 보관 → wire 변환 | `MeetingSummaryBody` 와 `_summary` 변환(참조는 `_reference`, 관계 참조는 삼중항의 양 끝을 같은 함수로) |
| `src/heymoa/infrastructure/server/schemas/meeting_callback.py` | 성공 본문 둘, `requested_regions` max 2 | `_SummarySucceededBody`, max 3, `_region` 분기 |
| `src/heymoa/presentation/schemas/meeting_analysis.py` | `requested_regions` max 2, 중복 거절 | max 3. SUMMARY 가 있으면 RELATIONS 도 있어야 한다는 검사(422). 보존 참조로 대신할 수 없다 |
| `src/heymoa/infrastructure/container/lanes.py` | `MeetingGeneration(..., graph=…)` | 바뀌지 않는다. 정책은 이미 통째로 어댑터에 간다 |
| `tests/unit/application/meeting_analysis/test_meeting_clusters.py` | (신규) | spec 성공 기준 1·3 의 합성 fixture. 결정을 거쳐 들어온 할 일, 미분류, 골격 칸, 같은 입력 같은 출력 |
| `tests/unit/application/meeting_analysis/test_summary_screening.py` | (신규) | 성공 기준 2 — 참조 없는 문장, 다른 클러스터의 라벨, 표에 없는 라벨, 클러스터 참조 없는 헤드라인 |
| `tests/unit/application/meeting_analysis/test_generation.py` | 영역 둘의 성공·실패 | RELATIONS 실패 → SUMMARY 같은 사유, EVALUATION 무관(성공 기준 4). `Generator` 더블에 `generate_summary` |
| `tests/unit/infrastructure/agent/meeting_analysis/test_summary_model.py` | (신규) | 출력 → 초안 변환, 렌더가 클러스터 밖을 싣지 않음. `test_output_schemas.py` 에 `SummaryOutput` 의 strict 스키마 검사 한 줄 |
| `tests/unit/infrastructure/persistence/test_meeting_archive.py` | 보관 왕복 | SUMMARY 왕복과, 기존 두 영역 보관 본문의 바이트 고정(성공 기준 5) |
| `tests/unit/infrastructure/server/test_meeting_notifier.py` · `tests/unit/presentation/meeting_analysis/test_schemas.py` | callback·접수 | SUMMARY 성공 본문, 영역 셋 접수, SUMMARY 만 요청하면 422 |
| `tests/integration/test_meeting_analysis_runs.py` | 영역 둘 실행·보관·재전달 | 영역 셋 실행과 부분 보관(RELATIONS 성공·SUMMARY 실패) |
| `tests/fixtures/meeting_analysis/smoke/*.json` | 회의 셋 | 실측 여섯 중 나머지 셋(anonymous-incident-triage·long-commerce-release·pricing-decision-reversed)을 같은 형식으로 굳힌다 |
| `tests/evaluation/meeting_analysis/test_summary_smoke.py` | (신규) | RELATIONS → 클러스터 → SUMMARY 를 실제 모델로. 미분류 비율과 요약 본문을 기록하고 구형 overview(`tests/evaluation/analysis/cases/` 의 기대값)를 옆에 적어 사람이 쌍대 비교한다(성공 기준 7). 하한선 판정만 자동 |
| `tests/e2e/pair/test_knowledge_lane.py` | (신규) | APP-565 가 남긴 관계 확장 조회 왕복과 채팅 접수 `requestedByUserId` 경로(성공 기준 8). 서버 프로파일 `project-knowledge.traversal` |

배치 근거 — 클러스터 값 객체는 `AnalysisReference` 를 담아 domain 에 둘 수 없으므로 `application/dto/` 에 두고(`MeetingRelation` 과 같은 자리), 참조 없이 참인 규칙(종류 순서·칸 배치)만 domain 에 간다. 렌더는 모델 형식이라 `infrastructure/rendering/`, 출력 스키마는 `infrastructure/agent/analysis/`.

## 순서

```mermaid
flowchart LR
    C1["1 계약 미러<br/>spec 브랜치·대조 ref"] --> C6
    C2["2 영역 값·DTO·정책"] --> C3["3 클러스터 계산"]
    C3 --> C4["4 출력 스키마·렌더·어댑터"]
    C4 --> C5["5 생성 순서·선별"]
    C5 --> C6["6 보관·callback·접수"]
    C6 --> C7["7 smoke eval"]
    C6 --> C8["8 pair"]
    C7 --> G["마지막 관문"]
    C8 --> G
```

### 1. 계약 미러

- 바꾸는 것: docs `contracts/specs/openapi3-ai.yml` — enum·maxItems·`MeetingSummarySucceededBody`·`MeetingSummaryBody` 와 하위 스키마. spec 브랜치 `docs/app-577/meeting-summary-region` 에 checkpoint 한다. 마감 때 `--land` 로 `docs/pro-34/specs` 에 들어가고 main 에는 프로젝트 마감 PR 로 간다
- 바꾸는 것(코드): `tests/contracts.py` 가 대조 ref 를 환경 변수 `DOCS_CONTRACT_REF`(기본 `origin/main`)로 받는다. 미러가 main 보다 먼저 PRO 에 들어가는 흐름이라, 계약을 넓힌 이슈는 자기 미러가 있는 ref 로 대조해야 한다
- 검증: YAML 파싱과 스키마 이름 목록. `test_contract.py` 는 기본 ref 로 그대로 초록이고, 순서 6 이 끝나야 `DOCS_CONTRACT_REF=origin/docs/app-577/meeting-summary-region` 으로도 초록이 된다(그 전엔 새 스키마 14 개가 우리 쪽에 없어 `모든_스키마가_대조된다` 가 빨갛다)
- 되돌리기: 더하기만이라 되돌릴 것이 없다. 구현을 안 하면 서버가 보내지 않는 값일 뿐

### 2. 영역 값과 요약 DTO·정책

- 바꾸는 것: `AnalysisRegion.SUMMARY`, `summary.py` DTO, `MeetingResult.summary`, `SummaryLimits`·`summary` 호출 정책과 yml 첫 값(`summary_limits:`), 접수·callback 의 max 3
- 같이 바뀌는 것: 재생성 접수의 "입력이 바뀌면 모든 영역" 규칙은 enum 이 셋이 되면 SUMMARY 를 모르는 서버를 막으므로, "이전 실행이 갖고 있던 영역은 전부 다시 요청" 으로 바꾼다(`meeting_execution.py`). 낡은 결과가 남지 않게 하려는 뜻은 같다
- 계약 정정: 클러스터가 없으면(정상 빈 회의, 관계 없는 명제만 있는 회의) 헤드라인이 가리킬 클러스터가 없으므로 `headline` 은 null 허용이다. `SummaryResult` 는 `clustering: ClusterSet` 으로 클러스터·미분류를 한 값에 담고 그 불변식을 한 곳에 둔다
- 검증: `uv run pytest tests/unit/application/meeting_analysis tests/unit/presentation -m "not eval"` — SUMMARY 요청이 이 시점엔 INVALID_OUTPUT 으로 종결되는 것까지가 기대값
- 되돌리기: 이 커밋만 revert 하면 enum 둘로 돌아간다

### 3. 클러스터 계산

- 바꾸는 것: `domain/value_objects/meeting_summary.py`, `application/services/meeting_clusters.py`, `test_meeting_clusters.py`
- 검증: `uv run pytest tests/unit/application/meeting_analysis/test_meeting_clusters.py -m "not eval"` — 합성 fixture 에서 같은 입력 같은 출력, 미분류, 골격 칸
- 되돌리기: 아직 아무도 부르지 않으므로 revert 로 끝
- 되짚음(순서 4 뒤): 안건 없는 회의 둘에서 명제의 60% 가 관계 없이 남아 요약이 그만큼을 말하지 못했다. 사용자 결정 — ① 원장의 `resolves` 링크를 엣지로, ② 관계 없는 명제(소속 없는 안건 포함)를 마지막 묶음 하나로 모아 모델에게 보인다(`unclustered` 는 DTO·계약에서 지운다), 그래도 순서 7 의 비율이 기준선을 넘게 남으면 ③ 관계 어휘 확장(질문·인사이트가 맺는 종류)까지 이 이슈에서 한다. spec 과 계약 미러를 같이 고쳤다
- ③(순서 6 뒤, 사용자 결정): 그래프 층이 cycle 을 단언 대신 순위 낮은 관계를 내려 제거하고(`a22e38eb`), RESOLVES 를 결정 → 이슈·질문으로 넓히고(v2) EXPLAINS(인사이트 → 이슈·질문)를 더했다. 상한은 도착 명제 하나당 2(`max_resolvers`·`max_explanations`). 인사이트끼리·결정끼리는 범람 위험으로 넣지 않았다. 안건은 사용자가 회의 전에도 정하므로 안건 뿌리 규칙은 그대로 둔다(사용자 확인)

### 4. 출력 스키마·렌더·어댑터

- 바꾸는 것: `summary_output.py`, `rendering/meeting_summary.py`, `meeting.py` 의 `generate_summary`, `prompts.yml` 의 `meeting/summary`, `test_summary_model.py`, `test_output_schemas.py`
- 검증: `uv run pytest tests/unit/infrastructure/agent -m "not eval"`. **여기서 게이트웨이가 `maxLength`·`maxItems` 를 strict 스키마로 받는지 smoke 한 건으로 먼저 본다** (`LANGFUSE_PUBLIC_KEY= LANGFUSE_SECRET_KEY= uv run pytest tests/evaluation/meeting_analysis/test_summary_smoke.py -m eval -k architecture`). 거절하면 상한 검사를 `screen_summary` 로 옮기고 spec 의 "출력 스키마가 막는다" 를 고친 뒤 계속한다 — 정책값의 자리는 같다
- 결과: 게이트웨이(`openai/gpt-5.6-luna`)가 `maxLength`·`maxItems` 를 strict 스키마로 받는 것을 찌르기 한 번과 `campaign-with-scattered-chitchat` 실제 왕복으로 확인했다. 상한은 스키마에 남는다. 요약 입력은 `SummaryInput`(회의·관계·클러스터) 한 값이다 — 렌더가 관계의 이유·판단을 보여야 해서 클러스터만으로는 부족하다
- 되돌리기: revert 로 끝. 프롬프트는 yml 에만 있다

### 5. 생성 순서와 선별

- 바꾸는 것: `MeetingGenerator.generate_summary` port, `screen_summary`, `MeetingGeneration` 의 SUMMARY 분기(RELATIONS 그래프 전달·실패 전파·빈 회의), `test_generation.py`, `test_summary_screening.py`
- 검증: `uv run pytest tests/unit/application/meeting_analysis -m "not eval"` — RELATIONS 실패 → SUMMARY 같은 사유, EVALUATION 무관
- 결과: `screen_summary` 는 `meeting_references.py`(191줄) 옆이 아니라 `meeting_summary_screening.py` 로 뺐다 — 쪼개는 선(250) 을 넘기 때문이다. 생성 서비스는 영역마다 생성·검증 한 쌍을 `_attempt` 에 넘기는 꼴로 정리해 관계 그래프를 요약으로 넘긴다. 클러스터가 없으면(정상 빈 회의) 모델을 부르지 않는다
- 되돌리기: revert 하면 SUMMARY 가 다시 INVALID_OUTPUT 으로 종결된다. 보관 형식은 안 바뀐다

### 6. 보관·callback·접수

- 바꾸는 것: `meeting_archive.py`, `meeting_results.py`, `meeting_callback.py`, 접수 검사(SUMMARY 는 RELATIONS 동반), 바이트 고정 테스트, notifier·schemas 테스트, 통합 `test_meeting_analysis_runs.py`
- 검증: `uv run pytest tests/unit/infrastructure/persistence tests/unit/infrastructure/server tests/unit/presentation -m "not eval"` 과 `TEST_POSTGRES_PORT=55441 uv run pytest tests/integration/test_meeting_analysis_runs.py -m "integration and not eval"`. `test_contract.py` 는 `DOCS_CONTRACT_REF=origin/docs/app-577/meeting-summary-region` 으로 돌려 새 스키마 14 개가 전부 대조되는지 본다
- 되돌리기: revert 하면 SUMMARY 성공 결과를 보관하지 못해 `archive_region` 이 거절한다. 기존 두 영역 본문은 고정 테스트가 같음을 증명

### 7. smoke eval

- 바꾸는 것: fixture 셋 추가, `test_summary_smoke.py`
- 검증: `set -a; . ./.env; LANGFUSE_PUBLIC_KEY= LANGFUSE_SECRET_KEY= uv run pytest tests/evaluation/meeting_analysis/test_summary_smoke.py -m eval` — 여섯 회의 모두 스키마 통과, 미분류 비율 기록(기준선 0.23, 실측 범위 0.19–0.31), 요약 본문과 구형 overview 를 나란히 기록. 상한 첫 값이 실제 출력을 자르면 여기서 yml 을 조정한다
- 되돌리기: 테스트와 fixture 뿐

### 8. pair

- 바꾸는 것: `tests/e2e/pair/test_knowledge_lane.py`
- 검증: `heymoa-app:local` 이미지(서버 PRO `ac6ae794` 이후) 로 `uv run pytest tests/e2e/pair/test_knowledge_lane.py -m "pair and not eval"`. 이미지가 없으면 실패이지 건너뜀이 아니다
- 짝에서 드러난 것: 멤버가 아닌 조회 주체에게 서버는 404 `WORKSPACE_NOT_FOUND` 로 답하는데(존재를 숨김) 어댑터는 (404, NOT_FOUND) 만 알아 `INVALID_RESPONSE` 로 옮겼다 → `ACCESS_DENIED` 로 매핑 추가. 서버 계약(`openapi3-server.yml`)의 지식 조회 셋은 이 404 를 응답에 적지 않았다(서버 몫). 가짜 모델은 `/configure` 로 실행 중에 도구 이름·인자를 바꾼다 — 컨테이너를 다시 띄우면 ai 의 살아 있는 연결이 끊긴다
- 되돌리기: 테스트뿐

### 9. 실시간 lane 의 안건 생성을 시작 선언으로 좁힘(사용자 결정, Linear 이슈 상한으로 이 이슈에서)

- 첫 회차(`6bfd1b8e`)는 AGENDA 를 통째로 뺐다. 실측을 보니 안건이 있던 회의 셋의 안건이 전부 실시간의 시작 선언이었고 명제 100% 가 그 아래 붙어, 되살리되 좁혔다
- 바꾸는 것: 출력 kind 표에 AGENDA 복귀, `live/context` 는 "회의 시작·전환에서 이름 붙여 선언한 주제" 만 AGENDA("다음 회의에서 X 를 논의한다" 는 DECISION 유지), **위치 거름** — `LiveContextPolicy.agenda_window_utterances`(live.yml 15) 밖의 근거로 만든 AGENDA 는 `derive_changes` 가 `AGENDA_OUT_OF_WINDOW` 로 버림. 공개 smoke 의 선언 케이스는 AGENDA 셋으로 복귀, eval README, ADR
- 검증: `uv run pytest tests/unit -m "not eval"`(위치 거름 단위 테스트 둘)과 공개 smoke 21건 실제 모델
- 되돌리기: kind 표·프롬프트·거름 세 곳. 이미 승인된 실시간 AGENDA 는 원장에 남는다
- 확인할 것(서버): 회의 전 설정 안건이 분석 입력에 AGENDA 명제로 실리는가, 실시간 AGENDA 의 승인율·종류 변경율

### 10. 묶음의 가운데와 분할 층(사용자 결정, 실측 근거)

- 바꾸는 것: `MeetingCluster.center`(코드: 안건 → 최다 관계 결정·이슈 → 없음), `SummaryLimits.max_cluster_members`(yml 8), `SummaryInput.splittable`, 출력 스키마의 단락 `paragraphs[{cluster, topic, sentences}]` — split 인 묶음은 같은 `cluster` 로 단락 둘 이상(분할이라는 별도 출력은 없음), 명제의 소속은 `screen_summary` 가 문장 인용에서 도출(먼저 인용한 단락, 안건은 뿌리라 제외, 인용 안 된 구성원은 관계 이웃 → 발화 순 이웃, 뒤 단락의 중복 인용은 뺌), `split_cluster`(같은 안건이 뿌리로 반복, 가로지르는 관계 제거), 나눈 묶음을 그 자리에서 여러 클러스터·단락으로 바꾸고 순번을 다시 매김(헤드라인·리드의 옛 순번은 나눈 묶음 전부로), 렌더의 `center`·`split`, 프롬프트, wire `center`, 계약 미러. 골격은 `meeting_skeleton.py` 로 분리(파일 크기)
- 근거: 실측 여섯 회의 — 안건 없는 묶음의 가운데는 전부 결정·이슈, 안건 A1 아래 29 명제 한 묶음에서 모델이 단락을 여럿으로 내 요약 거절, 관계 없는 묶음 9개가 한 단락
- 검증: `uv run pytest tests/unit -m "not eval"`, 순서 7 smoke 에서 커머스 릴리스가 나뉘어 통과하는지. 첫 회차는 모델이 구성원 목록(`groups[].proposals`)을 따로 쓰게 했는데 같은 결정을 두 주제에 넣어(3회 중 1회) 덮음 검사에 죽었다 — 문장 인용에서 파생되는 값을 필드로 두면 그 일치를 검사해야 하는 냄새라, 목록을 지우고 인용에서 도출하는 것으로 바꿨다
- 되돌리기: `splittable` 을 비우면(정책 없음) 나누지 않는다. `center` 는 더하기라 되돌릴 것이 없다

## 마지막 관문

순서 8 까지 끝난 뒤 APP 워크트리에서 검증 전문을 한 번 통째로 돈다. 계약 대조는 `DOCS_CONTRACT_REF=origin/docs/app-577/meeting-summary-region` 으로 돈다(마감 뒤에는 `origin/docs/pro-34/specs`).

```bash
uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest
```

`pytest` 의 `addopts` 가 `not eval` 을 붙이므로 eval 은 여기서 돌지 않는다. eval 은 순서 7 의 명령으로 따로 한 번 돈 결과를 PR 없는 squash 본문에 적는다. 그 뒤 `/moa:finalize APP-577` — spec 을 `docs/pro-34/specs` 에 land 하고, PRO 워크트리에서 `merge-worktree.sh` 로 squash 한다.

## 안 하는 것

- 회의 진행 평가 축 확장 — 클러스터 위에 서는 후속 이슈(미발행)
- 프로젝트 단위 커뮤니티 탐지·계층 요약 — 후속 이슈(미발행)
- SUMMARY 저장·조회와 timeline `headline` 표시, 챗봇 노트 컨텍스트 전환 — 서버 이슈, 번호는 사용자가 정한다
- 구형 `/analyses` 를 끄거나 가려 부르기 — 스위치가 없고 web·챗봇이 함께 갈아타야 한다
- Langfuse production 라벨 전환 — pro-34 → dev 때 관계·평가·실시간 프롬프트와 함께 재등록
- 실시간 lane 의 비공개 eval 프롬프트 pin 재승인 — APP-579 가 남긴 것, 같은 재등록 때
