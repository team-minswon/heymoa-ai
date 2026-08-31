# 의존 주입 제약

의존이 어디서 태어나고 어디로 흐르는지의 제약입니다. 방향 규칙(안쪽으로만)은
[`writing-code.md`](writing-code.md) 가 갖습니다.

## 조립은 container 한 곳에서만

- **어느 구현을 쓸지 고르고 잇는 자리**는 `infrastructure/container/` 뿐입니다.
  `application`·`domain` 이 의존을 자기 안에서 만들면 위반입니다.
- infrastructure 어댑터가 자기 기술 자원을 만드는 것은 조립이 아니라 구현입니다.
  `Transport.client()` 가 `httpx.AsyncClient` 를 만드는 것은 정상입니다. 단,
  테스트가 갈아끼울 자리(주입 가능한 transport·factory)를 남겨야 합니다.
- 생성자 주입이 기본입니다. setter 주입·전역 참조·모듈 수준 싱글턴을 쓰지 않습니다.
- lane(워커) 조립은 `container/lanes.py`, 어댑터 조립은 `container/adapters.py` 입니다.
  세 번째 조립 파일이 필요해 보이면 먼저 둘 중 하나가 커진 이유를 봅니다.

## 주입받는 것은 port 입니다

- 생성자 파라미터의 타입은 Protocol(port)이지 구현 클래스가 아닙니다.
  `LangGraphAnalyzer` 를 받는 use case 가 보이면 위반입니다 — `TranscriptAnalyzer`
  를 받아야 합니다.
- port 는 **부르는 쪽이 실제로 쓰는 메서드만** 갖습니다 (ISP). 주입받은 객체의
  메서드 절반을 안 쓰면 port 를 쪼갤 신호입니다.

## 흐름을 숨기지 않습니다

- **주입받은 것을 다시 꺼내 쓰는 사슬 금지.** `a.b().c()` 로 의존의 의존에 말을
  걸면 (Law of Demeter) 조립 그래프가 코드 곳곳에 암묵적으로 복제됩니다.
  필요한 것을 직접 주입받습니다.
- 시간·난수·식별자 생성도 주입입니다. `datetime.now()`·`new_tsid()` 를 본문에서
  직접 부르면 테스트가 재현 불가능해집니다. `clock`·`run_key_factory` 처럼
  파라미터로 받습니다 (live_dispatch 가 이 모양입니다).
- 설정값은 config·container 계층이 읽어 **값으로** 주입합니다. 환경 변수를 직접
  읽는 자리는 `infrastructure/config/` 로 한정합니다. use case·어댑터 본문에서
  `os.environ` 을 읽으면 위반입니다.

**위반 신호**: 테스트가 monkeypatch 로 모듈 내부를 갈아끼운다(주입이면 필요 없는
일입니다) · 생성자에 구현 클래스 타입이 보인다 · container 밖에서 `import` 한
구현체를 직접 인스턴스화한다.
