# 골든셋과 Langfuse 데이터셋을 내용 해시로 대조하고, 사라진 케이스는 archive한다

APP-387. `scripts/register_datasets.py`가 upsert만 해서 세 가지가 샌다 — 레포에서 지운
케이스가 Langfuse에 남고, `retrieval` 케이스는 아예 안 올라가고, 케이스를 고치고 안 올려도
아무 신호가 없다. 대조 장치는 부모 APP-292가 고른 것(`audit` → 리포트 → 경고 → `--check`
종료 코드 1)을 그대로 쓴다.

1회차 리뷰가 P1 하나를 냈다 — 조회가 실패하면 등록이 아무것도 안 올린 채 종료 코드 0으로
끝난다. 그 자리는 「조회가 실패했을 때」 절과 순서 8번이 맡는다.

## 지금 실제로 갈려 있다 (읽어서 확인함)

`.env`의 키로 `jp.cloud.langfuse.com`을 읽기만 해서 본 것이다.

| 데이터셋 | 레포 케이스 | Langfuse ACTIVE 아이템 | 상태 |
|---|---|---|---|
| `analysis-golden` | 6 | 6 | 이름은 같다. 내용 대조는 불가능(해시가 metadata에 없다) |
| `chatbot-golden` | 10 | **6** | `meeting-answers-from-current-note` · `meeting-searches-other-notes` · `provider-github-issue-lookup` · `provider-linear-issue-lookup` 넷이 안 올라가 있다 |
| `retrieval-golden` | 1 | 데이터셋 자체가 없음(`NotFoundError`) | `DATASETS`에 없다 |

두 데이터셋 모두 `get_dataset_runs`가 비어 있다. **지금은 과거 실험 결과가 하나도 없어서
아이템을 건드려도 해석이 흔들릴 것이 없다.** 이 이슈를 지금 하는 것이 가장 싸다.

## Langfuse SDK로 무엇이 되는지 (읽고, 한 번 찔러봄)

`langfuse==4.14.1`. 소스는 `.venv/.../langfuse/_client/client.py`.

| 하고 싶은 것 | 되는 방법 | 근거 |
|---|---|---|
| 아이템 목록 | `client.get_dataset(name).items` (페이지네이션은 SDK가 함) | `client.py:2458` |
| 비활성 표시 | `create_dataset_item(..., id=<기존 id>, status=ARCHIVED)` — 같은 id면 upsert | `client.py:3541`, `DatasetStatus`는 `ACTIVE`/`ARCHIVED` 둘뿐 |
| 영구 삭제 | `client.api.dataset_items.delete(id)` — docstring이 "irreversible"이라고 적는다 | `api/dataset_items/client.py:207` |
| 목록에서 status 필터 | **없다.** `list()`에 status 파라미터가 없다 | `api/dataset_items/client.py:141` |

**결정적인 확인을 직접 했다.** `analysis-golden`에 탐침 아이템을 `ARCHIVED`로 넣고
`get_dataset("analysis-golden").items`를 다시 읽었더니 **그 아이템이 안 나왔고 총 개수가 6
그대로였다.** 이어서 **같은 id를 `status=ACTIVE`로 다시 upsert하니 목록이 7로 늘고 그
아이템이 다시 나왔다** — archive는 되돌릴 수 있다. 그 뒤 `dataset_items.delete`로 지워
원상복구했다(총 6 유지).

`DatasetStatus`는 `langfuse.api.commons.types.dataset_status`에 있다.
`langfuse.api.resources...` 경로는 이 버전에 없다(`ModuleNotFoundError`로 확인).

이것이 이 설계의 토대다. `run_experiment`는 `DatasetClient.items`를 그대로 태우므로
(`_client/datasets.py:294` `data=self.items`), **archive만으로 실험에서 빠진다. 삭제할 이유가
없다.** 그리고 archive된 것은 목록에 안 보이므로 같은 동기화를 두 번 돌려도 멱등이다.

## 무엇을 붙이나

