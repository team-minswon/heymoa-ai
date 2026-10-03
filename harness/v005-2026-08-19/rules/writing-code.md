# 코드를 쓰는 원칙

Clean Architecture, SOLID, Clean Code의 원칙을 이 레포에 맞게 정리했습니다.
원전 링크는 맨 아래에 있습니다. 여기 없는 것은 원전을 보세요.

## 의존은 안쪽으로만

Clean Architecture의 유일한 절대 규칙입니다.

> "Source code dependencies can only point inwards."
>
> "The name of something declared in an outer circle must not be mentioned by
> the code in an inner circle."

다음 세 원칙을 따릅니다.

- **경계는 인터페이스로 넘습니다.** 안쪽이 port(Protocol)를 정의하고 바깥쪽이 구현합니다
- **경계를 넘는 것은 단순한 데이터 구조입니다.** 엔티티나 DB row를 그대로 넘기지 않습니다
- **제어 흐름은 아무 방향이나 갑니다.** 안쪽으로만 가야 하는 것은 소스 의존뿐입니다

원전의 네 원과 이 레포의 폴더는 이렇게 맞습니다.

| 원전 | 이 레포 | 무엇이 들어가나 |
|---|---|---|
| Entities | `domain/` | 기술이 없어도 참인 규칙과 그 규칙이 다루는 것 |
| Use Cases | `application/` | 요청 하나가 오면 무슨 순서로 일이 벌어지는가 |
| Interface Adapters | `presentation/`, `infrastructure/`의 어댑터 | 안팎의 모양을 바꾸는 변환 |
| Frameworks & Drivers | `infrastructure/` | LangGraph, FastAPI, Postgres, httpx |

**최상위는 레이어입니다.** 관심 영역(`analysis` · `chat`)을 최상위로 올리는 배치는 APP-263이
한 번 했고 APP-298이 되돌렸습니다. 사용자가 납득하지 못한 구조였습니다. 다시 올리려면
사용자 결정이 먼저이고, 그 전까지 폴더 이름은 위 표가 전부입니다.

`uv run lint-imports`가 이 방향을 강제합니다. 계약은 `pyproject.toml`에 있습니다.

## 새 코드를 어디에 둘지

세 질문으로 순서대로 판단합니다. **먼저 누구를 위한 형식인지** 확인하고, 그다음에 프레임워크 사용 여부를 봅니다.
서버 응답 schema 는 pydantic 을 dataclass 로 바꿔도 여전히 서버의 형식이라, 프레임워크
사용 여부로는 구분할 수 없고 누구를 위한 형식인지로 구분해야 합니다.

```mermaid
flowchart TD
    A[새 규칙이나 함수] --> B{이 형식은<br/>누구에게 편한가}
    B -->|바깥 주체<br/>서버·모델·DB·브라우저| F{우리가 내는 표면인가<br/>부르는 바깥인가}
    F -->|낸다| G[presentation]
    F -->|부른다| H[infrastructure]
    B -->|우리 규칙| C{프레임워크와 바깥 주체를<br/>다 지워도 참인 문장인가}
    C -->|아니오| E[application<br/>순서·정책·예산·port 호출]
    C -->|예| D[domain<br/>어휘·불변식·규칙]
```

다음 두 원칙을 따릅니다.

- **규칙은 다루는 것 옆에 둡니다.** `domain/rules/` 같은 폴더를 파지 않고 값 객체의 메서드로
  붙입니다. `Operation.accepts_citations(roles)`가 그 예이며, `if`/`switch` 사슬 대신
  다형성을 사용한다는 원칙에도 맞습니다
- **경계를 넘는 것은 안쪽 말이어야 합니다.** `application/dto/` 의 이름과 필드는 우리
  어휘(`Utterance`·`Proposal`·`Change`)입니다. 계약 이름(`proposalId`·`ordinal`·`snapshotKey`)이
  안쪽 타입의 필드로 보이면 누수이고, 대가는 계약이 바뀔 때 세 층을 같이 고치는 것입니다.
  APP-543 이 그랬고 APP-545 가 그것을 어댑터 한 곳으로 되돌렸습니다

