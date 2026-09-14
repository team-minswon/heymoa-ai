# 코드 스멜 리뷰 1회차 (e0476d86)

사용자 요청으로 벤치마크 코드를 펼쳐 스멜을 점검한 기록이다. Codex 가 세 범위(core·grading·lanes)를 읽기 전용으로 리뷰했다. 기계 측정(파일 250줄·함수 30줄·폴더 8개·분사형 이름·가져가는 곳 없는 공개면)은 세션이 따로 돌렸다. 정리는 세 물결로 나눈다: 1차 chat·meeting/project·core·report 병렬, 2차 claims-grade·review-queue, 3차 cli·adapters 분리와 이름 일괄 정리.

## core

HEAD `e0476d86`과 일치했습니다. `dev...HEAD` 기준 34개 파일, `+2168/-303`입니다.

```mermaid
flowchart LR
    C[제품 분류기] --> P[제품 apply_run]
    P --> S[서버 적용 규칙]
    S --> N[다음 Snapshot]

    C --> B[벤치마크 ProposalLedger]
    B -->|근사 규칙 복제| M[목 Snapshot]

    style B fill:#ffcccc,stroke:#cc0000
```

## 높음

- `benchmarks/experiment/adapters.py:190,198-200,256` · 불필요한 반복/규칙 복제 · `feed_proposals=true`이면 제품의 `apply_run` 대신 별도 근사 원장이 변경 규칙을 적용하므로, 서버의 판·충돌·인용 규칙이 바뀌면 다음 배치가 제품과 다른 명제를 보고도 실험은 정상 완료됩니다 · 제품 적용 경계를 실행하거나, 이 실험을 단일 배치 측정으로 제한해 복제 규칙을 제거해야 합니다.
- `benchmarks/datasets/fingerprint.py:29-31,48-53` · 자기 보고 신뢰 · 실제 `store` 본문이 바뀌고 커밋된 `content_sha`가 그대로이면 같은 지문이 나오며, `benchmarks/experiment/execute.py:96-99`가 이를 그대로 기록하고 `benchmarks/storage/s3.py:63-69`는 기존 스냅숏을 재사용합니다 · 실행 직전에 실제 케이스 본문을 해시해 색인과 대조해야 합니다.
- `benchmarks/storage/archive.py:97-99,203-228` · 실패 은폐 · manifest가 가리키는 카세트가 로컬에 없어 `missing_cassettes`에 들어가도 `is_stored=True`가 되고, `benchmarks/storage/commands.py:70-74`가 성공한 실험을 exit 0으로 반환합니다 · `is_stored`에 `not missing_cassettes`를 포함해 불완전한 보관을 실패로 처리해야 합니다.
- `benchmarks/cli.py:303,348,361,369` · 예외 격리 누락 · 없는 실험 정의로 `run`하거나 깨진 `--notes`로 `report/publish`하면 예외가 각 명령의 `try` 밖에서 발생해 약속된 exit 2 대신 traceback으로 종료됩니다 · 입력 읽기와 결과 쓰기까지 handler별 예외 경계 안으로 옮기거나 `main`에 공통 CLI 오류 경계를 두어야 합니다.

## 중간

- `benchmarks/budget/reading.py:35-42` · 파싱 규약 불일치 · SSE 첫 사건이 `(model-a, provider-a)`, 마지막 사건이 `model-b`만 가지면 존재하지 않는 `(model-b, provider-a)`를 기록합니다 · 사건별 모델/provider 쌍을 유지하고 마지막 유효한 한 쌍을 선택해야 합니다. 실제 gateway가 이런 사건을 내는지는 미확인입니다.
- `benchmarks/storage/s3.py:101-119`, `benchmarks/storage/archive.py:235-241` · 부분 성공 정보 소실 · 파일 하나가 실패하면 같은 묶음에서 성공한 `StoredObject` 목록도 `UploadError`와 함께 버려져, 영수증이 실제로 올라간 객체 버전을 기록하지 못합니다 · `UploadError`에 성공·실패 목록을 함께 담거나 업로드 결과 객체로 반환해야 합니다.
- `benchmarks/cli.py:1,47-100,368-411`, `benchmarks/experiment/adapters.py:1-376` · 크기 · 주석·docstring 제외 각각 337줄·268줄이며, `main`과 `_run`도 30줄을 넘지만 분리하지 않은 이유가 없습니다 · CLI 명령별 handler/parser와 workflow별 adapter 모듈로 나누고 등록부만 남겨야 합니다.
- `benchmarks/datasets/card.py:30-33,56-58`, `benchmarks/storage/archive.py:244-263` · 같은 개념의 규칙 불일치 · `Access.INTERNAL`은 비공개 결과 버킷 보관을 허용하지만 `redistributable` 설명은 거짓이면 원격에 올리지 않는다고 하고, 보관 코드는 값을 읽지 않습니다 · `redistributable`을 공개 재배포 여부로 명확히 고치고 비공개 보관 정책은 별도 이름으로 표현해야 합니다.
- `benchmarks/cassette/transport.py:126-144,167-168` · 플래그 인자 · `_RecordTransport`가 `saves` 값에 따라 기록 transport와 live transport 역할을 동시에 수행합니다 · 저장하는 transport와 통과시키는 transport를 분리하거나 저장 전략을 주입해야 합니다.

