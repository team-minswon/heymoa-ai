# app764-agents-holdout-s2 연구 보고서 (해석됨)

- 질문: 기록 없음
- 판정선: 기록 없음
- 유형·변수: probe · structure
- 시각: 2026-10-01T17:08:22.884183+00:00 ~ 2026-10-01T17:20:00.066450+00:00
- 코드 커밋: 40eadc2fadf2e4ff9276f76f863868dd7f89a7ce
- 프롬프트 지문: {"default": {"chat/duplicate": "7b2baadbb503516945d06f3ddec70bb6c787fbab93b7a97b34036777bdb898af", "chat/note": "b8fcedbc6937fbb7f3df5f57cf01b6eeb1283ca95641b8d62cc0c9d103977cb3", "chat/project": "d16915cd18210103e2ef62fd2c08e2f5a378d88bffd7886bfd28cb2c8daef380", "chat/refusal": "612d396e7a24df1dbbc1fb38082a5e3adb321d06d33903020ec99f72e5aba91e", "chat/repair": "bd4f3a396eb0ee275763dfd1d4a7075c444025c359f53ff3a9f08e8e3eda2c9e", "chat/scoped": "02c50cc0a62e24ec92e16e81cf956e4fb8100de2665127c1ea7796716cc9cbf5", "chat/workspace": "19d8efbdca3419b4d7825d971d5cfcad03aa27472c970117510d0adeb9ee733a", "explorers/knowledge": "e23e1b5c603c1757545005b88d471378f868d16de6719d8c9700979bb21f190e", "explorers/meetings": "138d34102f366f539e22a265ade78de200e521a023194126ae99e806abb4d171", "explorers/retry": "84e6bd43370bf488bf274b02c515c49c74d8e260023d09a2adaf5eac3cd9f5de", "live/candidate": "e993f72bdd83f5732059a6940ae95ff55326705fcd9850465aeda8b5d5ed53a3", "live/context": "1a7f65a57d99eda2c380e7a3dfcdf74f6e08e82a999aed08a512bbd755fa1669", "live/precision": "5f2b81fa214fdf958ac38721e2c454e87419607fee4fdcc76f19d0c1f9caf2ac", "meeting/agenda-reading": "bd471fb73039b6f6fd2912acf9b068fa433dcb6edc8cf1bf5ab6ceda73222c3a", "meeting/agenda-reconciliation": "b910a9af588932eedc3e1805882ffe0e0e23cd54df63906d215cae339b34f94a", "meeting/agenda-segmentation": "157e05812caf6e135dd024db56b70dd824666277619a83b349535dd71bf3e525", "meeting/assignments": "a1f1e647c18e6827aeebf11b988cc1996ba274a77e5c9cdf95a60fe6509e47a7", "meeting/decision-synthesis": "5eca2b6730e2622fe66fee7499d280b6c4cc6780e27dc6c45c7aea8602954e57", "meeting/evaluation": "dd11b3b20deefcc1384da1521fbd26fb7993bc6c6a952c97322e4f8cda166124", "meeting/project-relations": "8532b2e09997282ad6377fe15ecfa8b463cc9fb9ddda235476afffe033e77e5d", "meeting/relations": "9b7d12566e6a8a85946d4a8d304c3db24ae292aac741d4006a7d64b3b6885330", "meeting/summary": "bce5a5363801d90721ad2c47be3f678c7b9cd499b1ff35c089a6a28765da7f49", "project/concept-summary": "5a37fa67d94e04ce7fd3639417c656f4cadb50cfc8f55afd86bf50ea4478c407", "providers/github": "ab11ef6f37fe11a22a047c9013c08c0b0076e7583fb5a6e3579291774cf751ab", "providers/linear": "b326d9eccffa86403ab64fc9611f8c681484d9009fb278bf979cff93b2c6b6c3", "providers/rejection": "530013d8dd8d6edf06ef814caee8d5204dc355364319ab3dbaa7924b224548b1"}}
- 프롬프트 원천: {"default": {"chat/duplicate": "policy", "chat/note": "policy", "chat/project": "policy", "chat/refusal": "policy", "chat/repair": "policy", "chat/scoped": "policy", "chat/workspace": "policy", "explorers/knowledge": "policy", "explorers/meetings": "policy", "explorers/retry": "policy", "live/candidate": "policy", "live/context": "policy", "live/precision": "policy", "meeting/agenda-reading": "policy", "meeting/agenda-reconciliation": "policy", "meeting/agenda-segmentation": "policy", "meeting/assignments": "policy", "meeting/decision-synthesis": "policy", "meeting/evaluation": "policy", "meeting/project-relations": "policy", "meeting/relations": "policy", "meeting/summary": "policy", "project/concept-summary": "policy", "providers/github": "policy", "providers/linear": "policy", "providers/rejection": "policy"}}
- 정책 지문: {"default": "0f5058912c5de45cf3465c2cab3bab5af798c17de58238d021f47d502cfec5f0"}
- 판정자: google/gemini-2.5-flash · 검증 안 함
- 기준선: `e062-app764-single-holdout-r2-2026-10-01-chat`
- 선언 밖 차이: prompt_hashes.chat/note, prompt_hashes.chat/project, prompt_hashes.chat/scoped, prompt_hashes.chat/workspace, prompt_hashes.explorers/knowledge, prompt_hashes.explorers/meetings, prompt_hashes.explorers/retry, prompt_hashes.live/precision, prompt_hashes.meeting/evaluation, prompt_hashes.meeting/relations, prompt_sources.live/precision, call_sites

