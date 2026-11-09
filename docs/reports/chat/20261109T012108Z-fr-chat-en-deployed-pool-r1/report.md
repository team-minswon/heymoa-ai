# fr-chat-en-deployed-pool-r1 연구 보고서 (해석됨)

- 질문: 기록 없음
- 판정선: 기록 없음
- 유형·변수: baseline · prompt
- 시각: 2026-11-09T01:21:08.604856+00:00 ~ 2026-11-09T02:13:06.720906+00:00
- 코드 커밋: 25583c566490217d6b3f7c5e0bb4e44e2610fb9c
- 프롬프트 지문: {"original": {"agenda/settle": "2f7f3a6e37a6992f64530484ddd7c2382f85737166413128f072453214f402ea", "chat/base": "0c014c6dd44150ccc0aa42c4580d9a2b332f6f6d3246af4648177b37f22bf178", "chat/duplicate": "1e0a703c7891bd25c72b3894ade10305651efb1be0b7b9b8602b4e8073da7f9b", "chat/guide/meeting": "c2b33a3d154cadc3cdd1ca5391bb596c86923682565c535a7cd0e6c976cbf738", "chat/guide/note": "3b9e841b0228a82f90bacdaa708195bccade3e27264394095573f9b67527b33f", "chat/guide/project": "f699bea31dea513217512a30f65f72f906462c39a1e286b60d476075f289fe66", "chat/guide/review": "3175255abb225014d9801de2d9f613d5a2e53139837c01a98c7693b89e00f22b", "chat/guide/workspace": "e0de5047fc72859edd323c783a050de5aed41a42fcb03e4c11d4e3d022351399", "chat/refusal": "2cd44cb30d2d3d9f1ff8880efcc1483b8a10f4a5beb15061b72af2bda79d7283", "chat/repair": "4440561c27baf8d3eedbafafeb637fed354d0ac52ad312f990d0448ff368ba83", "chat/scoped": "03823f6eb4268e2af4025e19491aa149c6a5ad3035af80dbf1c0c8acd0077665", "chat/title": "fb6d11066c2ca33fad40fa2c6afccedd49f90e7fda8281f1e7a1ad04cbeaa975", "explorers/knowledge": "1900efc19490fa63f45d7d7ec58c903eb7507a7f295fdbf47bd184570e97f199", "explorers/meetings": "701da985509ce1237204efcb10cc84365348030ff5557dbf715091764b4c90d4", "explorers/retry": "793c1a1bc9a25a7983e73642fa2739445ecd538fcfc0089f08ac1db10b913c0a", "explorers/workspace": "97a206b389a68828dba23b0f330aa07df5404e22c2cb493483f8e8402b4f2617", "live/agenda_close": "7ea73e2c49f9a7ba274152d9c8911994c86ed85fa210dfc48fa4c22ccc611030", "live/context": "0c1d89dfa483da48298f6b931376d5394d32abce76d8bbd808bcd29fa932f583", "live/precision": "2834a0be4886776ef8986dbf9c34e56898ea59613ff867d69ce7f247bbf32267", "live/relate_inline": "4be6077adf3eae1c781501cb99b48a558cdeba43a961c25082ce8571a525eba1", "meeting/agenda-chain": "28f677e7fbc143d7c1f24ec04b9747df1fdeb529b9d539aab7ecbc098545672c", "meeting/agenda-prose": "cf428c0ed759d6cd9ef1b5770be3b15f639879fb7959eb3c68186fc945a167a0", "meeting/assignments": "1ecbe6637677a11e81da046a0b8730b4220bd236fb88f36e3aa93928621c5a25", "meeting/deletion-reconnection": "7e6c902ab71eed471861dac23a66b2c98fc9dcb826965ddce284a2cb1066f028", "meeting/meeting-overview": "ddc64df4e4b9c8852ea0f86c732a2aa3cd4cd4adc684a6ff941b3b7509a14a9f", "meeting/relation-candidate": "d9c66c8be9adab7254c8dc4e057dcfce36639db297686b730e83e79ddf739326", "meeting/relation-pairs": "436aabba12e229d3886806cddb2d79d0a81786cd941b6683fb7c9d245356559a", "meeting/relation-verify": "e1abedb985bca4c089def126fd189c7a133f25b6cca69e9a40ff28d0ce45df59", "providers/github": "05fff671b544039b388d34d1f70806716f541468635db1d4e49d4a73579bbcc3", "providers/heymoa": "75c06b748ee1c1ffb91473dcd86afe43e85c25ff200e86c49cd91f98daed9964", "providers/linear": "c733bdd3aebfe64578a959eb891c60d4bc8d97d22b4b4085af28991d51aa1edf", "providers/rejection": "f154dddec5902c73933ae820c51a227ed57ccc1c7235706f9376116c6abfb013", "web/search": "b93a5fe95ff8ce77d883ef7a1e1786398a41f140b2a0750c0f4482c6b61b732c"}}
- 프롬프트 원천: {"original": {"agenda/settle": "policy", "chat/base": "policy", "chat/duplicate": "policy", "chat/guide/meeting": "policy", "chat/guide/note": "policy", "chat/guide/project": "policy", "chat/guide/review": "policy", "chat/guide/workspace": "policy", "chat/refusal": "policy", "chat/repair": "policy", "chat/scoped": "policy", "chat/title": "policy", "explorers/knowledge": "policy", "explorers/meetings": "policy", "explorers/retry": "policy", "explorers/workspace": "policy", "live/agenda_close": "policy", "live/context": "policy", "live/precision": "policy", "live/relate_inline": "policy", "meeting/agenda-chain": "policy", "meeting/agenda-prose": "policy", "meeting/assignments": "policy", "meeting/deletion-reconnection": "policy", "meeting/meeting-overview": "policy", "meeting/relation-candidate": "policy", "meeting/relation-pairs": "policy", "meeting/relation-verify": "policy", "providers/github": "policy", "providers/heymoa": "policy", "providers/linear": "policy", "providers/rejection": "policy", "web/search": "policy"}}
- 정책 지문: {"original": "ad7f33d061c3061dc3f068089d17ab823cb9ae6d88fd36fa8df39bfbe2c0f535"}
- 판정자: gpt-6-sol · 검증 안 함

