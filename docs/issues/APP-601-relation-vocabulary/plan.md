# 회의 뒤 RELATIONS 를 실시간 어휘의 다듬기로 바꾸기

**APP-815(회의 뒤 RELATIONS 가 실시간 원장을 이어받기)를 흡수했다.** 어휘 이전과 다듬기를 이 이슈
하나로 한 브랜치에서 구현한다(10-02 사용자 지시 "2·3 을 묶거나 크게 크게").

- spec: docs `origin/docs/app-601/relation-vocabulary @ 7aa2f09` 의
  `projects/PRO-48-명제-관계-온톨로지-재정립/spec/APP-601/spec.md`(「회의 관계의 단일 어휘와 회의 뒤 다듬기」)

관계 어휘가 두 벌이었다. 실시간 원장은 `infrastructure/policies/relations.yml`(application 정책
`RelationPolicy`, 종류는 문자열)이고, 회의 뒤 RELATIONS 는 domain 열거형 `MeetingRelationKind` 와
그 옆 `_DEFINITIONS`(라벨·끝점·정의 버전)였다.

## 배경 — 회의 결과는 나무로 보인다 (10-02 사용자 결정)

대전제는 사용자가 보기 좋은 구조다. 최상위는 바꿔 끼울 수 있는 묶음(안건 경계가 정상이면 안건, 아니면
종류)이고, 그 아래에 **부모가 하나인 나무**를 둔다. 보고·통찰은 기본으로 접는다. 관계는 부모 관계
(`BELONGS_TO`·`IMPLEMENTS`·`SUPPORTS`·`EXPLAINS`·`DETAILS`·`ADDRESSES`·`UPDATES`)와 곁가지
(`CHALLENGES`, 다른 안건·회의와의 연결)로 나뉜다. 관계를 만드는 쪽은 실시간 하나이고, 회의 뒤는
덩어리별로 다듬기만 한다. 요약이 나무를 쓰는 일은 이 이슈 밖이고, 다듬기 출력(부모가 하나인 관계)이
그대로 나무가 되게 둔다.

## 이전표

| 옛 종류 | 옛 끝점(출발 → 도착) | 새 종류 | 새 끝점(`relations.yml`) | 방향 |
|---|---|---|---|---|
| `SUPPORTS_DECISION` | 인사이트 → 결정 | `SUPPORTS` | 인사이트·현황·이슈 → 결정·인사이트 | 같음. 끝점이 넓어짐 |
| `REPORTS_PROGRESS` | 현황 → 결정·할 일·이슈 | `UPDATES` | 현황 → 결정·할 일·이슈 | 같음 |
| `EXECUTES` | 결정 → 할 일 | `IMPLEMENTS` | 할 일 → 결정 | **뒤집힘** |
| `RESOLVES` | 결정 → 이슈·질문 | `ADDRESSES` | 결정·할 일·인사이트 → 이슈·질문 | 같음. 끝점이 넓어짐 |
| `RESPONDS_TO` | 이슈 → 할 일 | `ADDRESSES` | 위와 같음 | **뒤집힘** |
| `EXPLAINS` | 인사이트 → 이슈·질문 | `EXPLAINS` | 인사이트 → 이슈·질문·현황 | 같음. 도착에 현황이 더해짐 |
| `BELONGS_TO` | 안건 아닌 전부 → 안건 | `BELONGS_TO` | 같음 | 같음 |
| `BACKGROUND` | 이슈 → 결정 | `SUPPORTS` | 이슈 → 결정 | 같음. 원인·근접 갈래는 버림 |
| (없음) | — | `CHALLENGES`(곁가지)·`DETAILS`(부모) | `relations.yml` | — |

새 판정에서는 모델이 새 어휘로 직접 고르므로 제품 코드에는 바꿔 읽기가 없다. 바꿔 읽기는 벤치마크 기록(칸 H)뿐이다.
이미 server 에 보낸 결과는 server 가 그대로 갖고 있고(아래 "server 영향"), AI 는 그것을 되읽지 않는다.

## 칸별 결정 (10-02)

