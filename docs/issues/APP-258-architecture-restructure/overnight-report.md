# 아침 리포트 — 무인 2회차 (2026-07-28 밤)

APP-258 아래 남은 이슈를 끝내는 구간이었다. **일곱 개 병합, 하나 미착수.**

```mermaid
flowchart LR
    subgraph 병합 7
        A["272 Settings 분해"] --> B["271 Any 제거<br/>+ 180 동시 종료"]
        B --> C["274 SSE 단일화"]
        C --> D["273 방어 감량"]
        D --> E["259 주석 정리"]
        E --> F["261 domain 이관"]
        F --> G["264 문서 현행화"]
    end
    H["263 슬라이스 재배치"]
    G -.-> H
    style H fill:#fdd
```

## 무엇이 끝났나

| 이슈 | PR | 핵심 |
|---|---|---|
| APP-272 | [#63](https://github.com/team-minswon/heymoa-ai/pull/63) | 설정 주입 지점 14 → **2** |
| APP-271 · APP-180 | [#65](https://github.com/team-minswon/heymoa-ai/pull/65) | 그래프 `-> Any` 3 → **0**, `cast` 2 → 0 |
| APP-274 | [#66](https://github.com/team-minswon/heymoa-ai/pull/66) | 이벤트 추가 시 고칠 파일 3 → **2**, 매퍼는 안 고침 |
| APP-273 | [#67](https://github.com/team-minswon/heymoa-ai/pull/67) | `run_analysis` `except` 4 → **3** |
| APP-259 | [#68](https://github.com/team-minswon/heymoa-ai/pull/68) | 설명>코드 파일 15 → **10**, ADR 한 장 |
| APP-261 | [#69](https://github.com/team-minswon/heymoa-ai/pull/69) | 판정 규칙 셋을 `domain/rules/`로 |
| APP-264 | [#70](https://github.com/team-minswon/heymoa-ai/pull/70) | 넉 달 멈춘 문서 현행화 + 드리프트 테스트 |

검사 넷은 매 PR마다 통과했고 pytest는 두 번씩 돌렸다. 지금 `dev`에서
**422 passed · mypy 161 파일 · import 계약 2 kept**다.

## 당신이 볼 것 하나

**APP-263(슬라이스 재배치)을 착수하지 않았다.** 상태가 `Backlog`이고 블로커가
"슬라이스 축 승인"이다. 목표 프롬프트도 착수 전에 물어보라고 명시했다.

```mermaid
flowchart TD
    Q{"analysis · chat · platform<br/>이 축으로 갈까"}
    Q -->|승인| Y["APP-263 착수<br/>130개 파일 import 변경"]
    Q -->|다른 축| N["축을 다시 정하고<br/>이슈를 고쳐 씀"]
```

판단에 필요한 것은 [`decisions.md`](decisions.md)의 "슬라이스 축" 줄에 있다.
되돌리는 조건도 거기 적혀 있다 — `platform/`에 한쪽만 쓰는 것이 셋 넘게 쌓이면 축이 틀린 것.

**한 마디만 주면 이어서 한다.** 되돌릴 수는 있지만 130개 파일의 import가 바뀌어서,
축이 뒤집히면 통째로 다시 하게 된다.

## 대신 정한 것 중 봐줬으면 하는 셋

전부 [`decisions.md`](decisions.md)에 되돌리는 조건과 함께 있다.

**`WRITE_TOOLS` 이관을 취소했다** (APP-261). 이제 `ToolSpec.kind`에서 파생돼서,
domain으로 올리면 목록이 SPECS와 갈라지거나 domain이 `ToolSpec`을 알게 된다.
이슈가 걱정한 "바인딩과 실행이 갈라지는 것"을 파생이 이미 막고 있다.

**테스트 비율의 분모를 바꿨다** (APP-273). `tests/`는 `src/`만 검사하지 않는다 —
`harness_loop`·`conventions`가 `scripts/`(1200줄)를 검사하는데 그게 분모에 없었다.
제대로 나누면 1.69배가 아니라 1.37배다.

**설명>코드 파일 10개를 남겼다** (APP-259). 예외 클래스와 Protocol은 docstring이 곧
코드다. 0개로 만들려면 port docstring을 지워야 하고, 그건 writing-code.md의
"약속은 port의 docstring" 규칙과 부딪친다.

## 새로 판 이슈

**[APP-277](https://linear.app/minswon/issue/APP-277) (High) — 계약 대조 테스트가 CI에서 통째로 skip된다.**

APP-274 리뷰가 드러냈다. 계약 원본이 `../docs`에 있는데 CI는 이 리포만 체크아웃해서,
`test_contract_parity.py`와 `test_chat_event_contract.py`가 전부 건너뛴다.
**wire 모델이 계약과 어긋난 PR도 CI는 초록이다.** 이 구간이 만든 문제가 아니라
원래 그랬는데, 계약 대조를 세우면서 드러났다. CI 워크플로와 토큰 범위를 건드려야 해서
따로 뗐다.

## 리뷰에서 나온 것 중 값이 나간 둘

**되돌림 조건이 막으려던 장애를 다시 부르고 있었다** (APP-259, 6회차).
checkpoint ADR에 "같은 VPC로 들어오면 `tcp_user_timeout`을 뺄 수 있다"고 적었는데,
같은 VPC는 중간 장비를 없앨 뿐 ACK 미수신을 없애지 않는다. 그대로 뒀으면 다음 사람이
그 문서를 믿고 장애를 되살렸을 것이다.

**운영 환경변수 넷이 `.env.example`에 없었다** (APP-264, 4회차).
`AWS_REGION`·`APP_SECRET_ID`·`RDS_SECRET_ID`·`DATABASE_URL_TEMPLATE`는 `Settings`
필드가 아니라 `aws_secrets.py`가 `os.environ`에서 직접 읽어서 설정 표에도 안 나온다.
**그 파일만 보고 prod를 구성하면 RDS가 아니라 localhost를 본다.** 실제 배포 공백이었다.

## 내가 두 번 어긴 것

`working-an-issue`의 **"단정하기 전 한 줄 확인"**이다.

APP-259의 ADR에 실측하지 않은 TCP 타이밍(`30 + 10×3 = 60초`)과 기전
(`TCP_KEEPCNT`를 덮어쓴다)을 적었다. 리뷰 여덟 회차 중 다섯이 그것 때문이었고,
문서를 입증 가능한 범위로 줄인 뒤에야 수렴했다.

APP-264에서도 같은 모양이 나왔다. 문서가 주장하는 것(응답 상태·기본값)을 테스트가
안 지키는 상태로 "이 테스트가 지킵니다"라고 썼다. 여섯 회차 중 셋이 그것이다.

**둘 다 확인 없이 문서에 적은 것이고, 그러면 다음 사람이 없는 근거를 믿는다.**

## 다음에 할 것

1. **APP-263 슬라이스 축을 승인하거나 다시 정한다** ← 막혀 있는 것
2. APP-277 (CI 계약 검증) — High로 달아뒀다
3. APP-259가 남긴 10개를 0으로 만들려면 `writing-code.md`의 port docstring 규칙을 먼저 정한다