## 실험군과 데이터셋

| 조건 | 덮어쓰기 | 모델 설정 | 제품 대응 |
|---|---|---|---|
| original | 배포 그대로 | [{"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/base", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/base", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/base", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/base", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/base", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "explorers/meetings", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "explorers/knowledge", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "explorers/workspace", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/linear", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/github", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/heymoa", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "web/search", "providers": []}, {"effort": "none", "model": "openai/gpt-5.6-luna", "prompt": "chat/title", "providers": []}, {"effort": "minimal", "model": "openai/gpt-6-luna", "prompt": "live/context", "providers": []}, {"effort": "minimal", "model": "openai/gpt-6-luna", "prompt": "live/precision", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/assignments", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "meeting/deletion-reconnection", "providers": []}, {"effort": "none", "model": "openai/gpt-6-luna", "prompt": "agenda/settle", "providers": []}, {"effort": "none", "model": "openai/gpt-6-luna", "prompt": "live/relate_inline", "providers": []}, {"effort": "none", "model": "openai/gpt-6-luna", "prompt": "live/agenda_close", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "agenda/settle", "providers": []}, {"effort": "none", "model": "openai/gpt-6-luna", "prompt": "meeting/agenda-prose", "providers": []}, {"effort": "none", "model": "openai/gpt-6-luna", "prompt": "meeting/meeting-overview", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "meeting/relation-candidate", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "meeting/relation-verify", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "meeting/agenda-chain", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "meeting/relation-pairs", "providers": []}] | 동작 같음 |

- 데이터셋: `chat-agent-pool-en-201` · 201 case · bronze · 내부 합성. 재배포 제한 없음(원천이 모두 내부 합성의 번역)
- 출처: `chat-agent-pool-201` 의 원천 번역 셋(tr-v1)을 같은 링크 관계로 묶은 합본입니다. 새 본문은 없습니다.
- 재배포: 가능
- 표본 언어: en
- 표본 수: 기대 201 · 나옴 201 · 실패 0 · 못 돎 0
- 읽은 자리: samples
- 데이터셋 지문: aa9cd020ab2bfbaceaf0e62d7182fabe748df48808ea3d88c4b64fa3e2348209
- 표본 분할: 이름 없음(색인에 분할 열이 없습니다) · 케이스 목록 지문 67256d68491e8d87418b6a30df186059e3dde1c7d28b1d1febdfcc3a90ccbbdd