| 코드 | 판정 | 자리 |
|---|---|---|
| `SnapshotBody`, `SuccessResponse[B]` | 서버에게 편한 형식 | `infrastructure/server/schemas/` |
| 프롬프트 렌더, 모델 출력 JSON 스키마 | 모델에게 편한 형식 | `infrastructure/agent/live/` |
| `Utterance`, `Proposal`, `Change` | 경계를 넘는 우리 말 | `application/dto/` |
| 모델 출력 번호 → 발화·명제 되돌리기, 내용 예산 | 순서·정책 | `application/services/` |
| 원장 변경 6종 파생 | 순서 | `application/services/` |
| 연산별 인용 role 표, 인용 상한 | 서비스의 정의 | `domain/`, `Operation` 메서드 |
| 선별 순위·개수 | 정책 | `application/` |

## SOLID

| | 원전 | 이 레포에서 |
|---|---|---|
| S | "Gather together the things that change for the same reasons. Separate things that change for different reasons." | 위 배치 규칙이 이것입니다. 파일 하나가 여러 이유로 바뀌면 쪼갭니다 |
| O | "A module should be open for extension but closed for modification." | 새 분석 섹션은 `policies/sections.yml`에 선언 하나입니다. 그래프 빌드 코드는 안 고칩니다 |
| L | "A program that uses an interface must not be confused by an implementation of that interface." | port 구현이 port가 약속한 것과 다르게 굴면 안 됩니다. 약속은 port의 docstring입니다 |
| I | "Keep interfaces small so that users don't end up depending on things they don't need." | port는 부르는 쪽이 실제로 쓰는 메서드만 갖습니다 |
| D | "Depend in the direction of abstraction. High level modules should not depend upon low level details." | use case는 `TranscriptAnalyzer`를 알지 `LangGraphAnalyzer`를 모릅니다 |

## 함수와 클래스

- 함수는 작게 쓰고 하나만 하게 합니다. 인자는 적을수록 좋습니다
- 플래그 인자를 받지 않습니다. 함수를 둘로 나눕니다
- 매직 넘버에는 이름을 붙입니다
- **커스텀 여지가 있는 값은 상수로 박지 않고 정책으로 뺍니다.** 재시도 횟수·배치 크기·
  문턱·타임아웃·주기가 그 자리입니다. 뺄 수 없으면 왜 고정인지 코드 옆에 한 줄 남깁니다.
  이름을 붙이는 것은 그다음 문제입니다 — 이름을 붙여도 코드에 고정된 상수이므로
  운영 중 값을 바꾸려면 배포해야 합니다
- 서로 부르는 함수는 가까이 두고, 부르는 쪽을 위에 둡니다
- 클래스는 작게 쓰고 인스턴스 변수를 적게 둡니다
- `if`/`switch` 사슬보다 다형성을 씁니다
- 의존은 주입받습니다. 자기 안에서 만들지 않습니다
- 직접 의존하는 객체만 호출합니다(Law of Demeter). `a.b().c().d()`는 냄새입니다

## 언제 쪼개나

숫자는 이 레포의 실제 분포에서 뽑았습니다. **주석과 docstring을 뺀 코드 줄로 셉니다.**
설명을 늘려서 선을 넘기는 일이 없게 하려는 것입니다.

| 무엇 | 찾아볼 선 | 쪼개는 선 |
|---|---|---|
| 함수 본문 | 20줄 | **30줄** |
| 파일 | 150줄 | **250줄** |
| 폴더 직속 파일 수 | 6개 | **8개** |
| 한 파일의 설명 비율 | 코드의 절반 | **코드보다 많으면** |

"찾아볼 선"은 쪼갤 이유가 있는지 한 번 보라는 뜻입니다. 넘었다고 반드시 쪼개지 않습니다.
"쪼개는 선"을 넘으면 쪼개거나, 왜 안 쪼갰는지를 코드 옆에 한 줄로 남깁니다.