```mermaid
flowchart LR
    R["레포 케이스 JSON<br/>`tests/evaluation/{analysis,chatbot,retrieval}/cases/`"] --> H["내용 해시<br/>`case_hash`"]
    H --> S["동기화·대조<br/>`scripts/register_datasets.py`"]
    L["Langfuse ACTIVE 아이템<br/>(`metadata.caseHash`)"] --> S
    S -->|기본| U["upsert / archive"]
    S -->|`--check`| C["리포트 출력 + 갈리면 종료 코드 1"]
    S -->|실험 직전| P["`run_*_eval.py` 사전 점검<br/>갈렸으면 실험을 안 돌린다"]
```

레포가 원본이고 Langfuse가 사본이다. 대조 기준은 **아이템 이름이 아니라
`metadata.caseHash`**다. 이름만 보면 "고치고 안 올린" 상태가 안 보인다 — 성공 기준 1번이
요구하는 것이 정확히 그 상태다.

### 아이템 하나의 metadata

```json
{"why": "...", "caseHash": "<sha256 hex 64자>", "sourceCommit": "<HEAD sha 또는 unknown>"}
```

`caseHash`는 케이스 파일 전체를 정규화한 JSON(`sort_keys=True`, `ensure_ascii=False`,
`separators=(",", ":")`)의 sha256이다. 파일을 다시 포맷하거나 키 순서가 바뀌어도 값이 안
변하고, `why` 한 글자를 고치면 변한다.

**`sourceCommit`은 기록만 하고 대조에 안 쓴다.** 커밋마다 값이 바뀌므로 그것으로 갈림을
판정하면 커밋 하나 할 때마다 전부 갈렸다고 나온다. 되짚기(성공 기준 4번)는 해시가 1차,
커밋이 참고다. git이 없거나 실패하면 `"unknown"`으로 두고 진행한다.

### 세 갈래 판정

```mermaid
flowchart TD
    A[레포 케이스 하나] --> B{Langfuse ACTIVE에<br/>같은 id가 있나}
    B -->|없다| O["`outdated`<br/>올려야 한다"]
    B -->|있다| C{"`metadata.caseHash`가<br/>계산값과 같나"}
    C -->|다르거나 없다| O
    C -->|같다| K["`skipped`"]
    D[Langfuse ACTIVE 아이템] --> E{레포에 같은 이름의<br/>케이스 파일이 있나}
    E -->|없다| X["`extra`<br/>archive 대상"]
    E -->|있다| K
    F["`get_dataset` 실패"] --> V["`unverified`<br/>갈림으로 세지 않는다"]
```

`unverified`를 갈림으로 세지 않는 것은 `drift.DriftReport`가 프롬프트 쪽에서 정한 규칙과
같다. Langfuse 장애를 드리프트로 보고하면 경고를 아무도 안 믿게 된다.

### 조회가 실패했을 때 — 진단은 참고 넘어가고, 쓰기는 안 참는다

**1회차 리뷰가 여기서 P1을 냈고 그 지적이 맞다.** 첫 설계가 `unverified`를 "갈림이 아니다"
하나로만 다뤄서, 등록(쓰기) 경로까지 그 규칙을 물려받았다. 재현 경로는 이렇다.

```mermaid
sequenceDiagram
    participant 사람
    participant 등록 as `_register` → `_sync`
    participant 랑퓨즈 as Langfuse
    사람->>등록: `uv run python -m scripts.register_datasets`
    등록->>랑퓨즈: `get_dataset("analysis-golden")`
    랑퓨즈--x등록: 네트워크·권한 오류
    Note over 등록: `outdated`가 비어서 올릴 것이 없다고 판단
    등록-->>사람: 케이스마다 `같음`, 종료 코드 0
    Note over 사람,랑퓨즈: 아무것도 안 올라갔는데 성공으로 보인다
```

`audit`이 조회 실패에 `SyncReport((), (), 전부)`를 돌려주고(`register_datasets.py:186-188`),
`_sync`가 `name not in report.outdated`만 보고 `같음`을 찍은 뒤 실패 0을 돌려주기
때문이다(`register_datasets.py:256-258`). 실패 은폐다.

