# 회의 뒤 RELATIONS 를 실시간 관계 어휘로 옮기기

관계 어휘가 두 벌이다. 실시간 원장은 `infrastructure/policies/relations.yml`(application 정책
`RelationPolicy`, 종류는 문자열)이고, 회의 뒤 RELATIONS 는 domain 열거형 `MeetingRelationKind` 와
그 옆 `_DEFINITIONS`(라벨·끝점·정의 버전)다. APP-815(회의 뒤 RELATIONS 가 실시간 원장을 이어받기)는
어휘가 하나여야 설 수 있어서, 10-02 사용자 결정으로 회의 뒤 쪽을 실시간 어휘로 옮긴다.

이전표의 정본은 docs `origin/docs/pro-48/proposition-relation-ontology` 의
`projects/PRO-48-…/spec/APP-601/spec.md` "회의 의미 관계" 절이다.

**상태: 계획만 확정. 구현은 아래 "정해야 하는 칸"(칸 H 는 "바뀌는 자리" 끝)과 관계 요약·클러스터 설계 논의가 끝난 뒤 착수한다.**

## 이전표

| 옛 종류 | 옛 끝점(출발 → 도착) | 새 종류 | 새 끝점(`relations.yml`) | 방향 |
|---|---|---|---|---|
| `SUPPORTS_DECISION` | 인사이트 → 결정 | `SUPPORTS` | 인사이트·현황·이슈 → 결정·인사이트 | 같음. 끝점이 넓어짐 |
| `REPORTS_PROGRESS` | 현황 → 결정·할 일·이슈 | `UPDATES` | 현황 → 결정·할 일·이슈 | 같음 |
| `EXECUTES` | 결정 → 할 일 | `IMPLEMENTS` | 할 일 → 결정 | **뒤집힘** |
| `RESOLVES` | 결정 → 이슈·질문 | `ADDRESSES` | 결정·할 일·인사이트 → 이슈·질문 | 같음. 끝점이 넓어짐 |
| `RESPONDS_TO` | 이슈 → 할 일 | `ADDRESSES` | 위와 같음 | **뒤집힘** (지시문에 없던 사실. spec 표의 방향이 이렇다) |
| `EXPLAINS` | 인사이트 → 이슈·질문 | `EXPLAINS` | 인사이트 → 이슈·질문·현황 | 같음. 도착에 현황이 더해짐 |
| `BELONGS_TO` | 안건 아닌 전부 → 안건 | `BELONGS_TO` | 같음 | 같음 |
| `BACKGROUND` | 이슈 → 결정 | 원인이면 `EXPLAINS`, 채택 근거면 `SUPPORTS`, 같은 맥락일 뿐이면 topic affinity | 아래 칸 A | — |
| (없음) | — | `CHALLENGES`·`DETAILS` | `relations.yml` | 칸 B |

새 판정에서는 모델이 새 어휘로 직접 고르므로 옛 결과를 새 이름으로 바꿔 쓰는 변환 코드는 두지 않는다.
이미 server 에 보낸 결과는 server 가 그대로 갖고 있고(아래 "server 영향"), AI 는 그것을 되읽지 않는다.

## 정해야 하는 칸 — 구현 전에 사람이 답한다

정답의 모양을 새로 정해야 해서 구현하지 않고 멈춘 칸이다. 각 칸에 기본안을 적었지만 승인 전에는 쓰지 않는다.