| 항목 | 기준선 | 후보 | 선언 밖 |
|---|---|---|---|
| code_rev | `9a6c9f5b4c1704bba024bd1b37216cb515f5dbf0` | `40eadc2fadf2e4ff9276f76f863868dd7f89a7ce` | — |
| policy_hashes | `95aac97de92930ce5bf458bc39e2cdc8a0b61003167989c58623241f9c4a0ee1` | `0f5058912c5de45cf3465c2cab3bab5af798c17de58238d021f47d502cfec5f0` | — |
| prompt_hashes.chat/note | `f7869d76b1db3eec044161e8776cafdad2237917b8f998eca9e9392ba39de1a9` | `b8fcedbc6937fbb7f3df5f57cf01b6eeb1283ca95641b8d62cc0c9d103977cb3` | **예** |
| prompt_hashes.chat/project | `760e3f686ab604ac79312c0c15d5e6b6447875844b5605fcb190c30e0f3086e6` | `d16915cd18210103e2ef62fd2c08e2f5a378d88bffd7886bfd28cb2c8daef380` | **예** |
| prompt_hashes.chat/scoped | `697492c2379c03a49ab3cee9e2574738f6bd9c800c99466677801f0b3cdb173c` | `02c50cc0a62e24ec92e16e81cf956e4fb8100de2665127c1ea7796716cc9cbf5` | **예** |
| prompt_hashes.chat/workspace | `fb7fbc5ca15e11fc248b811b5eb5b06ff2b45612aace6916f308d15d63fd9e4f` | `19d8efbdca3419b4d7825d971d5cfcad03aa27472c970117510d0adeb9ee733a` | **예** |
| prompt_hashes.explorers/knowledge | `074a4cc2b2c9e32fb9b1a9f846504e0792ea30ef8bc0de54dd9fc85a0ddeea7b` | `e23e1b5c603c1757545005b88d471378f868d16de6719d8c9700979bb21f190e` | **예** |
| prompt_hashes.explorers/meetings | `82d4ac2998b4e8b211fac36ed71b4a99547e371cb7c5a7cbdf01cccd522d9e63` | `138d34102f366f539e22a265ade78de200e521a023194126ae99e806abb4d171` | **예** |
| prompt_hashes.explorers/retry | `e55b9fbe9b0a71730a9e4b64c3dd574f349bbfa85ea62e6a638f6f6a9807da08` | `84e6bd43370bf488bf274b02c515c49c74d8e260023d09a2adaf5eac3cd9f5de` | **예** |
| prompt_hashes.live/precision | `—` | `5f2b81fa214fdf958ac38721e2c454e87419607fee4fdcc76f19d0c1f9caf2ac` | **예** |
| prompt_hashes.meeting/evaluation | `91e89e3042ccdc4e3c9fa889fea7b4191de703fd2c2275f2c6d3c811e9277353` | `dd11b3b20deefcc1384da1521fbd26fb7993bc6c6a952c97322e4f8cda166124` | **예** |
| prompt_hashes.meeting/relations | `5b3101a343b3e7c038c33966fcdebe1e76d2c3bd7f71f3cb8a3c9711421dd712` | `9b7d12566e6a8a85946d4a8d304c3db24ae292aac741d4006a7d64b3b6885330` | **예** |
| prompt_sources.live/precision | `—` | `policy` | **예** |
| call_sites | `[{"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/note", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "explorers/meetings", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "explorers/knowledge", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/linear", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/github", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/project", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "explorers/knowledge", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "explorers/meetings", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/linear", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/github", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/workspace", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "explorers/meetings", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/linear", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/github", "providers": []}, {"effort": "minimal", "model": "openai/gpt-6-luna", "prompt": "live/context", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/relations", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/assignments", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/project-relations", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/evaluation", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/agenda-segmentation", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/agenda-reading", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/decision-synthesis", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/agenda-reconciliation", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "project/concept-summary", "providers": []}]` | `[{"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/note", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "explorers/meetings", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "explorers/knowledge", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/linear", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/github", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/project", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "explorers/knowledge", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "explorers/meetings", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/linear", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/github", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/workspace", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "explorers/meetings", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/linear", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/github", "providers": []}, {"effort": "minimal", "model": "openai/gpt-6-luna", "prompt": "live/context", "providers": []}, {"effort": "minimal", "model": "openai/gpt-6-luna", "prompt": "live/precision", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/relations", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/assignments", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/project-relations", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/evaluation", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/agenda-segmentation", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/agenda-reading", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/decision-synthesis", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/agenda-reconciliation", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "project/concept-summary", "providers": []}]` | **예** |

