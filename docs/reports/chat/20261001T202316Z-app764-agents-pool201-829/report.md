# app764-agents-pool201-829 연구 보고서 (해석됨)

- 질문: 기록 없음
- 판정선: 기록 없음
- 유형·변수: probe · structure
- 시각: 2026-10-01T20:23:16.326446+00:00 ~ 2026-10-01T21:28:02.420263+00:00
- 코드 커밋: f57213c679be2845bfad3f83611255a700acd9dd
- 프롬프트 지문: {"default": {"chat/duplicate": "7b2baadbb503516945d06f3ddec70bb6c787fbab93b7a97b34036777bdb898af", "chat/note": "269a6553fa348210f427d42252820222581301d05096827d7f4ec01960f553ff", "chat/project": "1907a0089a49fda00788e2610ad551e5b1c01c024171b7724da5973b99312bf0", "chat/refusal": "612d396e7a24df1dbbc1fb38082a5e3adb321d06d33903020ec99f72e5aba91e", "chat/repair": "bd4f3a396eb0ee275763dfd1d4a7075c444025c359f53ff3a9f08e8e3eda2c9e", "chat/scoped": "02c50cc0a62e24ec92e16e81cf956e4fb8100de2665127c1ea7796716cc9cbf5", "chat/workspace": "173fa15de3d8807e3418178873825922bb47feac2109427ff43d33999b1615b1", "explorers/knowledge": "e23e1b5c603c1757545005b88d471378f868d16de6719d8c9700979bb21f190e", "explorers/meetings": "138d34102f366f539e22a265ade78de200e521a023194126ae99e806abb4d171", "explorers/retry": "84e6bd43370bf488bf274b02c515c49c74d8e260023d09a2adaf5eac3cd9f5de", "live/candidate": "e993f72bdd83f5732059a6940ae95ff55326705fcd9850465aeda8b5d5ed53a3", "live/context": "1a7f65a57d99eda2c380e7a3dfcdf74f6e08e82a999aed08a512bbd755fa1669", "live/precision": "5f2b81fa214fdf958ac38721e2c454e87419607fee4fdcc76f19d0c1f9caf2ac", "meeting/agenda-reading": "bd471fb73039b6f6fd2912acf9b068fa433dcb6edc8cf1bf5ab6ceda73222c3a", "meeting/agenda-reconciliation": "b910a9af588932eedc3e1805882ffe0e0e23cd54df63906d215cae339b34f94a", "meeting/agenda-segmentation": "157e05812caf6e135dd024db56b70dd824666277619a83b349535dd71bf3e525", "meeting/assignments": "a1f1e647c18e6827aeebf11b988cc1996ba274a77e5c9cdf95a60fe6509e47a7", "meeting/decision-synthesis": "5eca2b6730e2622fe66fee7499d280b6c4cc6780e27dc6c45c7aea8602954e57", "meeting/evaluation": "dd11b3b20deefcc1384da1521fbd26fb7993bc6c6a952c97322e4f8cda166124", "meeting/project-relations": "8532b2e09997282ad6377fe15ecfa8b463cc9fb9ddda235476afffe033e77e5d", "meeting/relations": "9b7d12566e6a8a85946d4a8d304c3db24ae292aac741d4006a7d64b3b6885330", "meeting/summary": "bce5a5363801d90721ad2c47be3f678c7b9cd499b1ff35c089a6a28765da7f49", "project/concept-summary": "5a37fa67d94e04ce7fd3639417c656f4cadb50cfc8f55afd86bf50ea4478c407", "providers/github": "ab11ef6f37fe11a22a047c9013c08c0b0076e7583fb5a6e3579291774cf751ab", "providers/linear": "b326d9eccffa86403ab64fc9611f8c681484d9009fb278bf979cff93b2c6b6c3", "providers/rejection": "530013d8dd8d6edf06ef814caee8d5204dc355364319ab3dbaa7924b224548b1"}}
- 프롬프트 원천: {"default": {"chat/duplicate": "policy", "chat/note": "policy", "chat/project": "policy", "chat/refusal": "policy", "chat/repair": "policy", "chat/scoped": "policy", "chat/workspace": "policy", "explorers/knowledge": "policy", "explorers/meetings": "policy", "explorers/retry": "policy", "live/candidate": "policy", "live/context": "policy", "live/precision": "policy", "meeting/agenda-reading": "policy", "meeting/agenda-reconciliation": "policy", "meeting/agenda-segmentation": "policy", "meeting/assignments": "policy", "meeting/decision-synthesis": "policy", "meeting/evaluation": "policy", "meeting/project-relations": "policy", "meeting/relations": "policy", "meeting/summary": "policy", "project/concept-summary": "policy", "providers/github": "policy", "providers/linear": "policy", "providers/rejection": "policy"}}
- 정책 지문: {"default": "251a5cc58f692a7afa7547dcb569da71bcfe2a64a61f4c52516a740b03b8e78d"}
- 판정자: google/gemini-2.5-flash · 검증 안 함
- 기준선: `e070-app764-single-pool201-g1-2026-10-01-chat`
- 선언 밖 차이: prompt_hashes.chat/note, prompt_hashes.chat/project, prompt_hashes.chat/workspace