| 칸 | 무엇이 안 맞나 | 기본안 |
|---|---|---|
| A. `BACKGROUND` 의 셋 갈래 | 옛 끝점은 이슈 → 결정이다. 실시간 `EXPLAINS` 는 출발이 인사이트뿐이고 도착에 결정이 없어서 "원인" 갈래가 갈 곳이 없다. topic affinity 는 회의 RELATIONS 결과에 표현할 칸이 없다(`MEMBER_OF_TOPIC`·`TOPICAL_AFFINITY` 는 spec 에만 있다) | 이슈 → 결정은 `SUPPORTS`(실시간 끝점이 이미 허용) 하나로만 남기고, 원인 갈래와 affinity 갈래는 관계 없음으로 둔다. 원인 설명이 필요하면 실시간 `EXPLAINS` 끝점을 넓히는 것은 별개 결정이다 |
| B. `CHALLENGES`·`DETAILS` | 합치면 회의 뒤 RELATIONS 가 지금 안 내던 두 종류를 내기 시작한다. 결과 모양과 요약 골격이 바뀐다 | 여덟 종류를 다 낸다(어휘 하나가 목표라서). 요약 골격은 두 종류를 칸에 앉히지 않는다 |
| C. 차수 상한 두 벌 | 회의 쪽 `relation_graph`(meeting-analysis.yml)는 진행 3·근거 3·소속 2(출발 기준)와 해결 2·설명 2(**도착 기준**)다. 실시간 `max_targets` 는 출발 기준만이고 값이 2·2·1 이다. 같은 규칙이 두 벌이 된다 | 출발 기준은 `relations.yml` 의 `max_targets` 하나를 쓴다. 도착 기준 둘(`ADDRESSES`·`EXPLAINS` 도착당 2)은 실시간에 없는 규칙이라 회의 정책에 남기고 이름을 새 종류로 바꾼다 |
| D. 요약 골격 칸 | `SkeletonSlot` 이 옛 종류 넷에 묶여 있다. `ISSUE_BACKGROUND` 는 옛 `BACKGROUND` 하나에서만 채워지고, `DECISION_INSIGHTS` 는 새 `SUPPORTS` 로 오면 출발에 현황·이슈, 도착에 인사이트가 더해진다 | **관계 요약·클러스터 설계 논의에서 정한다.** 이 이슈는 그 결과를 따른다 |
| E. wire 의 `label`·`definitionVersion` | 회의 결과는 관계마다 `label`("실행으로 구체화" 등)과 정의 버전을 보낸다. `relations.yml` 에는 라벨 칸이 없다 | `relations.yml` 규칙에 `label` 칸을 더하고 버전은 새 이름이라 1 부터 센다 |
| F. spec 어휘와 실시간 어휘의 차이 | spec 의 새 어휘는 `ELABORATES`·`DEPENDS_ON` 이 있고 `BELONGS_TO` 는 의미 관계가 아니다(topic membership). 실시간 어휘는 `DETAILS`·`BELONGS_TO` 이고 `DEPENDS_ON` 이 없다 | 10-02 결정대로 실시간 어휘를 따른다. spec 쪽 표는 `/moa:spec` 이 맞춘다 |
| G. 요약의 "답이 나온 미결" 판정 | `meeting_agenda_summary._ANSWERING = {RESOLVES, EXPLAINS}` 다. `ADDRESSES` 로 바꾸면 옛 `RESPONDS_TO`(이슈에 대응하는 할 일)도 "답이 나왔다"로 세게 된다 | `ADDRESSES` 중 출발이 결정·인사이트인 것만 답으로 센다 |

## 지금 세 파일이 관계 어휘를 쓰는 모양

| 파일 | 쓰는 종류 | 무엇에 쓰나 |
|---|---|---|
| `application/services/meeting_relation_graph.py` | `BACKGROUND`·`RESOLVES` | 이슈 ↔ 결정 왕복(`_ROUND_TRIP`)을 cycle 검사에서 빼고 `round_trips` 로 표시한다 |
| 같은 파일 `_cap_degrees` | `REPORTS_PROGRESS`·`SUPPORTS_DECISION`·`BELONGS_TO`(출발 기준), `RESOLVES`·`EXPLAINS`(도착 기준) | 종류별 차수 상한. 넘는 것은 순위 낮은 것부터 내린다 |
| 같은 파일 `_orphan_agendas` | `BELONGS_TO` | 소속 명제가 없는 안건을 표시한다 |
| `application/services/meeting_clusters.py` `_assign_roots`·`_cluster` | `BELONGS_TO` 만 이름으로 본다 | `BELONGS_TO` 는 안건 뿌리로의 1차 소속, 그 밖의 모든 종류는 방향 없이 union-find 로 잇는다. 안건 없는 묶음의 가운데는 관계 차수로 고른다 |
| `application/services/meeting_agenda_summary.py` `_ANSWERING` | `RESOLVES`·`EXPLAINS` | 도착 명제를 "답이 나온 것"으로 보고 그것만 가리키는 미결 문장을 단락에서 뺀다 |
| `domain/value_objects/meeting_summary.py` `_SLOTS` | `SUPPORTS_DECISION`·`REPORTS_PROGRESS`·`BACKGROUND`·`RESOLVES` | 요약 골격 칸(`meeting_skeleton.build_skeleton`)에 명제를 앉힌다 |

## 안건 요약 경로가 켜진 지금 클러스터가 쓰이는 곳

`MEETING_AGENDA_SUMMARY_ENABLED` 기본 켬, `MEETING_SUMMARY_RELATIONS_ENABLED` 기본 끔(`settings.py`, `.env.example`, `infra/compose.pair.yml`)이다.

