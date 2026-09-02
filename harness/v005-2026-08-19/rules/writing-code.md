# 코드를 쓰는 원칙

Clean Architecture, SOLID, Clean Code를 이 레포에 맞춰 옮긴 것입니다.
원전 링크는 맨 아래에 있습니다. 여기 없는 것은 원전을 보세요.

## 의존은 안쪽으로만

Clean Architecture의 유일한 절대 규칙입니다.

> "Source code dependencies can only point inwards."
>
> "The name of something declared in an outer circle must not be mentioned by
> the code in an inner circle."

따라오는 것이 셋입니다.

- **경계는 인터페이스로 넘습니다.** 안쪽이 port(Protocol)를 정의하고 바깥쪽이 구현합니다
- **경계를 넘는 것은 단순한 데이터 구조입니다.** 엔티티나 DB row를 그대로 넘기지 않습니다
- **제어 흐름은 아무 방향이나 갑니다.** 안쪽으로만 가야 하는 것은 소스 의존뿐입니다

원전의 네 원과 이 레포의 폴더는 이렇게 맞습니다.

| 원전 | 지금 | APP-263 뒤 | 무엇이 들어가나 |
|---|---|---|---|
| Entities | `domain/` | `<슬라이스>/domain/` | 기술이 없어도 참인 규칙과 그 규칙이 다루는 것 |
| Use Cases | `application/` | `<슬라이스>/application/` | 요청 하나가 오면 무슨 순서로 일이 벌어지는가 |
| Interface Adapters | `presentation/`, `infrastructure/`의 어댑터 | `<슬라이스>/api/`, `<슬라이스>/adapters/` | 안팎의 모양을 바꾸는 변환 |
| Frameworks & Drivers | `infrastructure/` | `<슬라이스>/adapters/`, `platform/` | LangGraph, FastAPI, Postgres, httpx |

**폴더 이름은 바뀌어도 책임은 안 바뀝니다.** APP-263이 관심 영역(`analysis` · `chat` ·
`platform`)을 최상위로 올리면서 이름만 옮깁니다. 어느 칸에 넣을지는 아래 판정으로 정하고,
그때 쓰는 폴더 이름만 위 표에서 고릅니다.

`uv run lint-imports`가 이 방향을 강제합니다. 계약은 `pyproject.toml`에 있습니다.

## 새 코드를 어디에 둘지

SRP가 판정합니다. 같은 이유로 바뀌는 것을 모으고, 다른 이유로 바뀌는 것을 떼어 놓습니다.

```mermaid
flowchart TD
    A[새 규칙이나 함수] --> B{프레임워크를 다 지워도<br/>이 문장이 참인가}
    B -->|아니오| F{바깥과 주고받는<br/>형식인가}
    B -->|예| C{무엇이 바뀔 때<br/>같이 바뀌나}
    C -->|우리 서비스의 정의| D[domain]
    C -->|처리 순서와 정책| E[application]
    F -->|예| G["presentation<br/>(APP-263 뒤 api)"]
    F -->|아니오| H["infrastructure<br/>(APP-263 뒤 adapters)"]
```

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
  이름을 붙이는 것은 그다음 문제입니다 — 이름 붙은 상수도 박힌 것은 같고, 박힌 값은
  운영에서 바꾸려면 배포를 해야 합니다
- 서로 부르는 함수는 가까이 두고, 부르는 쪽을 위에 둡니다
- 클래스는 작게 쓰고 인스턴스 변수를 적게 둡니다
- `if`/`switch` 사슬보다 다형성을 씁니다
- 의존은 주입받습니다. 자기 안에서 만들지 않습니다
- 직접 아는 것에게만 말을 겁니다(Law of Demeter). `a.b().c().d()`는 냄새입니다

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
아니라 **빨개서** 쪼개게 됩니다. 이 문단이 "반드시 쪼개지 않습니다" 라고 적어둔 것과
정면으로 어긋나서 검사를 지웠습니다.

넘은 것을 보는 것은 리뷰의 일입니다. codex 와 사람이 봅니다.

## 파일에서 폴더로

```mermaid
flowchart LR
    A[파일 하나] -->|한 파일 안에서<br/>바뀌는 이유가 갈린다| B[파일 여럿]
    B -->|같은 개념의 파일이<br/>셋이 된다| C[폴더]
    C -->|직속 파일이<br/>여덟을 넘는다| D[하위 폴더]
```

올리는 조건은 하나입니다. **같은 개념의 파일이 셋이 되고, 그 개념을 한 단어로 댈 수
있으면** 폴더로 올립니다. 위 흐름도가 말하는 것이 이것입니다.

나머지 둘은 조건이 아니라 신호입니다. 있으면 확신이 서고 없어도 올려도 됩니다.

- 바깥에서 쓰는 것이 **그중 일부뿐**이다. `__init__.py`가 무엇이 공개면인지 정합니다
- 이름에 **같은 접두사가 반복**된다. `chat_graph.py`와 `chat_tools.py`가 보이면 `chat/`입니다

거꾸로 **파일 하나짜리 폴더는 만들지 않습니다.** 둘째 파일이 생길 때 올려도 늦지 않습니다.

## 주석

원전이 가장 강하게 말하는 곳이고, 이 레포가 가장 많이 어기는 곳입니다.

> "Explain yourself in code."

| 남기는 것 | 지우는 것 |
|---|---|
| 왜 이렇게 했는지 (의도) | 코드가 이미 말하는 것 |
| 밟으면 비싼 함정 경고 | 주석 처리된 코드 |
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