**이 선은 검사가 아닙니다.** 한동안 `test_code_size.py`·`test_shell_size.py` 가 이것을
pytest 로 강제했는데, 그러면 판단이 사라집니다. 함수가 31줄이면 쪼갤 이유가 있어서가
아니라 **검사를 통과하려고** 쪼개게 됩니다. 이 문단이 "반드시 쪼개지 않습니다" 라고 적어둔 것과
정면으로 어긋나서 검사를 지웠습니다.

넘은 것을 보는 것은 리뷰의 일입니다. 피어 리뷰어와 사람이 봅니다.

## 파일에서 폴더로

Python 은 파일을 통째로 컴파일해 한 번 실행하고 캐시합니다. 클래스 문장도 그때 실행되는
코드라, 파일은 실행 비용이 아니라 **이름 공간과 import 순서**의 단위입니다. 지연 로딩은
없으니 파일을 가르는 기준은 셋뿐입니다.

1. **같이 import 되는가.** 늘 함께 쓰이면 한 파일, 아니면 가져오는 쪽이 가벼워지게 나눕니다
2. **순환이 생기는가.** 실행 중인 모듈이 서로를 필요로 하면 반쯤 만들어진 모듈을 봅니다
3. **바뀌는 이유가 같은가.** SRP 그대로입니다

```mermaid
flowchart LR
    A[파일 하나] -->|한 파일 안에서<br/>바뀌는 이유가 갈린다| B[파일 여럿]
    B -->|같은 개념의 파일이<br/>셋이 된다| C[폴더]
    C -->|직속 파일이<br/>여덟을 넘는다| D[하위 폴더]
```

올리는 조건은 하나입니다. **같은 개념의 파일이 셋이 되고, 그 개념을 한 단어로 표현할 수
있으면** 폴더로 올립니다. 위 흐름도가 말하는 것이 이것입니다.

나머지 둘은 조건이 아니라 신호입니다. 있으면 확신이 서고 없어도 올려도 됩니다.

- 바깥에서 쓰는 것이 **그중 일부뿐**이다. `__init__.py`가 무엇이 공개면인지 정합니다
- 이름에 **같은 접두사가 반복**된다. `chat_graph.py`와 `chat_tools.py`가 보이면 `chat/`입니다

거꾸로 **파일 하나짜리 폴더는 만들지 않습니다.** 둘째 파일이 생길 때 올려도 늦지 않습니다.

## 이름

**파일과 폴더는 역할 명사입니다.** `models.py`·`utils.py`·`helpers.py`·`common.py`·`state.py`
처럼 무엇이든 담을 수 있는 이름은 쓰지 않습니다. 열기 전에 무엇이 들었는지 알 수 있어야
합니다. `reports.py`·`attempt.py`·`discovery.py`·`apply_request.py`가 그 예입니다.

**한 관심사의 접두사는 하나입니다.** 실시간 lane 은 `live` 하나이고, 옛 기능 이름
(`live_context`·`classification`)을 새 파일에 붙이지 않습니다. 같은 것을 두 이름으로
부르면 어느 파일을 열지 이름으로 못 고릅니다.

**어휘는 서버 계약을 따릅니다.** 명제 `proposal`, 인용 `citation`, 명제 변경 `change`,
발화 `utterance`, 전사 좌표 `sequence`, 시도 `run`. 옛 어휘(`candidate`·`evidence`·
`operation`)는 DB 컬럼·설정 키·지표 이름처럼 바깥과 묶인 자리에만 남깁니다.

**클래스는 층마다 정형 접미사를 답니다.** 오픈소스에서 흔히 쓰는 이름이라 열기 전에 역할이
읽힙니다. 앞은 우리 어휘이고 접미사가 층을 말합니다.