```mermaid
flowchart TD
    R[RELATIONS 영역] --> G["`build_relation_graph`<br/>cycle·차수 상한·왕복·소속 없는 안건"]
    G --> S[server 로 가는 RELATIONS 결과]
    G -.->|"관계 해석 스위치 켤 때만<br/>기본 끔"| A
    A["안건 경로 `build_agendas`<br/>모델 경계로 안건 = 클러스터"] --> K["`build_skeleton` 골격 칸<br/>관계가 없으면 칸이 빈다"]
    A --> M["`build_summary`<br/>`_ANSWERING`"]
    L["옛 경로 `build_clusters`·`split_cluster`<br/>안건 경로를 끌 때만"]:::off
    classDef off stroke-dasharray: 5 5
```

- `meeting_relation_graph.build_relation_graph` 는 경로와 관계없이 RELATIONS 검증에서 매번 돈다. 상한·cycle 로 내린 결과가 server 로 간다. 왕복과 소속 없는 안건은 로그 한 줄로만 남는다
- `meeting_clusters.build_clusters` 는 `MeetingGeneration._summary` 에서만 부른다. 이 메서드는 `self._agendas is None`, 곧 안건 경로를 껐을 때만 돈다. `split_cluster` 도 옛 경로의 `meeting_summary_screening` 에서만 부른다. **지금 운영에서는 둘 다 안 돈다**
- 같은 파일의 `ClusterItems` 는 관계 어휘를 안 쓰는 조회 클래스이고, 안건 경로의 `meeting_agendas`·`meeting_skeleton` 이 쓴다
- 안건 경로의 클러스터는 `meeting_agendas._cluster` 가 모델 경계로 만든다. `BELONGS_TO` 를 경계에 쓰지 않는다. 관계는 스위치가 켜졌을 때만 안건 안쪽 것을 싣고, 기본 끔이라 `relations=()` 다
- 그래서 지금 운영에서 `_ANSWERING`·`SkeletonSlot` 은 관계를 하나도 받지 않는다. 골격의 관계 칸은 비고, 미결 문장은 결론 근거·원장 `resolves`·닫힌 상태로만 걸러진다

## 바뀌는 자리

칸 A~H 가 정해진 뒤의 목록이다. 칸 D 의 답에 따라 클러스터·골격 줄이 바뀔 수 있다.

| 계층 | 자리 | 바뀌는 것 |
|---|---|---|
| domain | `value_objects/meeting_relation.py` | `MeetingRelationKind` 를 새 여덟 이름으로. 끝점·라벨을 든 `_DEFINITIONS` 는 지운다 — 끝점 규칙은 `relations.yml` 하나다. `RelationJudgment` 는 남긴다 |
| domain | `value_objects/meeting_summary.py` | `_SLOTS` 를 칸 D 의 답으로 |
| application | `services/meeting_references.py` | 끝점 검사 `relation.kind.accepts` → 주입받은 `RelationPolicy.accepts` |
| application | `services/meeting_relation_graph.py` | 왕복 쌍을 `SUPPORTS`(이슈 → 결정)·`ADDRESSES`(결정 → 이슈)로, 상한을 칸 C 대로 |
| application | `services/meeting_clusters.py` | 이름으로 보는 것이 `BELONGS_TO` 뿐이라 코드 변경이 없을 수 있다. 칸 D 의 답을 따른다 |
| application | `services/meeting_agenda_summary.py` | `_ANSWERING` 을 칸 G 대로 |
| application | `policies/relations.py`·`policies/meeting_analysis.py` | 칸 E 의 `label`, 칸 C 의 상한 필드 이름 |
| infrastructure | `policies/relations.yml` | `label` 칸 |
| infrastructure | `agent/analysis/outputs/meeting.py` | 종류별 출력 클래스 여덟. `IMPLEMENTS` 는 `action_item → decision`, `ADDRESSES` 는 출발·도착 칸 하나씩. 끝점 상수는 정책과 대조하는 테스트로 묶는다(spec 의 "동적 타입 생성기를 만들지 않는다") |
| infrastructure | `policies/prompts.yml` `meeting/relations` | 칸 이름 목록과 종류 설명. 설명 문장은 `relations.yml` 의 `definition`·`counter_example` 을 렌더해 싣는다 |
| infrastructure | `rendering/relations.py` | `describe_relations` 가 회의 종류를 정책에서 읽게 |
| infrastructure | `container/` | `RelationPolicy` 를 회의 생성기와 선별에 주입 |
| 테스트 | `tests/unit/domain/test_meeting_relation.py` 외 옛 이름을 쓰는 단위 테스트 스무 파일 | 새 이름으로. `IMPLEMENTS` 방향 경계(결정 → 할 일은 버림), `ADDRESSES` 의 옛 `RESPONDS_TO` 방향(이슈 → 할 일은 버림) |
| 테스트 | `tests/unit/infrastructure/agent/test_output_schemas.py` | strict 스키마. enum 칸에 description 을 달지 않는다 |