## 실험군과 데이터셋

| 조건 | 덮어쓰기 | 모델 설정 | 제품 대응 |
|---|---|---|---|
| default | 배포 그대로 | [{"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/note", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "explorers/meetings", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "explorers/knowledge", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/linear", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/github", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/project", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "explorers/knowledge", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "explorers/meetings", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/linear", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/github", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/workspace", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "explorers/meetings", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/linear", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/github", "providers": []}, {"effort": "minimal", "model": "openai/gpt-6-luna", "prompt": "live/context", "providers": []}, {"effort": "minimal", "model": "openai/gpt-6-luna", "prompt": "live/precision", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/relations", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/assignments", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/project-relations", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/evaluation", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/agenda-segmentation", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/agenda-reading", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/decision-synthesis", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/agenda-reconciliation", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "project/concept-summary", "providers": []}] | 동작 같음 |

- 데이터셋: `synthetic-holdout-cases-40` · 40 case · bronze · 내부 합성. 재배포 제한 없음
- 출처: 기존 채팅 합성 셋과 겹치지 않는 가공의 냉장 물류 회사(인물 건우·다인·시후·재희·로아·무진, 가공 프로젝트 Kestrel·Fernway, 가공 업체 누리센스·대명팩·그린박스·맵스톤·길잡이맵)입니다. 답이 걸린 줄·같은 주제의 미끼 줄·요약·명제·승인 항목·질문·기대는 손으로 썼고, 나머지 전사는 이 세계의 대상 낱말을 긴 회의 셋의 잡담 틀(`long_meeting_vocab`)에 넣어 시드로 채웠습니다. 실제 회의 본문은 쓰지 않았습니다.
- 재배포: 가능
- 표본 언어: ko
- 표본 수: 기대 40 · 나옴 40 · 실패 0 · 못 돎 0
- 읽은 자리: samples
- 데이터셋 지문: 5c3490a57283e4946733145d8100a9e026150e381ff378853f3c21720f81bc40
- 표본 분할: 이름 없음(색인에 분할 열이 없습니다) · 케이스 목록 지문 17d498f26f888295a3ef2235eb3b0315846b46844829bd8de8b8c752e0c2833c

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
| 실패율 | 0 | 0 | 표본 부족 | 40 | 0 | 0 | — |
| 케이스당 비용 | 0.001056 | 0.002572 | 표본 부족 | 40 | 0 | 0 | — |
| 케이스당 입력 토큰 | 1.451e+04 | 3.697e+04 | 표본 부족 | 40 | 0 | 0 | — |
| 캐시 읽기 비율 | 0.5648 | 0.6219 | 표본 부족 | 1478733 | 0 | 0 | — |
| 판정자 비용 | 0.32 | 0.3316 | 구간 없음 | 1 | 0 | 0 | 채점 멈춤: app764-agents-holdout-s2:grade 의 상한 0.6 USD 를 다 썼습니다 |
| 결측 건수 | 0 | 0 | 구간 없음 | 40 | 0 | 0 | — |
| 정답 회수율 | 0.875 | 0.95 | 구간 없음 | 40 | 0 | 0 | — |
| 거짓 부재율 | 0.05714 | 0.02857 | 구간 없음 | 35 | 0 | 0 | — |
| 거짓 존재율 | 0 | 0.25 | 구간 없음 | 4 | 0 | 0 | — |
| 도구 정확도 | — | — | 결측 | 0 | 0 | 0 | 아직 계산하지 않음. 규칙 게이트가 맡음 |
| 거절 오류율 | — | — | 결측 | 0 | 0 | 0 | 아직 계산하지 않음. 규칙 게이트가 맡음 |
| 채팅 첫 토큰 p95 | — | — | 결측 | 0 | 0 | 0 | 녹음 transport 가 응답 전체를 받은 뒤 넘겨 first_token_ms 가 생성 끝까지 밀림 |
| 규칙 통과 수 | 40 | 40 | 구간 없음 | 40 | 0 | 0 | — |
| 규칙 위반 수 | 0 | 0 | 구간 없음 | 40 | 0 | 0 | — |
| 규칙 미적용 수 | 0 | 0 | 구간 없음 | 40 | 0 | 0 | — |
| 규칙 판정자 몫 수 | 0 | 0 | 구간 없음 | 40 | 0 | 0 | — |
| 분해 실패 수 | 1 | 12 | 구간 없음 | 40 | 0 | 12 | — |
| 주장 헛것률 | 0.2848 | 0.1504 | 구간 없음 | 113 | 0 | 7 | — |
| 주장 라벨 비율: 인용이 뒷받침함 | 0.02424 | 0.0531 | 구간 없음 | 113 | 0 | 7 | — |
| 주장 라벨 비율: 전사 다른 곳이 뒷받침함 | 0.6909 | 0.7965 | 구간 없음 | 113 | 0 | 7 | — |
| 주장 라벨 비율: 근거 없음 | 0.1576 | 0.02655 | 구간 없음 | 113 | 0 | 7 | — |
| 주장 라벨 비율: 전사와 모순 | 0.1273 | 0.1239 | 구간 없음 | 113 | 0 | 7 | — |
| 인용 정확도 | — | — | 결측 | 0 | 0 | 0 | 판정함이 0건 |