## 낮음

- `benchmarks/server/transport.py:45-46` · 쓰지 않는 인자 · `_no_proposals`가 `note_id`를 받지만 사용하지 않아 callback 계약이 실제 필요보다 넓습니다 · 기본값일 때 callback을 호출하지 않는 분기로 바꾸거나 의미 있는 조회 객체로 계약을 좁혀야 합니다.
- `benchmarks/experiment/adapters.py:48`, `benchmarks/storage/archive.py:28,57`, `benchmarks/experiment/execute.py:1` · 이름 · `Loaded`, `Connect`, `Snapshot`, `execute.py`는 역할이 불명확하거나 역할 명사가 아닙니다 · 각각 `LoadedCases`, `ClientFactory`, `DatasetSnapshotStatus`, `runner.py`처럼 책임이 드러나는 이름으로 좁혀야 합니다.

## 가장 먼저 고칠 셋

1. 근사 `ProposalLedger`를 통한 제품 규칙 복제 제거
2. 실제 데이터 본문과 `content_sha`의 실행 전 대조
3. 누락 카세트를 성공으로 판정하는 `Receipt.is_stored` 수정

`git diff --check`와 대상 범위 Ruff 검사는 통과했습니다. 읽기 전용 환경이라 테스트 실행은 하지 않았습니다.

## grading

HEAD `e0476d86` 기준으로 읽기 전용 검토했습니다. `benchmarks/review` 디렉터리는 존재하지 않습니다. `code-review` 스킬의 반복 결함·공개면 검사를 함께 적용했습니다.

```mermaid
flowchart LR
    G[grade] --> J[기존 Judge]
    C[claims 판정 구현] -. 호출 없음 .-> X[발행 시 claims는 항상 빈 값]
    R[report] --> A[Alignment 차이 규칙]
    P[publish] --> A
    P --> D[별도 Difference·선언 규칙]
    D --> E[report와 다른 판정]
    style X fill:#f99
    style E fill:#f99
```

## 높음

- `benchmarks/grading/claims/tasks.py:110`, `benchmarks/grading/claims/pairs.py:39`, `benchmarks/report/claim_metrics.py:60`, `benchmarks/report/publication.py:318` · 쓰는 곳 없는 구현 · 주장 분해·라벨·짝비교·지표 약 1천 줄을 구현했지만 실제 `grade`가 호출하지 않고 발행은 항상 `claims=()`를 넣습니다 · 채점·저장·발행까지 연결하거나 연결 이슈 전에는 구현을 제거합니다.
- `benchmarks/report/alignment.py:19`, `benchmarks/report/publication.py:56`, `benchmarks/report/publication.py:143` · 같은 규칙 두 벌 · 비교 차이와 선언 허용 규칙이 중복되어 `INPUT`의 정책 차이는 `report`에서는 선언됨, `publish`에서는 선언 밖으로 판정되고 `served` 차이는 발행에서 사라집니다 · `Alignment` 결과를 `Publication`도 그대로 사용하고 중복 `Difference`·`_DECLARED`·`_COMPARED`를 없앱니다.

## 중간