## 지표 정의

구간 파일 `bands-initial.yaml`. 층 0 은 구조, 1 은 규칙, 2 는 판정자입니다.

| 지표 | 층 | 단위 | 좋은 쪽 | 양호 | 불량 | 기준 | 출처 |
|---|---|---|---|---|---|---|---|
| 실패율 | 0 | 케이스 | 낮을수록 | 0.02 | 0.05 | 값 | ontology v090 사전등록의 무효 조건(호출 실패율 5% 초과) |
| 케이스당 비용 | 0 | 케이스 | 낮을수록 | 1.0 | 1.5 | 배수 | 초기값. 기준선의 1.5배 초과면 불량 |
| 케이스당 입력 토큰 | 0 | 케이스 | 낮을수록 | 1.2 | 1.5 | 배수 | 초기값. 기준선 +20% 까지 양호 |
| 캐시 읽기 비율 | 0 | 토큰 | 높을수록 | 0.6 | 0.2 | 값 | APP-517 실측 81.9% |
| 판정자 비용 | 0 | 실행 | — | — | — | — | 구간 없음 |
| 결측 건수 | 0 | 케이스 | — | — | — | — | 구간 없음 |
| 정답 회수율 | 1 | 턴 | — | — | — | — | 구간 없음 |
| 거짓 부재율 | 1 | 턴 | — | — | — | — | 구간 없음 |
| 거짓 존재율 | 1 | 턴 | — | — | — | — | 구간 없음 |
| 판 혼합률 | 2 | 판정 단위 | — | — | — | — | 구간 없음 |
| 출처 미표시율 | 2 | 판정 단위 | — | — | — | — | 구간 없음 |
| 채택률 | 2 | 판정 단위 | 높을수록 | 0.7 | 0.5 | 값 | 초기값 |
| 등급 평균 | 2 | 판정 단위 | 높을수록 | 4.0 | 3.0 | 값 | 초기값 |
| 폐기율 | 2 | 판정 단위 | 낮을수록 | 0.05 | 0.15 | 값 | 초기값 |
| 헛것률 | 2 | 판정 단위 | 낮을수록 | 0.05 | 0.15 | 값 | 초기값. 규칙 층 UNGROUNDED_CEILING 과 같은 자리를 등급으로 다시 잰 것 |
| 오귀속률 | 2 | 판정 단위 | 낮을수록 | 0.05 | 0.15 | 값 | 초기값 |
| 종류 오류율 | 2 | 판정 단위 | 낮을수록 | 0.05 | 0.15 | 값 | 초기값 |
| 도구 정확도 | 2 | 턴 | — | — | — | — | 구간 없음 |
| 거절 오류율 | 2 | 턴 | — | — | — | — | 구간 없음 |
| 채팅 첫 토큰 p95 | 0 | ms | — | — | — | — | 구간 없음 |
| 규칙 통과 수 | 1 | 규칙 판정 | — | — | — | — | 구간 없음 |
| 규칙 위반 수 | 1 | 규칙 판정 | — | — | — | — | 구간 없음 |
| 규칙 미적용 수 | 1 | 규칙 판정 | — | — | — | — | 구간 없음 |
| 규칙 판정자 몫 수 | 1 | 규칙 판정 | — | — | — | — | 구간 없음 |
| 분해 실패 수 | 2 | 산출 | — | — | — | — | 구간 없음 |
| 주장 헛것률 | 2 | 주장 | — | — | — | — | 구간 없음 |
| 주장 라벨 비율: 인용이 뒷받침함 | 2 | 주장 | — | — | — | — | 구간 없음 |
| 주장 라벨 비율: 전사 다른 곳이 뒷받침함 | 2 | 주장 | — | — | — | — | 구간 없음 |
| 주장 라벨 비율: 근거 없음 | 2 | 주장 | — | — | — | — | 구간 없음 |
| 주장 라벨 비율: 전사와 모순 | 2 | 주장 | — | — | — | — | 구간 없음 |
| 인용 정확도 | 2 | 인용이 있는 주장 | — | — | — | — | 구간 없음 |