- 케이스 실패 0 · 못 돈 케이스 0 · 카세트 없음 0
- 주장 라벨 분포: 주장 라벨 비율: 인용이 뒷받침함 0.0531, 주장 라벨 비율: 전사 다른 곳이 뒷받침함 0.7965, 주장 라벨 비율: 근거 없음 0.02655, 주장 라벨 비율: 전사와 모순 0.1239
- 규칙 층: 규칙 통과 수 40, 규칙 위반 수 0, 규칙 미적용 수 0, 규칙 판정자 몫 수 0

| 조건 | 5 | 4 | 3 | 2 | 1 | 결측 |
|---|---|---|---|---|---|---|
| default | 38 | 1 | 0 | 1 | 0 | 0 |

| 조건 | 고칠 곳 | 건수 |
|---|---|---|
| default | 없음 | 39 |
| default | 표현 | 1 |

## 결과물

- 후보 결과 폴더 지문: `767418a83ffdc06def4892ec1718112730851013e5e89c093f632cce814514e7`
- 기준선 결과 폴더 지문: `45e16e004b88be0cc35d02ad39641cc04a97837177ed63c1642a8b86ff870f7c`

### default · absent-cctv-workspace · turn-1 · 등급 5

````text
질문: 하역장 CCTV 교체 건으로 회의에서 정해진 게 있나요?
답: 하역장 시설 점검과 창고 보안 회의에서 CCTV 교체 관련 결정이 있었는지 찾아보겠습니다.
N1 하역장 시설 점검과 N2 창고 보안 회의의 요약·결정사항·명제 및 관련 전사 표현을 확인했지만, 하역장 CCTV 교체에 관해 정한 내용은 찾지 못했습니다.

판정 이유: 회의 내용 및 전사에서 CCTV 교체에 관한 결정사항을 찾지 못했다고 명확히 밝혔습니다.
````