- `benchmarks/grading/claims/prompts/relation-kinds.yaml:2` · 제품 코드와 벤치마크 사이 규칙 복사 · 관계 이름·버전·끝점 방향을 domain과 다시 적었고 테스트도 버전만 대조해 label·방향이 달라도 통과합니다 · domain에서 이름·버전·허용 끝점을 가져오고 판정자 전용 설명만 YAML에 둡니다.
- `benchmarks/grading/judge.py:37`, `benchmarks/grading/judge.py:55`, `benchmarks/grading/claims/tasks.py:187` · 조립·파서 중복 · 구조화 출력 설정과 `parsed`/`parsing_error` 해석이 두 벌이라 provider 응답 규약 변경 시 두 경로를 함께 고쳐야 합니다 · 구조화 호출과 응답 파싱을 하나의 generic 판정 경계로 합칩니다.
- `benchmarks/grading/verification.py:1`, `benchmarks/report/metrics.py:1` · 파일 크기 · 주석·docstring 제외 각각 약 294줄·255줄인데 250줄 초과 사유가 없습니다 · 검증 주입/실행/기록과 구조·품질·비용 지표를 역할별 모듈로 나누거나 유지 이유를 코드 옆에 남깁니다.
- `benchmarks/grading/subjects.py:24`, `benchmarks/grading/verification.py:213`, `benchmarks/report/publication.py:220`, `benchmarks/report/render.py:12`, `benchmarks/report/research_markdown.py:221`, `benchmarks/report/research_markdown.py:324` · 함수 크기 · 코드 기준 30줄을 넘는 함수들이 조립·검증·렌더링의 여러 단계를 한 몸에 갖고도 이유가 없습니다 · 입력 준비, 판정 실행, 결과 조립, 절 렌더링으로 분리합니다.
- `benchmarks/grading/rule_checks.py:1`, `benchmarks/report/research_markdown.py:1` · 폴더 크기 · 신규 파일로 `benchmarks/grading` 직속 9개, `benchmarks/report` 직속 10개가 되어 8개 선을 넘었지만 배치 이유가 없습니다 · `claims`, `comparison`, `publication`처럼 실제 변경 이유가 같은 하위 패키지로 묶습니다.
- `benchmarks/grading/run.py:142`, `benchmarks/grading/run.py:179`, `benchmarks/grading/run.py:227` · 플래그 인자 · `Mode` 하나가 live/record/replay의 transport 생성·예산·녹음 동작을 계속 분기시킵니다 · 실행 모드별 진입점이나 주입 가능한 transport 전략으로 분리합니다.
- `benchmarks/report/publication.py:76` · 조정 값 상수화 · 보고서 예시를 모든 등급에서 하나씩 뽑는 정책이 `_GRADES_SHOWN`에 고정되어 변경마다 배포가 필요합니다 · 보고서 설정 YAML의 예시 등급·개수 정책으로 옮깁니다.

## 낮음

- `benchmarks/grading/claims/pairs.py:18`, `benchmarks/grading/claims/tasks.py:51`, `benchmarks/grading/claims/templates.py:16`, `benchmarks/report/alignment.py:15` · 가져가는 곳 없는 `__all__` · `PairOutcome`, `Claim`, `JudgeAnswer`, `RelationKindText`, `Difference`를 외부에서 import하는 곳이 없습니다 · 실제 소비자가 생길 때까지 공개 목록에서 뺍니다.
- `benchmarks/report/alignment.py:58`, `benchmarks/report/publication.py:198`, `benchmarks/report/publication.py:210` · 같은 개념 두 이름·형용사 메서드 · `undeclared`는 위치마다 반환형이 다르고 같은 “미해석 지표”가 `uninterpreted`와 `uninterpreted_measures`로 갈립니다 · `undeclared_differences`, `uninterpreted_measures`처럼 역할과 반환값이 드러나는 한 어휘로 맞춥니다.
- `benchmarks/grading/verification.py:165`, `benchmarks/grading/verification.py:179`, `benchmarks/grading/verification.py:184` · 쓰지 않는 인자·내부 공개면 · 세 주입 함수가 `case`/`session`을 버리고 `load_anchors`, `mean_grade`, `invent_in_answer`, `drop_corrections`는 내부 전용인데 `_`가 없습니다 · 필요한 context만 받는 주입 타입으로 좁히고 내부 함수에는 `_`를 붙입니다.

미확인: 없습니다.

가장 먼저 고칠 셋은 다음입니다.

