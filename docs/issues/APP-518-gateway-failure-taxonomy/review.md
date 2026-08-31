# codex 리뷰 회차

## 회차 1 — HEAD `ab4402a` — 범위: 전체(`origin/proj-42...HEAD`)

- **[P1][blocking]** 채팅·분석 모델 이름이 게이트웨이 slug로 이관되지 않았다 —
  `infrastructure/policies/loading.py:78-82` (원인은 `profiles.yml`·`sections.yml`)

  `live.yml`과 `heymoa.yml`은 `openai/` 접두사가 붙었는데 `profiles.yml`·`sections.yml`의
  여섯 자리가 맨이름으로 남았다. 허용 provider를 채우고 기동하면 `call_sites()`가 그 여섯을
  그대로 내고, 게이트웨이가 404를 내서 앱이 요청을 받기 전에 종료된다.
  **빈 허용 목록이 이 결함을 가리고 있었다.**

- **[P2][blocking]** 작은 연결 풀에서 동시 실행 상한이 0이 된다 —
  `infrastructure/container/lanes.py:166-168`

  `pool_size=1, max_overflow=0, max_concurrency=1`이면 `capacity // 3`이 0이고
  `CapacityLimiter(0)`은 anyio가 받는다(리뷰가 실행해서 확인). 첫 회의가 limiter에서
  영원히 기다려 tick이 안 끝난다. 하한 검증도 조합 거부도 없다.

처리: 수용 2건 / 반려 0건

## 회차 2 — HEAD `fd986eb` — 범위: 전체(`origin/proj-42...HEAD`)

1회차 지적 둘은 재발하지 않았다.

- **[P2][blocking]** `effort=none`이 검증에서 빠지는데 전송에서는 안 빠진다 —
  `application/policies/nodes.py:71-73`

  `NONE`이면 `REASONING` 능력을 요구하지 않게 해 뒀는데 `models.build()`는 여전히
  `reasoning={"effort":"none"}`을 싣는다. 그 능력이 없는 provider를 허용하면
  기동은 통과하고 첫 호출이 거절된다. **검증과 전송이 어긋난 자리다.**

- **[P2][blocking]** provider override가 slug 검증을 우회한다 —
  `application/policies/nodes.py:44-54`

  `overrides.linear.model`은 임의 매핑으로 로드되고 `model_copy(update=...)`는
  validator를 안 돌린다. 기동 검증도 기본 provider만 본다. 정상 기동한 뒤 첫 handoff가
  맨이름으로 404가 된다.

- **[P2][blocking]** `register_prompts --check`가 검사를 안 하고 성공한다 —
  `scripts/register_prompts.py:43-45`

  생성자 첫 인자가 `PromptFetchPolicy`로 바뀌었는데 Langfuse client를 넘긴다. 조회가
  전부 실패하고 `audit()`가 `unverified`로 삼킨 뒤 종료 코드 0을 낸다. **이 PR이 만든
  회귀이고, 실패 은폐다.**

- **[P2][사람 결정 대기]** pair 동시성 검사가 정책 이관으로 무력화됐다 —
  `infra/compose.pair.yml:103-105`

  `test_concurrency_clamp.py`가 주던 `LIVE_CONTEXT_MAX_CONCURRENCY=99`가 이제 앱에
  안 닿아 단언이 실패한다. 지적은 맞다. **다만 고치는 방향이 spec의 열린 결정과
  겹친다** — 짝 실행이 정책값을 어떻게 주입할지(manifest 경로를 여는가, 짝 전용
  manifest를 담는가, fixture를 바꾸는가)는 사람이 정하기로 한 자리다.
  **고치지 않고 열어 둔다. 이것이 남은 한 병합은 하지 않는다.**

처리: 수용 3건 / 보류 1건(사람 결정)

## 회차 3 — HEAD `4e7bef7` — 범위: 전체(`origin/proj-42...HEAD`)

1·2회차 지적은 재발하지 않았다.

- **[P1][blast]** 임베딩 요청에 허용 provider 가 안 실린다 — `infrastructure/llm/embeddings.py:18-21`

  채팅은 매 요청에 `provider.only` 를 싣는데 임베딩은 `model` 만 보낸다. 허용 목록이
  `[openai]` 여도 게이트웨이가 다른 provider 를 고를 수 있고, 그때 **회의 전사 원문이
  허용 범위 밖으로 나간다.** 허용 목록이 존재하는 이유가 정확히 그것이다.

  **가정이 아니다.** 실호출로 확인했다 — `openai/text-embedding-3-small` 을 서빙하는
  provider 에 azure 가 있다(`only=[groq]` 오류 메시지가 목록을 되비춘다).
  그리고 `/api/v1/embeddings` 는 `provider.only` 를 지킨다: `[groq]` 404,
  빈 목록 404, `[openai]` 200, `require_parameters` 도 받는다.
  **구현자가 "확인 못 해 보고만 한다"고 남긴 자리이고, 재보니 실을 수 있다.**