| 칸 | 결정 |
|---|---|
| A. `BACKGROUND` | `SUPPORTS` 로 옮긴다(이슈 → 결정, 결정 아래 근거). 원인·근접 갈래는 버린다 |
| B. `CHALLENGES`·`DETAILS` | 회의 뒤도 새 어휘 그대로 낸다. `CHALLENGES` 는 곁가지, `DETAILS` 는 부모 관계다 |
| C. 차수 상한 두 벌 | 정책 하나로 합친다. 부모 관계는 "명제마다 부모 하나"가 상한이고, 곁가지에만 `relations.yml` 의 `max_targets` 를 쓴다. 회의 쪽 `relation_graph` 상한은 지운다 |
| D. 요약 골격 칸 | 새 어휘로 이름만 옮겨 동작을 유지한다(`SUPPORTS`→결정의 근거, `UPDATES`→할 일 진행, 이슈 → 결정 `SUPPORTS`→이슈의 배경, `ADDRESSES`→이슈의 대응). 나무로 바꾸는 것은 이 이슈 밖이다 |
| E. 라벨 | `relations.yml` 규칙에 `label`·`version` 을 더하고 wire 의 `label`·`definitionVersion` 을 거기서 채운다 |
| F. spec 어휘와의 차이 | 실시간 어휘가 정본이다. spec 고치기는 하지 않는다 |
| G. 답이 나온 미결 | 현안·질문에 `ADDRESSES` 로 들어오는 대응이 있으면 답이 나온 것이다. `EXPLAINS` 도 지금처럼 센다 |
| H. 벤치마크 옛 이름 | 기록·기대값을 읽을 때 옛 이름을 새 이름으로 바꿔 읽는다. 바꿔 읽기 표는 `benchmarks/meeting/` 한 곳이고, 방향이 뒤집힌 둘(`EXECUTES`·`RESPONDS_TO`)은 끝점도 뒤집어 읽는다. 기대값 37 파일은 고치지 않는다. `relation-kinds.yaml` 의 meeting 절은 판정자 설명이 도메인 종류와 키가 같아야 해서(대조 테스트) 새 어휘로 바꿨고, 그 판정자 설명 해시가 바뀌어 app-600 후보 묶음(`candidate-bundle.yaml`·`phase-plan.yaml`·`design-review.yaml`)의 해시를 다시 묶었다 |

## 다듬기 — 회의 뒤 RELATIONS 의 새 모양

옛 RELATIONS 는 명제 전부를 넣은 한 번의 호출이 관계를 새로 만들었다. 이제는 실시간 원장의 초안을
이어받아 덩어리마다 다듬는다. 원장이 비었거나 읽기에 실패하면 초안 없이 같은 길로 간다.

```mermaid
flowchart TD
    L["inherit: 원장 현재 관계<br/>읽을 상태만, 판은 job 의 현재 판<br/>못 읽으면 초안 없이"] --> U["plan: 부모 관계로만 union-find<br/>덩어리·대표 + 혼자인 명제 후보(색인 RRF)"]
    U -->|"Send × 덩어리"| R["link: 덩어리 다듬기"]
    U -->|"Send × 묶음"| A["link: 혼자인 명제 → 대표 중 부모"]
    U -->|"Send × 창"| C["link: 대표끼리 잇기"]
    R --> F["assemble: 부모 하나·같은 쌍 하나·cycle 없음·반박 상한<br/>호출 실패면 그 덩어리 초안"]
    A --> F
    C --> F
    F --> O["RELATIONS callback 본문 그대로"]
```

전부 `infrastructure/agent/analysis/relation_refinement_graph.py` 의 LangGraph 그래프이고, 회의 뒤 분석 그래프의
RELATIONS 노드 안에서 돈다(안건 요약 그래프가 SUMMARY 노드 안에서 도는 것과 같은 자리). 노드는 application 의
순수 함수와 원장 읽기·색인·모델 호출만 부른다.

| 자리 | 무엇 |
|---|---|
| `domain/value_objects/meeting_relation.py` | 새 여덟 이름과 `is_parent`. 끝점 규칙은 지우고 `relations.yml` 하나를 쓴다 |
| `application/dto/meeting_analysis/refinement.py` | 덩어리·호출 입력·호출 초안·다듬기 보고 |
| `application/services/meeting_relation_refinement.py` | 원장 → 초안, 덩어리·대표, 호출 입력. 모델 호출이 없다 |
| `application/services/meeting_relation_ranking.py` | 혼자인 명제의 색인 질의와 대표 RRF 순위 |
| `application/services/meeting_relation_assembly.py` | 호출 초안 → 관계, 한 나무로 모으기, 보고 |
| `application/interfaces/meeting_analysis.py` | `RelationRefiner` port(`refine_relations`) |
| `infrastructure/agent/analysis/relation_refinement_graph.py` | 위 그림의 그래프 |
| `infrastructure/agent/analysis/relation_links.py` | 세 호출의 입력 렌더와 strict 출력 스키마 |
| `policies/prompts.yml` | `meeting/relation-refine`·`meeting/relation-attach`·`meeting/relation-connect`. 옛 `meeting/relations` 는 지운다 |
| `policies/meeting-analysis.yml` | 세 호출의 모델·시간, 혼자인 명제 묶음 크기·후보 수 |