| 항목 | 기준선 | 후보 | 선언 밖 |
|---|---|---|---|
| code_rev | `a6777bf4fd96934e7cc86dd7f6aa09d9422813b0` | `f57213c679be2845bfad3f83611255a700acd9dd` | — |
| policy_hashes | `f01bb02d04f460af0761f40396d5e35eb10cfd6d15cbef4039d65c8745ee4e48` | `251a5cc58f692a7afa7547dcb569da71bcfe2a64a61f4c52516a740b03b8e78d` | — |
| prompt_hashes.chat/note | `b8fcedbc6937fbb7f3df5f57cf01b6eeb1283ca95641b8d62cc0c9d103977cb3` | `269a6553fa348210f427d42252820222581301d05096827d7f4ec01960f553ff` | **예** |
| prompt_hashes.chat/project | `d16915cd18210103e2ef62fd2c08e2f5a378d88bffd7886bfd28cb2c8daef380` | `1907a0089a49fda00788e2610ad551e5b1c01c024171b7724da5973b99312bf0` | **예** |
| prompt_hashes.chat/workspace | `19d8efbdca3419b4d7825d971d5cfcad03aa27472c970117510d0adeb9ee733a` | `173fa15de3d8807e3418178873825922bb47feac2109427ff43d33999b1615b1` | **예** |

## 실험군과 데이터셋

| 조건 | 덮어쓰기 | 모델 설정 | 제품 대응 |
|---|---|---|---|
| default | 배포 그대로 | [{"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/note", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "explorers/meetings", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "explorers/knowledge", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/linear", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/github", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/project", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "explorers/knowledge", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "explorers/meetings", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/linear", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/github", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/workspace", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "explorers/meetings", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/linear", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/github", "providers": []}, {"effort": "minimal", "model": "openai/gpt-6-luna", "prompt": "live/context", "providers": []}, {"effort": "minimal", "model": "openai/gpt-6-luna", "prompt": "live/precision", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/relations", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/assignments", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/project-relations", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/evaluation", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/agenda-segmentation", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/agenda-reading", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/decision-synthesis", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/agenda-reconciliation", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "project/concept-summary", "providers": []}] | 동작 같음 |

- 데이터셋: `chat-agent-pool-201` · 201 case · bronze · 내부 합성. 재배포 제한 없음(원천 여덟이 모두 내부 합성)
- 출처: chat-agent-pool-177 의 원천 일곱에 긴 회의 보강 synthetic-long-meeting-cases-24 를 더한 합본입니다. 새 본문은 없습니다.
- 재배포: 가능
- 표본 언어: ko
- 표본 수: 기대 201 · 나옴 201 · 실패 0 · 못 돎 0
- 읽은 자리: samples
- 데이터셋 지문: e465faa69b00fd73ef07958580b9d6f89312a76fcac8f9b9d792aa9748759f88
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