1. 죽어 있는 claims 판정 경로를 실제 채점·발행에 연결하거나 제거
2. `Alignment`를 report/publish의 유일한 차이 판정 정본으로 통합
3. 관계 종류의 이름·버전·끝점 규칙을 domain 한 곳에서 공급하도록 통합

## lanes

HEAD `e0476d86`의 지정 범위를 `dev...HEAD` diff 우선으로 검토했습니다. 파일은 수정하지 않았습니다.

```mermaid
flowchart LR
    F[TurnFailed 발생] --> R[failed가 든 TurnRun 기록]
    R --> C{check_case}
    C -->|failed·ok를 확인하지 않음| S[규칙 SATISFIED 가능]
    style S fill:#ffcccc,stroke:#cc0000

    P[제품 container 조립] --> U[제품 use case]
    B[벤치마크 run 조립] --> U
    P -. 변경 시 별도 수정 .-> B

    SR[서버 적용 규칙] -. 수동 복사 .-> L[벤치마크 근사 원장]
```

## 높음

- [benchmarks/chat/rules.py:55](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/chat/rules.py:55), [benchmarks/chat/run.py:70](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/chat/run.py:70) · 실패 은폐 · 필수 도구를 호출한 뒤 `TurnFailed`가 발생하면 `failed`가 기록되어도 `check_case`가 이를 보지 않아 `SATISFIED`를 낼 수 있습니다 · 고치는 방향: 판정 전에 행의 `ok`와 각 `TurnRun.failed`를 검사해 실패 행 전체를 미적용 또는 위반으로 처리합니다.

- [benchmarks/chat/expectations.py:124](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/chat/expectations.py:124), [benchmarks/chat/expectations.py:146](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/chat/expectations.py:146) · 파싱 규약/실패 은폐 · `{"turn": 1, "ordered_tool": [...]}`처럼 내부 키에 오타가 나면 빈 기대값으로 읽혀 실행 기록이 없어도 통과합니다 · 고치는 방향: 세 기대 모양을 `extra="forbid"`인 판별 유니온으로 검증하고 빈 판정 조건도 거절합니다.

- [benchmarks/chat/rules.py:131](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/chat/rules.py:131) · 탐욕적 매처 · 넓은 기대 `{x:1}`와 좁은 기대 `{x:1,y:2}`가 있을 때 좁은 실제 호출을 먼저 소비해, 올바른 일대일 대응이 존재해도 위반으로 판정합니다 · 고치는 방향: 기대를 구체성 순으로 매칭하거나 이분 매칭으로 전체 대응 가능성을 판정합니다.

- [benchmarks/live/ledger.py:3](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/live/ledger.py:3), [benchmarks/live/ledger.py:91](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/live/ledger.py:91) · 대역의 규칙 복사 · revision 증가·닫힘·인용 위치·배치 원자성을 서버 규칙에서 옮겨 적어 서버가 바뀌면 벤치마크가 다른 최종 상태를 채점합니다 · 고치는 방향: 서버 계약 실행 결과를 주입하고, 근사 원장은 비게이팅 지표로 분리하거나 공유 가능한 계약 상태 전이 하나만 사용합니다.

## 중간

- [benchmarks/chat/run.py:125](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/chat/run.py:125), [benchmarks/meeting/run.py:62](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/meeting/run.py:62), [benchmarks/project/run.py:48](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/project/run.py:48) · 제품과 벤치마크의 조립·순서 중복 · 제품 container의 도구 의존 조립과 프로젝트 관계 생성 조건을 다시 구현해 새 의존이나 순서 변경 때 두 경로를 함께 고쳐야 합니다 · 고치는 방향: 교체할 port만 받는 공용 core builder/use case 진입점을 만들고 제품과 벤치마크가 함께 호출합니다.

- [benchmarks/chat/doubles.py:199](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/chat/doubles.py:199), [benchmarks/chat/doubles.py:211](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/chat/doubles.py:211) · 첫 매치 규약의 모호성 · `attempt=None`인 일반 stub이 앞에 있으면 뒤의 `attempt=2` stub은 두 번째 요청에서도 도달하지 못합니다 · 고치는 방향: 겹치는 stub을 로딩 시 거절하거나 project·attempt가 구체적인 후보를 우선합니다.

