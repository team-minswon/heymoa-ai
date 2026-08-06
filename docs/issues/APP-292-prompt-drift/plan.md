# 코드 프롬프트와 Langfuse production이 갈리면 로그로 드러낸다

APP-292. `prompts.yml`을 고치고 `register_prompts`를 안 돌린 채 배포하면 모델이 옛 지시로
계속 도는데 아무 신호가 없다. 그 상태를 **주기 점검이 WARNING 한 줄로** 드러내게 한다.
기동은 막지 않는다.

## 이슈 본문과 코드가 다른 자리

이슈는 "`scripts/register_prompts.py`가 그 자리를 메우지만 **사람이 기억해야 한다**"고
적었지만, 코드는 이미 다르다. `deploy/deploy.sh:142`가 헬스체크 뒤에 `register_prompts`를
부르고 실패하면 `exit 2`로 끝난다(APP-291, PR #73에서 같이 들어갔다). `docs/design/serving.md`
126~149줄이 그 계약을 적고 있다. **배포 스텝 자동화는 이미 있다.**

그래서 이 이슈에서 고를 것은 "셋 중 하나"가 아니라 **deploy.sh가 못 덮는 나머지**다.

| 남은 구멍 | 왜 deploy.sh가 못 덮나 |
|---|---|
| `deploy.sh`를 안 타는 기동 (손으로 `docker compose up`, 컨테이너 재시작, 로컬·eval) | 그 경로에 등록 단계가 없다 |
| 배포와 배포 사이에 Langfuse UI에서 production을 고침 | 다음 배포까지 아무도 모르고, 다음 배포가 조용히 덮는다 |
| 프롬프트가 Langfuse에 **아예 없어서** 매번 fallback으로 도는 상태 | `resolve`가 조용히 degrade해서 성공처럼 보인다 |

## 무엇을 붙이나

`PromptSource.resolve`가 이미 답을 둘 다 갖고 있다 — `prompt.is_fallback`이면
`ResolvedPrompt.langfuse_prompt`가 `None`이다(`llm/prompts.py:64`). 그래서 새로 조회할
필요 없이 세 상태를 가른다.

| resolve 결과 | 뜻 | 낸다 |
|---|---|---|
| `langfuse_prompt`가 있고 본문이 yml과 같다 | 일치 | 아무것도 |
| `langfuse_prompt`가 있고 본문이 다르다 | **갈렸다** | `WARNING` 갈린 이름 목록 |
| `langfuse_prompt`가 `None` | 등록이 없거나 조회 실패 | `WARNING` 확인 못 한 이름 목록 |

```mermaid
flowchart LR
    Y["`prompts.yml`<br/>(코드의 원본)"] --> P["프롬프트 원본<br/>`infrastructure/llm/prompts.py`"]
    L["Langfuse production"] --> P
    P --> D["드리프트 점검<br/>`infrastructure/llm/drift.py` (새 파일)"]
    D --> W["경고 로그 → OTLP → Loki"]
    C["조립<br/>`infrastructure/container.py`"] -->|추적을 켠 환경에서만<br/>주기 태스크를 띄운다| D
    Y --> S["`scripts/register_prompts.py --check`<br/>사람이 직접 볼 때"]
    S --> D
```

### 왜 기동 즉시가 아니라 주기인가

배포 순서가 `compose up` → 헬스체크 → `register_prompts`다. **기동 즉시 점검하면 정상
배포에서도 매번 갈렸다고 운다.** 아직 등록 전이기 때문이다. 첫 점검을 한 주기 뒤로
미루면 그 창을 지나고, 덤으로 배포 사이의 UI 편집 드리프트까지 잡힌다.

```mermaid
sequenceDiagram
    participant 배포 as `deploy.sh`
    participant 앱
    participant 점검 as 주기 점검
    participant 랑퓨즈 as Langfuse
    배포->>앱: 컨테이너 교체
    앱->>점검: 태스크 시작 (한 주기 잠든다)
    배포->>랑퓨즈: 프롬프트 등록
    Note over 배포,랑퓨즈: 이 구간에서 점검하면 정상 배포도 경고가 된다
    점검->>랑퓨즈: 이름마다 production 조회
    랑퓨즈-->>점검: 본문 또는 실패(fallback)
    점검->>점검: yml과 대조
    Note over 점검: 갈렸으면 WARNING 한 줄. 예외는 밖으로 안 나간다
```

## 파일과 배치

| 파일 | 무엇 | 칸 |
|---|---|---|
| `src/heymoa/infrastructure/llm/drift.py` (새) | 본문 대조 · 1회 점검 · 주기 루프 | infrastructure — Langfuse라는 기술의 사정이다 |
| `src/heymoa/infrastructure/container.py` (수정) | 추적을 켠 환경에서만 태스크를 띄우고 나갈 때 취소 | infrastructure |
| `scripts/register_prompts.py` (수정) | `--check`, 대조는 `drift`의 함수 하나로 통일 | 레이어 밖 |
| `tests/unit/infrastructure/llm/test_drift.py` (새) | 아래 테스트 케이스 | — |
| `docs/design/serving.md` (수정) | "프롬프트는 배포가 같이 올린다" 절에 점검 문단 | — |

`prompts.py`에 넣지 않고 파일을 하나 더 만드는 이유는 바뀌는 이유가 다르기 때문이다.
`prompts.py`는 프롬프트를 어떻게 가져오고 호출에 어떻게 링크하나이고, 이쪽은 관측이다.
`llm/` 직속 파일이 6개에서 7개가 된다 — 찾아볼 선은 넘지만 쪼개는 선(8) 아래다.

**대조 함수는 한 벌만 둔다.** 지금 `_upsert`가 raw `==`로 판정하는데 점검이 다른 기준을
쓰면 "점검은 같다는데 배포는 새 버전을 만드는" 상태가 생긴다. `drift.same_text(a, b)`를
양쪽이 같이 쓰고, 판정은 `a.strip() == b.strip()`으로 한다 — Langfuse UI가 저장할 때
끝 개행을 떨어뜨리면 yml의 블록 스칼라(끝에 `\n`)와 영원히 달라 보이기 때문이다.
이건 `_upsert`가 매 배포마다 새 버전을 찍는 기존 잠재 버그도 같이 닫는다.

## 순서

각 단계는 앞 단계의 판정 명령이 통과해야 다음으로 간다.

```mermaid
flowchart LR
    A["1. 대조·점검 함수<br/>+ 실패 경로 테스트"] --> B["2. 주기 루프"]
    B --> C["3. 조립에 태스크 붙이기"]
    C --> D["4. `--check` CLI"]
    D --> E["5. `serving.md` 문단"]
```

| # | 무엇 | 무엇으로 판정하나 |
|---|---|---|
| 1 | `drift.py`에 `same_text` · `audit(source, fallbacks) -> Report` (갈린 이름 / 확인 못 한 이름). **어떤 예외도 밖으로 안 낸다.** 경고는 여기서 찍는다 | `uv run pytest tests/unit/infrastructure/llm/test_drift.py -v` 가 아래 케이스 1~5로 통과 |
| 2 | `watch(source, fallbacks, interval)` — `interval`만큼 자고 `audit`, 무한 반복. `CancelledError`는 통과시킨다 | 같은 파일 케이스 6~7 통과 |
| 3 | `container()`에서 `settings.observability.tracing_enabled`일 때만 `asyncio.create_task(watch(...))`, `finally`에서 취소 후 대기. 태스크 참조를 지역 변수로 붙잡아 GC를 막는다 | `uv run pytest tests/unit -q` 초록 + `uv run lint-imports --cache-dir .cache/import-linter` |
| 4 | `scripts/register_prompts.py`에 `--check`: 등록 없이 `audit` 결과를 이름별로 출력. 갈린 것이 있으면 `exit 1`, 없으면 `0`. `_upsert`는 `same_text`를 쓴다 | `uv run python -m scripts.register_prompts --check` 가 키 없는 환경에서 "키가 없습니다"로 `exit 0`. 기존 `tests/unit/llmops/test_register_prompts.py`가 그대로 초록 |
| 5 | `serving.md`의 프롬프트 절에 "배포 뒤에도 주기로 대조한다" 문단 + 무엇이 로그에 뜨는지 예시 한 줄 | `uv run pytest tests/unit/rules -q` (문서 색인 검사) |

마지막에 `harness/current/bin/checks`.

`interval`은 `drift.py`에 이름 붙인 상수(`AUDIT_INTERVAL_SECONDS = 600`)로 둔다. 값의 근거는
배포의 헬스체크 최대 대기(60초) + 등록 시간보다 넉넉히 크고, 사람이 배포 뒤 확인하러
로그를 볼 때까지의 시간보다 짧다는 것뿐이다. 설정으로 빼지 않는다 — 환경마다 다를 이유가 없다.

## 테스트 케이스

전부 `PromptSource` 대역으로 돈다. 실제 Langfuse를 부르지 않는다.
경고 문구는 `caplog`으로 본다.

| # | 무엇을 넣나 | 무엇이어야 하나 |
|---|---|---|
| 1 | production 본문이 yml과 같다 | `WARNING` 레코드가 하나도 없다 |
| 2 | 한 이름의 production 본문이 다르다 | 갈린 이름이 담긴 `WARNING` 한 줄. 다른 이름은 안 담긴다 |
| 3 | `langfuse_prompt`가 `None`으로 온다 (조회 실패 또는 미등록) | "확인 못 함"으로 세고 **갈림으로 세지 않는다** |
| 4 | `resolve`가 예외를 던진다 | `audit`이 예외를 안 내고, 그 이름을 "확인 못 함"으로 센다 |
| 5 | 끝 개행만 다르다 (`"a\n"` vs `"a"`) | 갈림이 아니다 (`same_text`) |
| 6 | `watch`를 `interval=0`으로 돌리고 두 주기 뒤 취소한다 | `audit`이 두 번 불렸고 `watch`가 `CancelledError`로 끝난다 |
| 7 | `audit`이 예외를 내도록 강제한 채 `watch`를 돌린다 | 루프가 안 죽고 다음 주기로 간다 |

정상 경로는 1번뿐이고 나머지가 전부 실패 경로다. **3·4가 이 설계의 핵심**이다 —
Langfuse 장애를 "갈렸다"로 보고하면 늑대소년이 되고, 예외를 밖으로 내면 기동을 막는다.

## 검토한 대안

| 대안 | 왜 안 골랐나 |
|---|---|
| **기동 시 1회 점검** | 배포 순서상 `register_prompts` 전에 돌아서 **정상 배포마다 경고가 뜬다.** 지연을 두면 결국 주기 점검의 열등한 형태다 |
| **CI 검사** | CI에 Langfuse 키가 필요하다. 키가 없으면 조용히 skip되어 APP-277과 같은 "도는 줄 알면서 안 도는" 상태가 된다. 게다가 CI 시점의 production은 배포 전이라 항상 갈려 있다 |
| **배포 스텝 자동화** | **이미 있다**(`deploy.sh:142`). 이 이슈는 그것이 못 덮는 자리를 맡는다 |
| **기동 시 검사 실패로 기동 차단** | 이슈의 "조심할 것"이 명시로 금지한다. `resolve`의 fallback degrade 결정과 정면으로 어긋난다 |
| **`/health`에 드리프트 상태를 싣기** | 헬스체크가 배포 롤백 기준이라, Langfuse 상태가 앱 롤백으로 번진다 |
| **첫 `resolve` 때 인라인 대조** | 코드는 가장 적지만 트래픽이 있어야 뜨고, 등록 직전 창에 걸리면 역시 오경보다. 안 쓰인 프롬프트의 드리프트는 영영 안 보인다 |
| **Langfuse에 코드 커밋 해시를 라벨로 달아 대조** | 본문 대조로 충분한 것을 메타데이터 규약으로 바꾼다. 라벨을 안 붙인 사람이 생기면 그 규약이 먼저 깨진다 |

## 내가 찾은 이 설계의 구멍

- **경고를 아무도 안 볼 수 있다.** 로그는 OTLP로 Loki에 가지만 이 레포에 알럿 규칙이 없다.
  "누군가 알아챈다"는 사람이 로그를 보거나 Grafana에 규칙을 걸어야 성립한다. 알럿 규칙은
  이 레포 밖(Grafana)이라 이 이슈에서 안 만든다. **후속 이슈감으로 보고한다.**
- **워커가 여럿이 되면 경고도 여러 벌**이다. 지금은 uvicorn 워커 1이라 문제가 아니지만
  워커를 늘리는 순간 같은 줄이 N번 뜬다.
- **`--check`의 exit code를 아무 파이프라인도 안 읽는다.** 사람이 손으로 돌리는 진단이다.
  배포에 물리면 4번 표의 판정이 배포 계약(exit 1/2)과 겹쳐서 다른 이슈가 된다.
- **`same_text`를 `strip` 비교로 바꾸면** 공백만 고친 프롬프트 수정이 "안 갈림"이 되어
  등록도 건너뛴다. 공백만 고치는 프롬프트 변경은 의미가 없다고 보고 받아들인다.
- **주기 점검은 Langfuse에 계속 요청을 보낸다.** SDK 캐시 TTL 안이면 네트워크로 안 나가지만,
  `audit`이 `resolve`를 그대로 쓰므로 TTL을 우회하지 않는다 — 즉 등록 직후 최대 TTL만큼은
  캐시된 옛 값을 대조해 갈렸다고 나올 수 있다. 기본 TTL은 60초이고
  (`langfuse/_utils/prompt_cache.py:16`, 환경변수 `LANGFUSE_PROMPT_CACHE_DEFAULT_TTL_SECONDS`로
  덮인다) 주기 600초가 그보다 훨씬 커서 다음 주기에 해소된다.
- ~~**`--check`와 `_upsert`가 보는 값이 다르다.**~~ 구현에서 닫았다. `--check`는 `LangfusePrompts`가
  아니라 스크립트 안의 `_ProductionPrompts` 어댑터로 `audit`을 돌린다 — `_upsert`와 같이
  `cache_ttl_seconds=0`으로 실제 production을 읽어서, 같은 프로세스에서 등록 직후 점검해도
  판정이 안 갈린다. 앱 안의 주기 점검만 `resolve`를 타서 SDK 캐시(기본 TTL 60초)를 본다.

**못 찾은 자리:** `asyncio.create_task`를 lifespan 안에서 띄운 뒤 uvicorn 종료 시퀀스와
겹칠 때 무엇이 벌어지는지는 코드만 읽고 판단했다. 실제로 SIGTERM을 넣어보지 않았다.

## 확인 못 한 것

- ~~**실제 Langfuse에 붙여서 경고를 눈으로 못 봤다.**~~ 구현 단계에서 확인했다. `.env`의 키로
  `--check`를 돌려 9개 전부 `같음`(exit 0)을 봤고, 코드 본문을 일부러 틀린 값으로 바꿔 돌려
  `갈림`·`확인 못 함` 두 경고와 exit 1을 봤다. 읽기만 해서 production을 바꾸지는 않았다.
- Grafana에 이 WARNING을 받을 알럿이 이미 있는지 확인하지 않았다.
- `deploy.sh`의 `exit 2`가 SSM을 거쳐 `send.sh`에서 `1`로 뭉개지는 것은 읽어서 알았지만,
  이 이슈 범위 밖으로 둔다. 배포 실패 자체는 CI가 빨개져서 보인다.