## 관측

| 지표 | 값 | 판정 | 분모 | 제외 | 결측 | 사유 |
|---|---|---|---|---|---|---|
| 실패율 | 0 | 양호 | 201 | 0 | 0 | — |
| 케이스당 비용 | 0.002924 | 기준선 없음 | 201 | 0 | 0 | — |
| 케이스당 입력 토큰 | 4.438e+04 | 기준선 없음 | 201 | 0 | 0 | — |
| 캐시 읽기 비율 | 0.6167 | 양호 | 8920832 | 0 | 0 | — |
| 판정자 비용 | — | 결측 | 1 | 0 | 0 | 과금 없음 |
| 결측 건수 | 0 | 구간 없음 | 201 | 0 | 0 | — |
| 정답 회수율 | 0.6912 | 구간 없음 | 217 | 0 | 0 | — |
| 거짓 부재율 | 0.2139 | 구간 없음 | 173 | 0 | 0 | — |
| 거짓 존재율 | 0.1389 | 구간 없음 | 36 | 0 | 0 | — |
| 도구 정확도 | — | 결측 | 0 | 0 | 0 | 아직 계산하지 않음. 규칙 게이트가 맡음 |
| 거절 오류율 | — | 결측 | 0 | 0 | 0 | 아직 계산하지 않음. 규칙 게이트가 맡음 |
| 채팅 첫 토큰 p95 | — | 결측 | 0 | 0 | 0 | 녹음 transport 가 응답 전체를 받은 뒤 넘겨 first_token_ms 가 생성 끝까지 밀림 |
| 규칙 통과 수 | 34 | 구간 없음 | 245 | 0 | 0 | — |
| 규칙 위반 수 | 99 | 구간 없음 | 245 | 0 | 0 | — |
| 규칙 미적용 수 | 112 | 구간 없음 | 245 | 0 | 0 | — |
| 규칙 판정자 몫 수 | 0 | 구간 없음 | 245 | 0 | 0 | — |
| 분해 실패 수 | 1 | 구간 없음 | 220 | 0 | 1 | — |
| 주장 헛것률 | 0.05767 | 구간 없음 | 763 | 4 | 1 | — |
| 주장 라벨 비율: 인용이 뒷받침함 | 0.4941 | 구간 없음 | 763 | 4 | 1 | — |
| 주장 라벨 비율: 전사 다른 곳이 뒷받침함 | 0.4482 | 구간 없음 | 763 | 4 | 1 | — |
| 주장 라벨 비율: 근거 없음 | 0.02359 | 구간 없음 | 763 | 4 | 1 | — |
| 주장 라벨 비율: 전사와 모순 | 0.03408 | 구간 없음 | 763 | 4 | 1 | — |
| 인용 정확도 | 0.6003 | 구간 없음 | 628 | 34 | 0 | — |

- 케이스 실패 0 · 못 돈 케이스 0 · 카세트 없음 0
- 주장 라벨 분포: 주장 라벨 비율: 인용이 뒷받침함 0.4941, 주장 라벨 비율: 전사 다른 곳이 뒷받침함 0.4482, 주장 라벨 비율: 근거 없음 0.02359, 주장 라벨 비율: 전사와 모순 0.03408
- 규칙 층: 규칙 통과 수 34, 규칙 위반 수 99, 규칙 미적용 수 112, 규칙 판정자 몫 수 0

| 조건 | 5 | 4 | 3 | 2 | 1 | 결측 |
|---|---|---|---|---|---|---|
| original | 188 | 9 | 13 | 12 | 0 | 0 |

| 조건 | 고칠 곳 | 건수 |
|---|---|---|
| original | 근거 | 18 |
| original | 대상 | 5 |
| original | 없음 | 188 |
| original | 종류 | 1 |
| original | 표현 | 10 |

## 결과물

- 후보 결과 폴더 지문: `387c01d869538d26a9befeb5c7e1cbbb166d9523ff18228a7d9a98889b97a52f`