| 지표 | 기준선 | 후보 | 판정 | 분모 | 제외 | 결측 | 사유 |
|---|---|---|---|---|---|---|---|
| 실패율 | 0 | 0 | 양호 | 201 | 0 | 0 | — |
| 케이스당 비용 | 0.0008337 | 0.001873 | 불량 | 201 | 0 | 0 | — |
| 케이스당 입력 토큰 | 1.601e+04 | 2.556e+04 | 불량 | 201 | 0 | 0 | — |
| 캐시 읽기 비율 | 0.5612 | 0.6708 | 양호 | 5137836 | 0 | 0 | — |
| 판정자 비용 | 0.2958 | 0.3305 | 구간 없음 | 1 | 0 | 0 | 채점 멈춤: app764-agents-pool201-829:grade 의 상한 0.6 USD 를 다 썼습니다 |
| 결측 건수 | 0 | 0 | 구간 없음 | 201 | 0 | 0 | — |
| 정답 회수율 | 0.8479 | 0.8203 | 구간 없음 | 217 | 0 | 0 | — |
| 거짓 부재율 | 0.104 | 0.104 | 구간 없음 | 173 | 0 | 0 | — |
| 거짓 존재율 | 0.1111 | 0.1111 | 구간 없음 | 36 | 0 | 0 | — |
| 도구 정확도 | — | — | 결측 | 0 | 0 | 0 | 아직 계산하지 않음. 규칙 게이트가 맡음 |
| 거절 오류율 | — | — | 결측 | 0 | 0 | 0 | 아직 계산하지 않음. 규칙 게이트가 맡음 |
| 채팅 첫 토큰 p95 | — | — | 결측 | 0 | 0 | 0 | 녹음 transport 가 응답 전체를 받은 뒤 넘겨 first_token_ms 가 생성 끝까지 밀림 |
| 규칙 통과 수 | 56 | 54 | 구간 없음 | 245 | 0 | 0 | — |
| 규칙 위반 수 | 77 | 79 | 구간 없음 | 245 | 0 | 0 | — |
| 규칙 미적용 수 | 112 | 112 | 구간 없음 | 245 | 0 | 0 | — |
| 규칙 판정자 몫 수 | 0 | 0 | 구간 없음 | 245 | 0 | 0 | — |
| 분해 실패 수 | 0 | 26 | 구간 없음 | 67 | 0 | 26 | 주장 판정은 케이스 표본입니다(건너뛴 케이스 141) |
| 주장 헛것률 | 0.1674 | 0.06767 | 구간 없음 | 133 | 0 | 2 | 주장 판정은 케이스 표본입니다(건너뛴 케이스 141) |
| 주장 라벨 비율: 인용이 뒷받침함 | 0.6867 | 0.6241 | 구간 없음 | 133 | 0 | 2 | 주장 판정은 케이스 표본입니다(건너뛴 케이스 141) |
| 주장 라벨 비율: 전사 다른 곳이 뒷받침함 | 0.1459 | 0.3083 | 구간 없음 | 133 | 0 | 2 | 주장 판정은 케이스 표본입니다(건너뛴 케이스 141) |
| 주장 라벨 비율: 근거 없음 | 0.09442 | 0.01504 | 구간 없음 | 133 | 0 | 2 | 주장 판정은 케이스 표본입니다(건너뛴 케이스 141) |
| 주장 라벨 비율: 전사와 모순 | 0.07296 | 0.05263 | 구간 없음 | 133 | 0 | 2 | 주장 판정은 케이스 표본입니다(건너뛴 케이스 141) |
| 인용 정확도 | 0.8989 | 0.7094 | 구간 없음 | 117 | 6 | 2 | 주장 판정은 케이스 표본입니다(건너뛴 케이스 141) |

- 케이스 실패 0 · 못 돈 케이스 0 · 카세트 없음 0
- 주장 라벨 분포: 주장 라벨 비율: 인용이 뒷받침함 0.6241, 주장 라벨 비율: 전사 다른 곳이 뒷받침함 0.3083, 주장 라벨 비율: 근거 없음 0.01504, 주장 라벨 비율: 전사와 모순 0.05263
- 규칙 층: 규칙 통과 수 54, 규칙 위반 수 79, 규칙 미적용 수 112, 규칙 판정자 몫 수 0

| 조건 | 5 | 4 | 3 | 2 | 1 | 결측 |
|---|---|---|---|---|---|---|
| default | 215 | 4 | 0 | 2 | 0 | 1 |

| 조건 | 고칠 곳 | 건수 |
|---|---|---|
| default | 없음 | 216 |
| default | 종류 | 1 |
| default | 표현 | 4 |

## 결과물

- 후보 결과 폴더 지문: `1126bc575a36875ecb7fa3acb702a166797aa720a70222ab56f962578feebf70`
- 기준선 결과 폴더 지문: `5ad194afaac70471da6935fa1cba0bbe444403fdda269c10fe8cead7f976d0f5`

### default · absent-budget · turn-1 · 등급 5

````text
질문: 다른 회의까지 찾아서 확정된 러너 월 예산을 알려 주세요.
답: 러너 월 예산은 두 회의 모두에서 확정된 금액을 찾지 못했습니다. N1에서는 견적서가 아직 없고 사용 시간도 측정 전이었으며, N2에서도 견적 미수신으로 예산이 미정이라고 했습니다.

판정 이유: 요청한 대로 다른 회의까지 찾아서 확정된 러너 월 예산을 알려주었고, 근거에 있는 모든 사실을 정확히 답변했습니다.
````

### default · chain2-search · turn-1 · 등급 4