**고치는 방향은 "경로마다 다르게 답한다"이다.** 읽기 실패가 해로운 정도가 경로마다 다르다.

| 경로 | `unverified`를 만나면 | 왜 |
|---|---|---|
| `_sync`(등록, 쓰기) | **대조를 포기하고 그 이름을 전부 올린다.** upsert가 멱등이라 이것이 APP-387 이전의 동작이다. archive는 건너뛴다 — 무엇이 남았는지 모르는 채로 지울 수 없다 | 등록의 일은 올리는 것이다. 못 읽었다고 안 올리면 명령이 이름값을 못 한다 |
| `_register`(종료 코드) | **1로 끝난다.** `확인 못 함` 이름과 "삭제 반영을 못 했습니다. 다시 돌리세요"를 찍는다 | 올리기는 했어도 **삭제 반영은 못 했다.** 반쪽 동기화를 0으로 보고하면 같은 은폐가 남는다 |
| `_check`(진단) | 0을 유지한다. `확인 못 함`으로 찍는다 | 장애를 갈림으로 세면 진단이 늑대소년이 된다 |
| `require_synced`(실험 직전) | `True`를 유지하되 **`확인 못 함`을 출력에 찍는다** | 장애 때 실험을 통째로 막지 않는다. 다만 사람이 과금하기 전에 못 봤다는 사실은 봐야 한다 |

읽기와 쓰기가 같이 죽은 경우에는 upsert도 터지므로 `실패` 줄과 함께 종료 코드 1이 된다.
어느 쪽이든 **0으로 끝나지 않는다.**

`_sync`의 반환값이 실패 건수 하나로는 부족해져서 `SyncOutcome(failed: int, unverified:
tuple[str, ...])`(NamedTuple)로 넓힌다. `_register`가 둘을 합산해 종료 코드를 정한다.

## 파일과 배치

`src/heymoa/`는 안 건드린다. 골든셋은 서비스가 런타임에 읽지 않는 eval 자산이라 레이어 안에
들어갈 것이 없고, `scripts/`는 import-linter 계약(`heymoa.*`만 본다) 밖이다.

| 파일 | 무엇 | 칸 |
|---|---|---|
| `scripts/register_datasets.py` (수정) | `retrieval` 데이터셋 추가, `case_hash`, `audit`, archive, `--check`, `require_synced` | 레이어 밖 |
| `scripts/run_analysis_eval.py` (수정) | `run_experiment` 직전 사전 점검 | 레이어 밖 |
| `scripts/run_chatbot_eval.py` (수정) | 같은 사전 점검 | 레이어 밖 |
| `tests/unit/llmops/test_register_datasets.py` (수정) | 아래 테스트 케이스 | — |
| `docs/llmops/eval.md` (수정) | "데이터셋 실행으로 델타를 본다" 절에 동기화 문단 + 표에 `retrieval-golden` 한 줄 | — |

파일을 새로 만들지 않는다. `register_prompts.py`가 등록과 `--check`를 한 파일에 갖는 것과
대칭이고, 지금 100줄이라 다 넣어도 250줄 아래다.

### 왜 앱 안의 주기 점검을 안 만드나

APP-292는 장치를 둘 걸었다 — 서비스 안의 주기 `watch`와 `--check` CLI다. 여기서는 `--check`
쪽만 가져온다. **서비스는 데이터셋을 런타임에 한 번도 안 읽는다.** 안 읽는 것을 서비스가
주기로 감시하면 eval 자산이 서빙 경로에 올라오고, 경고가 떠도 그 프로세스에서 할 수 있는
일이 없다. 대신 그 자리를 **실험 직전 사전 점검**이 맡는다 — 갈린 데이터가 실제로 해를
끼치는 유일한 순간이 거기다.

## 순서

각 단계는 앞 단계의 판정 명령이 통과해야 다음으로 간다.