| 층 | 무엇 | 접미사 | 예 |
|---|---|---|---|
| domain | 값 객체(frozen dataclass). enum 은 안 붙임 | `Vo` | `SearchHitVo`, `RelationEventVo` |
| application | 경계를 넘는 데이터 · 단계 사이 중간 구조 | `Dto` | `UtteranceDto`, `AgendaDraftDto` |
| application | 요청 하나의 순서를 도는 use case | `Service` | `MeetingExecutionService` |
| application | 저장 port | `Repository` · 읽기만 `Reader` · 쓰기만 `Writer` | `MeetingAnalysisRunRepository` |
| infrastructure | 저장 port 의 구현 | `Dao` | `MeetingAnalysisRunDao`, `LiveProgressDao` |
| infrastructure | DB 행 매핑 | `Record` | `MeetingRunRecord` |
| infrastructure | 모델 구조화 출력 | `Output` | `AgendaStartOutput`, `FindingOutput` |
| presentation | 라우트 모듈 · 요청 · 응답 | `*_router.py` · `*Request` · `*Response` | `agent_chat_router.py` |

굳은 역할 이름(`Runner`·`Executor`·`Retriever`·`Handler`·`Stage`)은 그대로 씁니다. 파일 이름은
안에 든 대표 클래스의 snake_case 입니다(`LiveProgressDao` → `live_progress_dao.py`).
**바깥과 묶인 이름은 접미사를 안 붙입니다** — 서버 계약 component 와 1:1 인 presentation 스키마,
모델이 보는 `$defs` 키, DB 컬럼이 그렇습니다.

| 무엇 | 규칙 | 예 |
|---|---|---|
| wire 모양 | 바깥 형식임을 접미사로 | `SnapshotBody`, `TsidWire`, `SuccessResponse[B]` |
| 동작 메서드 | 동사 + 목적어. 목적어를 빼지 않음 | `save_boundary`, `apply_run`, `retrieve_proposals` |
| 읽기 메서드 | I/O 가 있으면 `load_`·`read_`·`find_` + 목적어. 순수 계산이면 명사 | `load_snapshot`, `find_unresolved_attempt`, `next_cursor` |
| 저장 메서드 | Spring Data 식 | `find_by_id`, `find_all_by_note_id`, `count_by_*`, `exists_*`, `save`, `save_all`, `update_*`, `delete_by_*`, `get_or_create` |
| 판정 메서드 | `is_`·`has_`·`can_`·`accepts_` | `is_complete`, `accepts_citations` |
| 변환 | `to_x`(다른 모양으로) · `from_x`(재료에서) · `parse_x`(문자열에서) · `as_x`(같은 것의 다른 상태) | `to_utterance`, `parse_wire_tsid`, `as_prepared` |
| 조립 | `build_x` | `build_model_input`, `build_apply_request` |
| 기록·전이 | `record_`·`mark_`·`promote_`·`block_`·`resume_`·`stop_` + 목적어 | `record_terminal`, `block_lane` |
| 관측 콜백 | `report_` + 무엇을 | `report_tick`, `report_failure` |
| 보장·성질 | 이름에 넣지 않음. docstring 으로 | `_isolated` ✗ → `_tick_note_isolated` |
| 데코레이터 | 대상이 갖는 성질을 형용사로 | `@transactional`, `@error_mapped`, `@component` |

**한 단어 메서드는 `tick`·`run`·`measure` 처럼 관례가 굳은 것만 둡니다.** 형용사·분사
(`_validated`·`_fired`·`prepared`·`unknown`)는 메서드 이름이 아닙니다(데코레이터는 예외입니다 —
`@transactional` 옆에 동사형 `@maps_errors` 를 두면 나란히 안 읽힙니다). 판정이면 `is_`, 동작이면
동사, 상태 전이면 `mark_`·`record_` 로 바꿉니다.

**이름이 역할보다 넓으면 줄입니다.** 인코딩만 하는 것을 `Codec` 이라 부르지 않고
`Writer` 라 부릅니다. `contract` 는 이 레포에서 서버 계약을 뜻하므로 모델 입출력에는
쓰지 않습니다(`model_io`).

## 기준선

실시간 lane 이 지키는 다섯입니다. 새 코드는 이 다섯을 지키고, 지키지 못하는 자리는 왜 못
지키는지를 코드 옆 한 줄로 남깁니다. 다른 lane(회의 뒤 분석·채팅)이 이 선에 못 미치면
그것은 결함이 아니라 아직 안 옮긴 것이고, 옮길 때 이 절이 기준입니다.