- 대표는 덩어리에서 부모가 없는 결정, 없으면 현안·질문, 없으면 가장 이른 명제다. 혼자인 결정·현안·질문·안건은
  자기 자신이 대표인 한 명짜리 덩어리로 본다. 초안이 없을 때도 나무가 서게 하려는 것이고, 질문이 들어
  있어야 답(ADDRESSES)이 질문 아래 매달린다(품질 확인 1회차에서 찾은 구조적 손실)
- 혼자인 명제의 후보는 실시간과 같은 `compose_candidates` 로 줄인다. 가까운 범위는 발화 거리 순 대표,
  검색 상위는 실시간 명제 색인(`measure_related`)과 `rank_proposals` RRF(`live.yml` retrieval)다. 색인을 못
  읽으면 가까운 범위만 쓴다
- 판단 보류(UNCERTAIN) 부모는 부모 없음이다. 부모가 확실하지 않은 명제는 최상위 바로 아래 보인다(spec)
- 사람이 판단한 관계(D4)는 덮지 않는다. 승인된 것은 그대로 내고, 기각된 쌍은 다시 만들지 않는다
- 명제마다 부모는 하나이고 같은 쌍에 관계는 하나다(APP-823 의 중복이 여기서 사라진다)
- 지표: 이어받은 수·끊은 수·바꾼 수·새로 채운 부모 수·덩어리 수와 크기·호출 실패·원장 읽기 실패를 로그 한 줄과
  OTel(`heymoa.meeting_analysis.relation_refinement`, `…cluster_size`)로 남긴다
- 안건 경계는 다듬기에 쓰지 않는다. 경계는 SUMMARY 의 안건 그래프가 만들고 RELATIONS 는 그것을 기다리지 않아서,
  "안건을 넘는 연결은 곁가지" 규칙은 이번에 넣지 않았다(spec 과 어긋나는 한 곳, 아래 "남은 것")
- 맥락 설명(`contexts`)은 옛 한 번 호출이 내던 것이라 비어서 나간다. wire 는 빈 목록을 받는다
- 옛 관계 클러스터 요약 경로(`build_clusters`·`split_cluster`·`screen_summary`, `MEETING_AGENDA_SUMMARY_ENABLED` 끔)는 운영에서 안 돌아 지운다

## 바꾸기 전 세 파일이 관계 어휘를 쓰던 모양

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

## server 영향

heymoa-server `origin/dev @ d62b4503` 기준. `src/main` 에 회의 관계 종류 문자열이 하나도 없다.
`MeetingRelationKey(source, target, kind)` 와 `MeetingReviewSummary.RelationKey` 는 `kind` 를 불투명한
문자열로 들고, 라벨은 AI 가 보낸 `label` 을 그대로 쓴다. 옛 이름은 테스트
(`MeetingReviewSummaryFactoryTest`·`MeetingAnalysisCallbackReaderTest`·`proposals-meeting.callback.json`)에만
있다. 그래서 wire·server 코드 변경은 없다. 요약 결과의 관계 키와 RELATIONS 결과의 관계 키는 같은 run 에서
나오므로 서로 맞는다. 이미 저장된 옛 이름 결과는 server 에 그대로 남고, 같은 화면에 옛·새 이름이 섞여
보일 수 있다. heymoa-web 이 종류 이름을 해석하는지는 확인하지 않았다.

## 순서

```mermaid
flowchart LR
    P[plan] --> X[옛 관계 클러스터<br/>요약 경로 삭제]
    X --> V[어휘 이전 + 다듬기<br/>옛 한 번 호출 삭제]
    V --> B[벤치마크<br/>옛 이름 바꿔 읽기]
    B --> Q[품질 확인]
    Q --> K[검사 넷]
```

## 판정