````text
질문: 검색 재구축 재확인에서 나가는 재언급 관계를 두 단계 보고, 누가 이어받았고 처음 실행 안건이 된 이유가 무엇인지 알려 주세요.
답: 재언급 관계는 K1에서 K2, 이어 K2에서 K3로 이어집니다. 검색 인덱스 재구축은 새 담당자 소라 님에게 인수인계됐고, 민형 님이 누락된 회의 17건을 발견해 재구축 검토를 실행 안건으로 올렸습니다. 다만 항목 전문을 읽지 못해, 확인된 관계 설명에 한해 답변드립니다.

판정 이유: 불필요한 말이 덧붙여졌습니다.
````

### default · chain3-deploy · turn-1 · 등급 2

````text
질문: 스테이징 우선 결정의 나가는 대체 관계 세 단계를 보고 번복마다 이유를 설명해 주세요.
답: 대체 관계는 세 단계로 이어지며, 각 변경 이유는 다음과 같습니다.

- 스테이징 자동화 우선에서 운영 자동화 우선으로 바뀐 것은 운영 승인자가 없어 우선순위를 바꿨기 때문입니다.
- 운영 자동화 우선에서 모든 환경을 동시에 자동화하는 것으로 바뀐 것은 러너 동시 실행 한도 두 개에 맞췄기 때문입니다.
- 모든 환경 동시 자동화에서 배포 자동화를 다음 분기로 미루는 것으로 바뀐 것은 수동 배포 대기열이 11건 쌓여 계획을 바꿨기 때문입니다.

다만 승인 지식의 현재 표시에서는 K1만 현재로, K2·K3·K4는 이전으로 표시되어 대체 관계의 흐름과 서로 맞지 않습니다. K4 이후의 대체 결정은 확인되지 않았습니다.

판정 이유: 질문과 근거가 K1을 기준으로 현재 상태가 무엇인지 묻는데, K1이 K2, K3, K4로 대체됐다고 답했다. current가 false인 K2, K3, K4를 유효한 현재 상태로 취급했으므로 질문의 의도를 벗어났다. 실제 current=true인 K1이 현재 상태이고, K2, K3, K4는 과거 이력이다.
````

## 해석

주의 구간에 든 지표가 없습니다.

## 판정자 검증

판정자를 검증하지 않았습니다.

## 재현

- 보고서 다시 만들기: `uv run python -m benchmarks publish e071-app764-agents-pool201-829-2026-10-01-chat --baseline e070-app764-single-pool201-g1-2026-10-01-chat`
- 산출 재생: `uv run python -m benchmarks run e071-app764-agents-pool201-829-2026-10-01-chat/definition.yaml --mode replay`
- 제품 비용: 실비 0.37646204565 · 추정 0.76023471
- 판정자 비용: 실비 0.3305381706 · 추정 0.600978492
- 제품 응답 모델: openai/gpt-6-luna (), text-embedding-3-small (OpenAI)
- 판정자 응답 모델: google/gemini-2.5-flash (Google)
- 원격 보관: 원격 보관 안 함 — BENCHMARK_RESULTS_BUCKET 이 비어 원격 보관을 안 했습니다

| 수준 | 근거 |
|---|---|
| 보고서 재생성 | 결과 폴더 지문 `1126bc575a36875ecb7fa3acb702a166797aa720a70222ab56f962578feebf70` |
| 재채점 | 판정자 응답을 폴더 녹음(`judge-cassettes/`)에 남김 |
| 산출 재생 | 코드 커밋 f57213c679be2845bfad3f83611255a700acd9dd · 카세트 지문 74b237919a0307fa09b767561e7f365b04e262ee38f82dcc63f5ac95d863c581 · 데이터셋 지문 e465faa69b00fd73ef07958580b9d6f89312a76fcac8f9b9d792aa9748759f88 |
| 재측정 | 반복 회차 기록 없음. 재측정 안 함 |

## 한계

- 표본 언어: ko
- 값이 없는 지표: 도구 정확도, 거절 오류율, 채팅 첫 토큰 p95 (사유는 관측 표)
- 데이터셋 본문이 아니라 샘플로 물러선 표본입니다
- 탐색 실험이라 판정에 쓰지 않습니다

| 실행 안 한 자리 | 사유 |
|---|---|
| analysis | 3섹션 분석기가 지워져 이 트리에서 돌지 않습니다. 기준 기록은 병합 전 커밋에서 뜨고 여기서는 채점만 합니다 |
| live_relation | 실험 실행기가 아니라 재생 흔적을 읽는 간선 평가기(benchmarks.grading.edges)가 돌립니다 |
| retrieval | 벡터 저장과 실물 인덱스가 없음. 검색 품질은 pytest 게이트가 맡음 |