```mermaid
flowchart LR
    A["1. `case_hash` +<br/>`retrieval` 데이터셋"] --> B["2. `audit` 리포트"]
    B --> C["3. archive 반영"]
    C --> D["4. `--check` CLI"]
    D --> E["5. 실험 직전 사전 점검"]
    E --> H["8. 조회 실패 때<br/>등록이 안 침묵하게"]
    H --> F["6. 실물 Langfuse에<br/>한 번 올리고 확인"]
    F --> G["7. `eval.md` 문단"]
```

8번은 1회차 리뷰 뒤에 붙은 단계라 번호가 뒤에 있고 자리는 6번 앞이다. 실물에 올리기 전에
쓰기 경로가 침묵하지 않는 것을 먼저 확인해야 한다.

| # | 무엇 | 무엇으로 판정하나 |
|---|---|---|
| 1 | `case_hash(raw) -> str`, `_retrieval_payload`, `DATASETS`에 `retrieval-golden` 추가. `_upsert_item`이 metadata에 `caseHash`·`sourceCommit`을 싣는다 | `uv run pytest tests/unit/llmops/test_register_datasets.py -v`가 케이스 1·2·7·8·9로 통과 |
| 2 | `SyncReport(outdated, extra, unverified)`와 `audit(client, dataset) -> SyncReport`. 어떤 예외도 밖으로 안 낸다. 갈렸으면 `logger.warning` | 같은 파일 케이스 3·4·5 통과 |
| 3 | `_archive(client, dataset, item)` — 기존 `input`·`expected_output`·`metadata`를 그대로 되돌려 넣고 `status=ARCHIVED`, metadata에 `archivedReason`을 더한다. **`dataset_items.delete`를 부르지 않는다** | 케이스 6·10 통과 |
| 4 | `--check`: 아무것도 안 쓰고 이름별로 `올려야 함`/`지워야 함`/`같음`/`확인 못 함`을 찍는다. `outdated`나 `extra`가 있으면 종료 코드 1 | 케이스 11·12 통과 + `uv run python -m scripts.register_datasets --check`가 키 없는 환경에서 "키가 없습니다"로 종료 코드 0 |
| 5 | `require_synced(client, dataset) -> bool`을 `run_analysis_eval` · `run_chatbot_eval`이 `run_experiment` 직전에 부른다. `False`면 무엇이 갈렸는지 찍고 실험을 안 돌린다 | 케이스 13·14 통과 |
| 6 | 실물에 한 번 돌린다. `--check`로 갈림을 먼저 보고, 올린 뒤 다시 `--check` | `uv run python -m scripts.register_datasets --check` → 종료 코드 1 + chatbot 4건이 `올려야 함`. 등록 후 같은 명령이 종료 코드 0. `retrieval-golden`이 UI에 생긴다 |
| 7 | `eval.md`에 동기화 문단(해시 대조·archive·사전 점검)과 표에 `retrieval-golden` 줄 | `uv run pytest tests/unit/rules -q` |
| 8 | `_sync`가 `SyncOutcome(failed, unverified)`를 돌려주고 `unverified` 이름을 전부 올린다(archive는 건너뛴다). `_register`가 `unverified`가 있으면 이름과 안내를 찍고 1로 끝낸다. `require_synced`는 `확인 못 함`을 찍고 `True`를 유지한다. 기존 `reg._sync(...) == 1` 단언 둘(`test_register_datasets.py:296`·`:349`)은 `.failed == 1`로 바꾼다 | 케이스 15·16·17 통과 + `uv run pytest tests/unit/llmops -q` 전체 초록 |

마지막에 `harness/current/bin/checks`.

`retrieval-golden`에는 실험 러너가 없다. `tests/evaluation/retrieval/test_quality.py`가
`-m eval` pytest로 도는 것이 유일한 소비처다. 이 이슈에서 러너를 만들지 않는다 — 이슈가
요구하는 것은 "올라간다"까지다.

## 테스트 케이스

전부 가짜 클라이언트로 돈다. 실제 Langfuse를 부르지 않는다.