- [benchmarks/meeting/case.py:75](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/meeting/case.py:75) · 파서 두 벌 · smoke 테스트의 `load_input`과 발화 시각·고정 ID·proposal 참조 조립을 그대로 복사해 두 입력 경로가 갈릴 수 있습니다 · 고치는 방향: 이 변환을 비테스트 공용 fixture reader 하나로 두고 smoke와 벤치마크가 함께 사용합니다.

- [benchmarks/project/cases.py:43](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/project/cases.py:43), [benchmarks/project/cases.py:78](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/project/cases.py:78) · 검증 없는 기대값 공개면 · 프로젝트 기대값만 원시 `dict`로 흘러 중첩 키 오타나 누락이 로딩이 아니라 채점 중 `KeyError`로 드러납니다 · 고치는 방향: relation·summary 기대를 각각 strict 모델로 읽고 규칙에는 검증된 타입만 넘깁니다.

- [benchmarks/chat/case.py:151](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/chat/case.py:151), [benchmarks/chat/doubles.py:77](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/chat/doubles.py:77), [benchmarks/chat/run.py:97](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/chat/run.py:97), [benchmarks/chat/run.py:198](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/chat/run.py:198), [benchmarks/meeting/case.py:75](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/meeting/case.py:75), [benchmarks/meeting/expectations.py:157](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/meeting/expectations.py:157) · 함수 크기 · 주석·docstring을 제외해도 각각 30줄을 넘으며 분할하지 않은 이유가 없어 파싱·조립·이벤트 축약·판정 변경이 한 함수에 모입니다 · 고치는 방향: 하위 값 파서, 의존 조립, 이벤트 축약, 규칙별 판정을 역할 단위 함수로 분리합니다.

- [benchmarks/chat/doubles.py:122](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/chat/doubles.py:122), [benchmarks/chat/doubles.py:287](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/chat/doubles.py:287) · 조정 값 하드코딩 · 노트 간격 `30000ms`와 검색어 최소 길이 `2`가 대역 동작을 바꾸지만 설정이나 데이터셋에 없습니다 · 고치는 방향: 벤치마크 설정 또는 데이터셋 카드의 명시적 정책 값으로 옮깁니다.

## 낮음

- [benchmarks/meeting/expectations.py:19](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/meeting/expectations.py:19), [benchmarks/meeting/outputs.py:14](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/meeting/outputs.py:14), [benchmarks/project/run.py:32](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/project/run.py:32) · 사용처 없는 공개면 · `EvaluationExpectation` 등 네 타입, `ProducedCluster/Context/Paragraph`, `ProjectRelationGenerator`는 모듈 밖 import가 없는데 `__all__`에 공개되어 있습니다 · 고치는 방향: 재수출에서 빼고 내부 이름으로 바꾸거나 실제 외부 사용처만 공개합니다.

- [benchmarks/live/checks.py:83](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/live/checks.py:83), [benchmarks/live/ledger.py:146](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/live/ledger.py:146), [benchmarks/meeting/rules.py:119](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/meeting/rules.py:119), [benchmarks/meeting/subjects.py:149](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/meeting/subjects.py:149), [benchmarks/project/relation_rules.py:60](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/project/relation_rules.py:60) · 형용사·분사 메서드명 · `_unreadable`, `_updated`, `_cited`, `_closed`, `emitted`는 반환 역할이 이름에 드러나지 않습니다 · 고치는 방향: `unreadable_reason`, `apply_update`, `iter_cited_outputs`, `close_suffix`, `relations_for`처럼 역할을 붙입니다.

- [benchmarks/live/checks.py:1](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/live/checks.py:1), [benchmarks/chat/rules.py:1](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/chat/rules.py:1), [benchmarks/meeting/case.py:1](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/meeting/case.py:1), [benchmarks/project/cases.py:1](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/project/cases.py:1) · 같은 개념의 두 이름 · lane별 판정 파일이 `checks`/`rules`, 케이스 파일이 `case`/`cases`로 갈려 이름만으로 같은 역할을 찾기 어렵습니다 · 고치는 방향: 각각 하나의 역할 명사로 통일합니다.

미확인 항목은 없습니다.

가장 먼저 고칠 셋은 다음입니다.

1. 실패한 채팅 행의 성공 판정 차단
2. 채팅 기대값 strict 파서 도입
3. 순서 없는 호출의 탐욕적 매칭 교체