| # | 선 | 실시간 lane 의 자리 |
|---|---|---|
| 1 | **경계를 넘는 타입은 안쪽 말이고, 불변식은 만들 때 검사한다.** 계약 필드 이름이 안쪽 타입에 보이면 누수. 어긴 값은 존재하지 않아야 뒤 단계가 다시 확인하지 않는다. 다른 필드에서 파생되는 값은 필드로 들지 않는다 — 들면 그 일치를 검사해야 한다 | `Utterance`·`Proposal`·`LiveSnapshot.__post_init__` (`application/dto/live/`) |
| 2 | **규칙은 domain 의 값 객체에 붙는다.** 프레임워크도 서버도 없이 참인 문장은 enum 메서드나 domain 함수 | `Operation.accepts_citations`, `AttemptStatus.is_terminal`, `next_retry_count` |
| 3 | **정책은 application 의 함수다.** 순서·예산·선별처럼 port 를 부르거나 정책 값을 읽는 것. 정책 값을 읽는 검사도 여기다 — 프레임워크가 없어도 참인 문장이 렌더 옆에 있으면 바깥으로 샌 것 | `retrieve_proposals`, `derive_changes`, `select_batch`, `validate_proposals` |
| 4 | **어댑터는 이름을 번역만 한다.** 판정은 안 하고, 모양을 바꾸고 오류를 우리 말로 옮긴다. 안쪽 타입이 만들 때 올리는 불변식 오류도 어댑터가 `Live*Error` 로 옮긴다 — 안 옮기면 `ValueError` 가 use case 를 뚫고 나간다. 안쪽이 보는 것을 어댑터가 다시 보지 않는다 | `build_apply_request`, `to_snapshot`, `read_success` |
| 5 | **use case 는 결과 값을 돌려주고 관측은 어댑터가 그린다.** 가변 데이터 묶음을 인자로 넘기지 않는다 | `_CycleOutcome`·`DispatchTickReport` → `observability/live_dispatch.py` |

**같은 규칙이 두 벌이면 하나가 틀린 것입니다.** 저장소와 테스트 대역이 attempt 전이
규칙을 따로 들고 있었고, 그래서 domain 으로 올렸습니다(`live_dispatch.py`). 대역은 규칙을
복사하지 않고 domain 을 부릅니다. `HttpLiveClient` 도 배치 연속성을 `LiveSnapshot` 과
따로 보고 있었고, APP-554 가 어댑터 쪽을 지웠습니다 — 어댑터에 남는 것은 **요청과 응답의
일치**처럼 안쪽 타입이 알 수 없는 것뿐입니다.

## 공개면

**모듈의 `__all__` 은 바깥이 실제로 가져가는 이름만 둡니다.** 그 모듈 안에서만 부르는
함수는 `_` 를 붙입니다. 공개면에 있는데 가져가는 곳이 없으면 그 이름은 계약처럼 보이는
잘못된 신호가 됩니다. 나중에 바꿀 때도 사용처를 다시 찾아야 합니다.

| 자리 | 규칙 |
|---|---|
| 모듈 함수·클래스 | 바깥이 쓰면 `__all__`, 안에서만 쓰면 `_이름` |
| 패키지 `__init__.py` 재수출 | `from 패키지 import 이름` 으로 가져가는 곳이 있을 때만. 없으면 비워 둔다 |
| port 의 메서드와 **인자** | 부르는 쪽이 쓰는 것만. 계약이 안 받아서 버리는 인자는 시그니처에서 뺀다(I 원칙은 인자까지다) |
| dataclass 의 `require_*`·`_require_*` | 바깥이 상태를 확인하려 부르면 공개, `__post_init__` 만 부르면 비공개 |

확인은 `grep -rn "from <모듈> import"` 한 줄입니다. 가져가는 곳이 0 이면 공개면에서 뺍니다.

## 의존과 상수

**의존은 생성자로 받고, 만드는 자리는 `infrastructure/container/` 하나입니다.** 어댑터는
세션 팩토리·httpx 클라이언트·엔진을 `__init__` 에서 받아 들고 있고, 자기 안에서 만들지
않습니다. DI 라이브러리는 쓰지 않습니다 — 객체 그래프가 사람이 못 읽을 만큼 커지는 날
들이고, 그 전엔 `container()` 한 파일이 더 읽기 쉽습니다. 요청마다 새로 만드는 것은 DB
세션뿐이고 그것은 어댑터 메서드 안에서 열고 닫습니다.