- **[P2][blocking]** 기동 검증이 자리별 요구를 모델 단위로 합친다 — `infrastructure/llm/startup.py:90-92`

  `_unique` 가 같은 slug 를 쓰는 자리들의 요구를 합집합으로 만든다. provider A 가
  `tools+reasoning`, B 가 `structured_outputs+reasoning` 이면 채팅은 A, 실시간은 B 로
  실제로는 잘 도는데, 합집합 셋을 한 엔드포인트가 다 갖추지 못해 기동을 막는다.
  **`require_parameters` 를 매 요청에 싣게 된 뒤로 라우팅은 자리별로 갈리므로, 검증만
  자리별이 아니게 남았다.** plan 의 "자리마다 자기 요구를 선언한다"와도 어긋난다.

처리: 수용 2건 / 반려 0건

**회차 예산 3을 넘긴다.** 남은 `P1`·`P2` 를 후속으로 넘기지 않는 것이 규칙이라 4회차로
간다. 3회에 못 끝낸 이유는 매 회차가 **앞 회차 수정이 연 새 표면**을 보고 있기 때문이다 —
2회차에서 요청 본문에 라우팅을 싣기 시작했고, 3회차는 그 라우팅이 임베딩 경로에 없다는
것과 그 변화가 기동 검증의 합집합 판정을 낡게 만들었다는 것을 지적했다. 같은 자리를
반복해서 고치는 재귀는 아니다.

## 회차 4 — HEAD `aba2064` — 범위: 증분(`4e7bef7..HEAD`)

전체 범위로 먼저 돌렸다가 **10분 상한을 넘겨 죽였다.** 프로토콜대로 범위를 좁혀
재시도했다(정상 회차는 2~4분이다).

- 발견 0건. 임베딩 라우팅 본문과 기동 검증의 자리별 판정·slug 캐시 경로에서 새로
  도입된 결함을 찾지 못했다.

처리: 수용 0건 / 반려 0건

**증분 0건으로 병합하지 않는다.** 전체 범위 회차를 한 번 더 돌린다 — 파일 사이의
상호작용은 증분이 못 본다.

## 회차 5 — HEAD `aba2064` — 범위: 전체(`origin/proj-42...HEAD`)

증분 0건으로 안 내리고 전체로 한 번 더 돌린 마지막 관문이다.

- **P1·P2 없음.** 파일 간 상호작용까지 보고 이번 변경이 만든 재현 가능한 결함을
  찾지 못했다.

처리: 수용 0건 / 반려 0건

## 회차 요약

| 회차 | 범위 | P1 | P2 | 무엇이 나왔나 |
|---|---|---|---|---|
| 1 | 전체 | 1 | 1 | slug 이관 절반 · 작은 풀의 상한 0 |
| 2 | 전체 | 0 | 4 | 검증·전송 어긋남 · override 우회 · 검사 회귀 · (pair 보류) |
| 3 | 전체 | 1 | 1 | 임베딩이 허용 목록 우회 · 합집합 판정 |
| 4 | 증분 | 0 | 0 | — |
| 5 | 전체 | 0 | 0 | — |

**예산 3을 넘겨 5회차까지 갔다.** 같은 자리를 반복해 고치는 재귀는 아니었다 — 매 회차가
앞 회차 수정이 연 새 표면을 봤다. 1회차의 validator 가 override 경로를 드러냈고,
2회차의 요청 라우팅이 임베딩 누락과 기동 검증의 합집합 판정을 낡게 만들었다.
**뿌리는 하나다 — 규칙을 한 자리에만 적용하고 나머지를 나중에 발견한 것.**

## 남은 것 — 리뷰가 아니라 사람이 정한다

- `allowed_providers` 초기값. 회의 전사가 지나는 범위이고 채팅·임베딩이 같은 목록을 쓴다
- 짝 실행이 배치 문턱·동시 실행 상한을 주입하는 방법
- 재시도 판정 두 벌(APP-514 의 `_retryable` 과 새 번역). 모르는 실패의 기본값이 반대다