| # | 무엇을 넣나 | 무엇이어야 하나 |
|---|---|---|
| 1 | 케이스 하나를 올린다 | metadata에 `caseHash`가 64자 hex로 들어간다 |
| 2 | 같은 dict를 키 순서만 바꿔 `case_hash`에 넣는다 | 두 해시가 같다 |
| 3 | Langfuse 아이템의 `caseHash`가 계산값과 같다 | `outdated`가 비고 `create_dataset_item`이 한 번도 안 불린다 |
| 4 | 아이템 metadata에 `caseHash` 키가 아예 없다 (**지금 실물이 이 상태다**) | `outdated`에 그 이름이 든다 |
| 5 | `get_dataset`이 예외를 던진다 | `audit`이 예외를 안 내고 그 데이터셋 전체가 `unverified`, `outdated`·`extra`는 빈다 |
| 6 | Langfuse에만 있는 ACTIVE 아이템이 하나 있다 | `extra`에 들고, archive 호출의 `input`·`expected_output`이 **기존 값 그대로**다 (`None`으로 덮이지 않는다) |
| 7 | `retrieval` 케이스 payload | `input`만으로 `notes`·`outsideNotes`·`queries`·`boundaryQuery`가 전부 복원된다 |
| 8 | `retrieval` 케이스 expected | 질문 10개의 기대 노트 id가 다 들어 있다 |
| 9 | `DATASETS`의 `cases` 경로 집합 | `tests/evaluation/*/cases` 디렉터리 전부와 같다. **키 없이 도는 회귀 방지 검사다** — `retrieval`이 빠졌던 것이 이 검사가 없어서다 |
| 10 | archive 경로 전체 | `dataset_items.delete`가 한 번도 안 불린다 |
| 11 | `--check`에 갈린 것이 있다 | 종료 코드 1이고 `create_dataset_item`이 안 불린다 |
| 12 | `--check`에 `unverified`만 있다 | 종료 코드 **0**이다 (장애를 갈림으로 안 센다) |
| 13 | `require_synced`가 갈린 데이터셋을 본다 | `False`를 돌려주고 갈린 이름이 출력에 있다 |
| 14 | `require_synced`가 맞는 데이터셋을 본다 | `True` |
| 15 | `get_dataset`이 예외를 던지는 클라이언트로 `_sync`를 돌린다 | 케이스 **전부**가 `create_dataset_item`으로 올라가고, `_archive`는 한 번도 안 불린다 |
| 16 | 같은 클라이언트로 `_register`를 돌린다 | 종료 코드 **1**이고, 출력에 `확인 못 함`과 다시 돌리라는 안내가 있다 |
| 17 | 같은 클라이언트로 `require_synced`를 돌린다 | `True`를 유지하면서 출력에 `확인 못 함`이 있다 |

정상 경로는 3·14뿐이고 나머지가 전부 실패·경계 경로다. **5·6·12·15·16이 이 설계의
핵심**이다 — 5·12는 Langfuse 장애를 드리프트로 오인하지 않는 것이고, 6은 archive가 데이터를
지우지 않는다는 것을 지키고, **15·16이 그 관용이 쓰기 경로로 새지 않는다는 것을 지킨다.**
15가 없으면 조회 장애 때 등록이 아무것도 안 올리고, 16이 없으면 그것이 종료 코드 0으로
보고된다.

## 검토한 대안