- `MeetingRelationKind` 와 `relations.yml` 의 종류 집합이 같고 끝점 규칙은 `relations.yml` 한 벌이다
- 할 일 → 결정 `IMPLEMENTS` 는 남고 결정 → 할 일은 끝점 위반으로 버려진다
- 다듬기 결과에서 명제마다 부모 관계가 하나 이하이고 같은 쌍에 관계가 하나 이하다
- 다듬기 호출 하나가 실패해도 영역은 성공하고 그 덩어리의 초안이 남는다
- `test_output_schemas` 통과, 검사 넷·전체 직렬·벤치마크 단위 통과

## 품질 확인 (Codex 구독 gpt-6-luna, 무료)

같은 회의(AMI 셋: ES2011c·ES2002c·TS3006d, 우리 회의 셋: 0RFVDC2ENSRVC·0RK3EDZZ3C0T7·0RN8YWVR05MYD(명제 356))를
dev(옛 어휘, 한 번 호출)와 새 경로(실시간 초안이 없어 초안 없이 다듬기)로 돌린다. 기록은
`~/heymoa-experiments/meeting-modules/validate/app-601-815/`.

- 관계 수, 서로 다른 쌍 수와 같은 쌍 중복 수, 부모를 얻은 명제 비율, 덩어리 크기, 호출 수와 시간
- 관계 결과물을 원문과 맞대 손실과 잡음을 읽는다. 명제 300개 이상 회의에서 옛 경로가 무엇을 놓치는지가 핵심
- **보기 좋은 구조:** 다듬기 출력을 나무로 펼쳐 처음 화면에 보이는 수(묶음 아래 펼친 결정·할 일·현안),
  접힌 수, 부모를 얻은 비율을 레포 밖 스크립트로 센다
- **요약에 나무를 쓰면 나아지는가:** 요약 코드는 바꾸지 않고 `MEETING_SUMMARY_RELATIONS_ENABLED` 를 켜고 꺼서
  다듬기 출력을 안건 해석 입력에 실은 것과 안 실은 것의 요약 손실을 맞댄다

## 남은 것 (spec 과 어긋나거나 이번에 못 한 것)

- 안건 경계를 다듬기 입력으로 쓰지 않는다. 안건을 넘는 연결을 곁가지로 돌리는 규칙이 없다
- 최상위 묶음(안건 또는 종류)은 RELATIONS 결과에 따로 싣지 않는다. 안건 소속은 BELONGS_TO 관계와 SUMMARY 의
  안건 경계로만 나온다
- 실시간 원장이 비어 있는 동안(실시간 관계를 켜기 전) 다듬기는 초안 없이 돌아 부모를 얻는 명제가 적다

## 품질 확인 결과 (10-02, 초안 없는 다듬기)

| | 옛 경로(dev) | 새 경로 3회차 |
|---|---|---|
| 관계 수(AMI 셋 / 우리 셋) | 0·0·0 / 12·58·0 | 4·9·22 / 11·40·41 |
| 같은 쌍 중복 · 부모 둘 이상 | 0 · 회의당 최대 12 | 0 · 0 |
| 명제 356 회의 | 관계 0(한 호출이 빈 목록) | 41(호출 36, 139초) |
| 호출 · 시간(회의당) | 2 · 11~112초 | 6~36 · 29~139초 |

옛 경로에만 있던 관계의 상당수는 잡음(엉뚱한 안건 소속, 한 할 일의 다중 대응)이었고, 진짜 손실은 "현황 → 할 일
진행" 처럼 초안이 없으면 매달릴 자리가 없는 연결이다. 요약에 다듬기 결과를 실은 것(켬)과 안 실은 것(끔)은 AMI
여섯 회의에서 0.674 대 0.701(1승 4패 1무, p=0.375)로 가르지 못했다. 회차별 기록·원문 대조는
`~/heymoa-experiments/meeting-modules/validate/app-601-815/`(iterations.md·results.md·read-v*.txt).

## 하지 않는 것

- server·web 코드 수정, 이미 저장된 옛 결과를 새 이름으로 바꾸기
- docs spec 의 어휘(`ELABORATES`·`DEPENDS_ON`·`MEMBER_OF_TOPIC`)에 맞추기 — 실시간 어휘가 정본이다
- 요약이 나무를 쓰게 바꾸기, 다른 회의와의 연결
- `relations/flow.py`·`stage.py`(PR #227 이 고치는 중)
- 유료 eval