**상수와 정책은 "누가 언제 바꾸나" 로 가릅니다.**

| | 어디 | 예 |
|---|---|---|
| 계약이나 관례라 우리가 안 바꾸는 값 | 모듈 상수. 이름을 붙이고 한 줄로 출처 | `MAX_CITATIONS = 3` (서버 `CitationRule.count`), `_RRF_K = 60` |
| 실험하거나 배포마다 바꿀 값 | 정책(`application/policies/`)에 필드로. 왜 바꿀 일이 있는지 docstring | `retrieval_scope`, `max_shortlist_items`, `candidate_feed.max_concurrency` |
| 바깥과 묶인 이름 | 그대로. 코드 어휘가 바뀌어도 안 따라감 | DB 컬럼 `candidate_id`, 지표 `heymoa.candidate_feed.*`, 설정 키 |

상수가 정책 값과 같은 값이어야 하면 그 사실을 상수 옆에 적습니다(`_RETRIES_BEFORE_ABANDON`).
같은 값이 두 곳에 있는 것 자체가 다음에 정책으로 올릴 후보입니다.

## docstring

**Google 스타일입니다.** `Args:`·`Returns:`·`Raises:` 절을 들여쓰기로 씁니다. 다만 모든
함수에 다는 것이 아니라, 인자의 뜻이 이름만으로 안 읽히거나 반환값에 조건이 붙을 때만
답니다. 첫 줄은 그 함수가 **무엇을 하는지** 한 문장이고, 그 뒤 본문은 왜 그렇게 했는지와
실수했을 때 비용이 큰 함정만 적습니다. ruff 의 `D` 규칙은 켜지 않았습니다 — 켜면 "docstring 이
있어야 한다" 가 형식을 확인하기도 전에 검사에 걸려서, 코드가 이미 말하는 것을 되풀이하게 됩니다.

## 주석

원전이 가장 강하게 말하는 곳이고, 이 레포가 가장 많이 어기는 곳입니다.

> "Explain yourself in code."

| 남기는 것 | 지우는 것 |
|---|---|
| 왜 이렇게 했는지 (의도) | 코드가 이미 말하는 것 |
| 실수했을 때 비용이 큰 함정 경고 | 주석 처리된 코드 |
| 되돌리는 조건 | 읽어도 남는 게 없는 중복 설명 |

**설명이 코드보다 길면 그건 주석이 아닙니다.** 장애 경위와 설계 근거는
`docs/decisions/`에 ADR 한 장으로 옮기고 코드에는 링크 한 줄만 남깁니다.
코드 옆에 두면 그 함수를 읽는 사람이 매번 다시 읽어야 합니다.

## 테스트

- 테스트 하나에 단언 하나를 둡니다
- 빠르고, 서로 독립이고, 몇 번 돌려도 결과가 같아야 합니다
- 읽히게 씁니다. 테스트가 그 코드의 사용 예시입니다

## 냄새가 난다는 신호

| 이름 | 무엇 |
|---|---|
| 경직 | 작은 변경이 줄줄이 번집니다 |
| 취약 | 한 곳을 고쳤는데 관계없는 곳이 깨집니다 |
| 부동 | 떼어내 다시 쓸 수가 없습니다 |
| 불필요한 복잡함 | 지금 필요 없는 것이 들어 있습니다 |
| 불필요한 반복 | 같은 것이 여러 벌 있습니다 |
| 불투명 | 읽어도 무슨 뜻인지 모릅니다 |

## 원전

- [The Clean Architecture](https://blog.cleancoder.com/uncle-bob/2012/08/13/the-clean-architecture.html)
- [Solid Relevance](https://blog.cleancoder.com/uncle-bob/2020/10/18/Solid-Relevance.html)
- [Clean Code 요약](https://gist.github.com/wojteklu/73c6914cc446146b8b533c0988cf8d29)