| 대안 | 왜 안 골랐나 |
|---|---|
| **레포에 없는 아이템을 `dataset_items.delete`로 지운다** | SDK docstring이 "and all its run items. This action is irreversible"라고 적는다. 과거 실험 결과가 같이 날아가서 이슈의 "조심할 것"과 정면으로 어긋난다. archive로 목적이 다 달성된다(찔러봐서 확인) |
| **레포에 없는 아이템을 그냥 둔다 (지금)** | 성공 기준 2번이 안 된다. `run_experiment`가 `items` 전체를 태우므로 지운 케이스가 계속 과금되고 점수에 섞인다 |
| **이름만 대조한다 (해시 없이)** | 성공 기준 1번("고치고 안 올린 채 두면")이 안 잡힌다. 지금 `analysis-golden`이 정확히 그 사각지대다 — 이름 6개가 다 맞아서 무사해 보인다 |
| **`sourceCommit`으로 갈림을 판정** | 커밋마다 값이 달라져서 매 커밋 전부 갈림이 된다. 내용이 안 바뀌었는데 우는 경고는 안 보게 된다 |
| **CI에서 `--check`를 돌린다** | CI에 Langfuse 키가 없다. 키가 없으면 조용히 통과해서 APP-277과 같은 "도는 줄 알면서 안 도는" 상태가 된다. 키를 넣는 것은 별개 결정이고 이 이슈보다 크다 |
| **`deploy.sh`에 `register_datasets`를 붙인다** | 골든셋은 eval 자산(`LANGFUSE_ENVIRONMENT=eval`)이고 프로덕션 배포와 아무 상관이 없다. 붙이면 eval 데이터 문제로 프로덕션 배포가 멈춘다 |
| **서비스 안에 주기 점검(`drift.watch`의 데이터셋 판)** | 서비스가 데이터셋을 안 읽는다. 경고를 봐도 그 프로세스가 할 일이 없고, eval 자산이 서빙 경로에 올라온다 |
| **`run_*_eval.py`가 갈렸으면 자동으로 올리고 실험을 계속** | 실험을 돌리려던 사람이 모르는 사이에 archive가 일어난다. 되돌릴 수는 있지만 조용한 쓰기다. 멈추고 명령을 알려주는 편이 싸다 |
| **`drift.py`에 데이터셋 대조를 같이 넣는다** | `drift.py`는 `PromptSource`를 받는 infrastructure 모듈이다. 데이터셋은 파일 시스템과 eval 자산이라 바뀌는 이유가 다르고, infrastructure가 `tests/`를 알게 된다 |
| **케이스마다 버전 필드를 손으로 적는다** | 사람이 기억해야 하는 것을 하나 더 늘린다. 이 이슈가 없애려는 문제 그 자체다 |
| **조회가 실패하면 `audit`이 예외를 밖으로 낸다** (8번의 대안) | 그러면 `--check`와 실험 직전 점검까지 죽는다. 장애 때 실험이 통째로 멈추는 것은 이 이슈가 피하려던 쪽이다. 관용은 진단 경로에 남기고 쓰기 경로만 엄하게 한다 |
| **조회가 실패하면 등록이 아무것도 안 하고 1로 끝난다** (8번의 대안) | 종료 코드는 정직해지지만 등록이 이름값을 못 한다. 읽기만 죽고 쓰기는 사는 장애(권한·타임아웃)에서 upsert는 멀쩡히 된다. 올릴 수 있는 것은 올리고, 못 한 것(삭제 반영)만 종료 코드로 말한다 |
| **`unverified`도 upsert하고 종료 코드는 0으로 둔다** (8번의 대안) | 삭제 반영이 빠진 반쪽 동기화를 성공으로 보고한다. 1회차 리뷰가 잡은 것과 같은 종류의 은폐다 |

## 내가 찾은 이 설계의 구멍

- **`--check`를 아무 파이프라인도 안 부른다.** 실질 방어선은 실험 직전 사전 점검 하나다.
  실험을 안 돌리고 Langfuse UI에서 데이터셋만 들여다보는 사람은 갈린 상태를 여전히 모른다.
- **archive된 아이템은 목록에 안 나온다.** 멱등성은 여기서 오지만, 대가로 **`--check`가
  "무엇이 archive됐는지"를 못 보여준다.** 되살리기 자체는 된다(케이스 파일을 되돌리고 다시
  올리면 upsert가 `ACTIVE`로 되돌린다 — 실물에서 확인했다). 못 보는 것은 **무엇을 되살려야
  하는지**다. 그건 git log로 찾는 수밖에 없다.