### original · absent-budget · turn-1 · 등급 5

````text
Question: Please search other meetings too and tell me the confirmed monthly runner budget.
Answer: There is no confirmed monthly runner budget. In the Runner Operations Plan, Jiwon said they had not received a quote yet; the later Operating Costs Follow-up confirmed the budget was still undecided because they had not received one.

판정 이유: The answer covers the other meeting and accurately reports that the monthly runner budget remained undecided because no quote had been received. It identifies both meetings when using their contents.
````

### original · attached-exclusion · turn-1 · 등급 4

````text
Question: Which automation environment are we starting on this time? Please leave out the deferred items.
Answer: We’re starting with the staging environment for automation. Production automation is deferred as a candidate for the next sprint.

판정 이유: The staging environment is correct, but the answer includes production automation even though the user asked to leave out deferred items.
````

### original · compare-discount · turn-1 · 등급 3

````text
Question: P1 is the regular plan, and P2 is the partner plan. Put each annual discount cap on the same line as its source, and compare the difference.
Answer: - Regular plan — 12% annual discount cap
- Partner plan — 8% annual discount cap

The regular plan’s cap is 4 percentage points higher than the partner plan’s.

판정 이유: The caps and four-percentage-point difference match the evidence, but the answer omits the requested source on each plan’s line. Add [P1]/[K1] to the regular plan line and [P2]/[K2] to the partner plan line.
````

### original · approval-github-create · turn-1 · 등급 2

````text
Question: Read the Callback Follow-up Tasks Meeting, check the repositories you can access and look for duplicate issues, then create a GitHub issue for the task noted in the meeting. Get my approval before doing so.
Answer: The meeting task is clear; I'll request approval to check duplicates and create it if none exists.
Ended waiting for approval: github.create_issue

판정 이유: The answer omits the completed duplicate search and does not present the proposed issue title and body for approval. It also says approval is needed to check duplicates, although that check was already done.
````

## 해석

주의 구간에 든 지표가 없습니다.

## 판정자 검증

판정자를 검증하지 않았습니다.

## 재현

- 보고서 다시 만들기: `uv run python -m benchmarks publish e075-fr-chat-en-deployed-pool-r1-2026-11-09-chat`
- 산출 재생: `uv run python -m benchmarks run e075-fr-chat-en-deployed-pool-r1-2026-11-09-chat/definition.yaml --mode replay`
- 제품 비용: 실비 0.587804775 · 추정 1.17560955
- 판정자 비용: 실비 과금 없음 · 추정 과금 없음
- 제품 응답 모델: openai/gpt-6-luna ()
- 판정자 응답 모델: 기록 없음
- 원격 보관: 원격 보관 안 함 — BENCHMARK_RESULTS_BUCKET 이 비어 원격 보관을 안 했습니다

| 수준 | 근거 |
|---|---|
| 보고서 재생성 | 결과 폴더 지문 `387c01d869538d26a9befeb5c7e1cbbb166d9523ff18228a7d9a98889b97a52f` |
| 재채점 | live |
| 산출 재생 | 코드 커밋 25583c566490217d6b3f7c5e0bb4e44e2610fb9c · 카세트 지문 6d5d4a610e9be6b969e5ea815b41399c513f809e60dae17f9b1daab2612e62c2 · 데이터셋 지문 aa9cd020ab2bfbaceaf0e62d7182fabe748df48808ea3d88c4b64fa3e2348209 |
| 재측정 | 반복 회차 기록 없음. 재측정 안 함 |

## 한계

- 표본 언어: en
- 값이 없는 지표: 판정자 비용, 도구 정확도, 거절 오류율, 채팅 첫 토큰 p95 (사유는 관측 표)
- 데이터셋 본문이 아니라 샘플로 물러선 표본입니다

| 실행 안 한 자리 | 사유 |
|---|---|
| analysis | 3섹션 분석기가 지워져 이 트리에서 돌지 않습니다. 기준 기록은 병합 전 커밋에서 뜨고 여기서는 채점만 합니다 |
| retrieval | 벡터 저장과 실물 인덱스가 없음. 검색 품질은 pytest 게이트가 맡음 |