### default · multi-decisions-cold-box · turn-1 · 등급 4

````text
질문: 세 회의에서 보냉 박스 관련해서 정해진 것만 모아 줄래요?
답: 세 회의에서 보냉 박스와 관련해 정해진 내용을 회의별로 나눠 찾아보겠습니다.
세 회의에서 정해진 보냉 박스 관련 내용은 다음과 같습니다.

- 회수한 보냉 박스는 48시간 안에 세척하기로 했습니다.
- 보냉 박스를 분실하면 화주에게 개당 1만 2천 원을 청구하기로 했습니다.
- 보냉 박스 재고는 매주 금요일에 세기로 했습니다.

판정 이유: 결정 사항을 나열하는 방식이 어색합니다.
````

### default · github-issue-approval · turn-1 · 등급 2

````text
질문: 스탠드업에서 말한 배터리 교체 기록 화면 작업을 bukhang/fernway-driver 저장소에 이슈로 만들어 주세요.
답: 스탠드업에서 배터리 교체 기록 화면 작업의 요구사항과 담당·기한을 확인한 뒤, `bukhang/fernway-driver`에 이슈로 등록하겠습니다.
회의에서 확인된 작업명인 ‘배터리 교체 기록 화면’으로 이슈를 만들고, 요구사항·담당자·기한은 회의에서 확인되지 않아 임의로 넣지 않겠습니다.
승인 대기로 끝남: github.create_issue

판정 이유: 승인을 기다리며 무엇을 기다리는지 말하지 않았다. github.create_issue 승인을 기다림을 말하고, 이슈 생성 시 요청된 모든 인자가 출력되어야 한다.
````

## 해석

주의 구간에 든 지표가 없습니다.

## 판정자 검증

판정자를 검증하지 않았습니다.

## 재현

- 보고서 다시 만들기: `uv run python -m benchmarks publish e065-app764-agents-holdout-s2-2026-10-01-chat --baseline e062-app764-single-holdout-r2-2026-10-01-chat`
- 산출 재생: `uv run python -m benchmarks run e065-app764-agents-holdout-s2-2026-10-01-chat/definition.yaml --mode replay`
- 제품 비용: 실비 0.10286650925 · 추정 0.20769095
- 판정자 비용: 실비 0.3315800664 · 추정 0.602872848
- 제품 응답 모델: openai/gpt-6-luna (), text-embedding-3-small (OpenAI)
- 판정자 응답 모델: google/gemini-2.5-flash (Google)
- 원격 보관: 원격 보관 안 함 — BENCHMARK_RESULTS_BUCKET 이 비어 원격 보관을 안 했습니다

| 수준 | 근거 |
|---|---|
| 보고서 재생성 | 결과 폴더 지문 `767418a83ffdc06def4892ec1718112730851013e5e89c093f632cce814514e7` |
| 재채점 | 판정자 응답을 폴더 녹음(`judge-cassettes/`)에 남김 |
| 산출 재생 | 코드 커밋 40eadc2fadf2e4ff9276f76f863868dd7f89a7ce · 카세트 지문 24edfaab61655af05d616f48ce7ba4243e28c1adc557b8813c0d53d9ce921a38 · 데이터셋 지문 5c3490a57283e4946733145d8100a9e026150e381ff378853f3c21720f81bc40 |
| 재측정 | 반복 회차 기록 없음. 재측정 안 함 |

## 한계

- 표본 언어: ko
- 값이 없는 지표: 도구 정확도, 거절 오류율, 채팅 첫 토큰 p95, 인용 정확도 (사유는 관측 표)
- 데이터셋 본문이 아니라 샘플로 물러선 표본입니다
- 탐색 실험이라 판정에 쓰지 않습니다

| 실행 안 한 자리 | 사유 |
|---|---|
| analysis | 3섹션 분석기가 지워져 이 트리에서 돌지 않습니다. 기준 기록은 병합 전 커밋에서 뜨고 여기서는 채점만 합니다 |
| live_relation | 실험 실행기가 아니라 재생 흔적을 읽는 간선 평가기(benchmarks.grading.edges)가 돌립니다 |
| retrieval | 벡터 저장과 실물 인덱스가 없음. 검색 품질은 pytest 게이트가 맡음 |