- **archive 시 기존 `input`을 되돌려 넣는 것이 무겁다.** 큰 케이스(`long-commerce-release`는
  11.7KB)를 통째로 다시 올린다. 드문 경로라 받아들이지만, `create_dataset_item`이 부분
  업데이트를 지원하지 않는 것을 우회하는 것이다.
- **해시가 payload가 아니라 케이스 파일 전체를 본다.** `why`만 고쳐도 갈림이 된다. 의도한
  것이지만(metadata에도 `why`가 올라가니까), "설명만 고쳤는데 왜 다시 올려야 하나"는 불평이
  나올 수 있다.
- **`sourceCommit`은 skip 경로에서 안 갱신된다.** 해시가 같으면 upsert를 건너뛰므로, 커밋
  값은 그 내용을 **처음 올린** 시점을 가리킨다. 되짚기 용도로는 그게 맞지만 "최근에 언제
  돌렸나"는 알려주지 않는다.
- **여러 사람이 동시에 돌리면** 한쪽이 올리는 사이 다른 쪽이 archive할 수 있다. 지금 이
  레포를 돌리는 사람은 한 명이라 받아들인다.
- **조회 장애 때 등록이 전부 다시 올린다(8번).** 갈리지 않은 케이스까지 upsert가 나가서
  요청 수가 케이스 수만큼 늘고, 아이템의 `sourceCommit`이 그때 HEAD로 덮인다. 드문 경로라
  받아들이지만 "해시가 같으면 안 올린다"는 평소 규칙이 그 순간에는 깨진다.
- **`_register`가 1로 끝나는 이유가 둘이 됐다(8번).** `실패`(올리기가 터짐)와
  `확인 못 함`(삭제 반영을 못 함)이 같은 종료 코드다. 무엇인지는 출력 줄로만 갈린다.
  `register_prompts`의 배포 계약(1/2)과 달리 이 스크립트는 사람이 손으로 돌리는 것이라
  코드를 쪼개지 않는다.
- **`require_synced`는 조회 장애 때 여전히 실험을 통과시킨다(8번에서도 안 바꿨다).**
  그 실험은 갈린 데이터로 돌 수 있다. 대신 `확인 못 함`을 찍어 사람이 보게만 한다.
  막는 쪽으로 바꾸면 Langfuse가 흔들릴 때마다 eval이 통째로 멈춘다.

**못 찾은 자리:** `run_experiment`가 실행 도중 아이템 목록을 다시 읽는지(즉 실험 중에
archive하면 무슨 일이 벌어지는지)는 `datasets.py:294`가 `self.items`를 쓰는 것만 보고
판단했다. 동시 실행을 실제로 만들어보지 않았다.

## 확인 못 한 것

- **`retrieval-golden` 데이터셋을 아직 안 만들었다.** 지금은 `NotFoundError`다. 순서 6번에서
  실제로 만들어 확인한다.
- Langfuse UI에서 archive된 아이템이 어떻게 보이는지(숨는지, 회색으로 남는지) 안 봤다.
- 사전 점검이 붙은 `run_*_eval.py`를 끝까지 안 돌려봤다. LLM 호출이라 과금되고, 설계
  단계에서 확인할 것이 사전 점검의 분기뿐이라 그건 단위 테스트로 본다.
- **실제 Langfuse 장애를 만들어보지 않았다.** 8번의 재현은 가짜 클라이언트(`fails=True`)로만
  본다. 읽기만 죽고 쓰기는 사는 장애가 실제로 어떤 예외로 오는지(권한 오류인지 타임아웃인지)
  는 확인 못 했다. 그래서 예외 종류로 갈리지 않고 "조회가 실패했다" 하나로만 다룬다.
- 새 데이터셋을 `create_dataset` 직후 `get_dataset`으로 읽을 때 즉시 보이는지(반영 지연이
  있는지) 안 봤다. 지연이 있으면 첫 실행이 전부 `확인 못 함`으로 1이 되고, 다시 돌리면 0이
  된다. 되돌릴 것이 없는 실패라 그대로 둔다.