`benchmarks/`·`datasets/` 도 옛 이름을 쓴다(`benchmarks/meeting/outputs.py` 의 `MeetingRelationKind(value["kind"])`, 합성 표본 두 묶음의 서른일곱 파일, `grading/claims/prompts/relation-kinds.yaml`). 열거형을 바꾸면 옛 기록을 못 읽고 기대값이 무효가 된다. 실험 코드를 고치는 일이라 이 이슈에 넣을지는 칸으로 남긴다(칸 H, 기본안: 기대값은 이전표로 기계 변환하되 `BACKGROUND` 기대값은 사람이 다시 판정).

## 순서

```mermaid
flowchart LR
    Q[칸 A~H 답<br/>+ 클러스터 설계 논의] --> P1[정책: label·상한]
    P1 --> D1[domain 열거형<br/>끝점 규칙 제거]
    D1 --> A1[선별·그래프·요약<br/>정책 주입]
    A1 --> I1[출력 스키마·프롬프트·렌더]
    I1 --> T[테스트 이전·IMPLEMENTS 경계]
    T --> V[품질 확인<br/>옛·새 어휘 각 한 번]
    V --> C[검사 넷]
```

커밋은 열거형과 출력 스키마가 함께 바뀌어야 레포가 돈다. 정책 칸 추가 → 어휘 이전(domain·application·
infrastructure·테스트 한 묶음) → 프롬프트 문장 → 문서 순으로 자른다.

## 판정

- `MeetingRelationKind` 와 `relations.yml` 의 종류 집합이 같다(테스트로 대조)
- 끝점 규칙이 코드에 한 벌뿐이다 — `grep -n "frozenset({ProposalKind" src/heymoa/domain/value_objects/meeting_relation.py` 가 비고, 출력 클래스의 끝점 상수는 정책과 대조 테스트를 통과한다
- 할 일 → 결정 `IMPLEMENTS` 는 남고 결정 → 할 일은 끝점 위반으로 버려진다
- `test_output_schemas` 통과
- 품질 확인(Codex 구독 gpt-6-luna, AMI 서너 회의 + 우리 회의 서너 회의, 옛·새 어휘 각 한 번): 옛 결과의 관계가 가리키던 사실이 새 결과에서 사라진 사례를 원문과 대조해 센다. 기록은 `~/heymoa-experiments/meeting-modules/validate/app-601/`
- 검사 넷과 전체 직렬 pytest, 벤치마크 단위

## server 영향

heymoa-server `origin/dev @ d62b4503` 기준. `src/main` 에 회의 관계 종류 문자열이 하나도 없다.
`MeetingRelationKey(source, target, kind)` 와 `MeetingReviewSummary.RelationKey` 는 `kind` 를 불투명한
문자열로 들고, 라벨은 AI 가 보낸 `label` 을 그대로 쓴다. 옛 이름은 테스트
(`MeetingReviewSummaryFactoryTest`·`MeetingAnalysisCallbackReaderTest`·`proposals-meeting.callback.json`)에만
있다. 그래서 wire·server 코드 변경은 없다. 요약 결과의 관계 키와 RELATIONS 결과의 관계 키는 같은 run 에서
나오므로 서로 맞는다. 이미 저장된 옛 이름 결과는 server 에 그대로 남고, 같은 화면에 옛·새 이름이 섞여
보일 수 있다. heymoa-web 이 종류 이름을 해석하는지는 확인하지 않았다.

## 하지 않는 것

- server·web 코드 수정
- 이미 저장된 옛 결과를 새 이름으로 바꾸기
- spec 의 `MEMBER_OF_TOPIC`·`TOPICAL_AFFINITY`·`ELABORATES`·`DEPENDS_ON`·관계 registry 의 역방향 문구·GraphRAG 탐색 역할(APP-601 spec 의 나머지 범위)
- 회의 뒤 RELATIONS 가 실시간 원장을 이어받기(APP-815)
- `relations/flow.py`·`stage.py`(PR #227 이 고치는 중)
- 유료 eval
