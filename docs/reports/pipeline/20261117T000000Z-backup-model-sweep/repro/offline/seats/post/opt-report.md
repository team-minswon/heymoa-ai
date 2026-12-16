
## verify  단위 276 · 묶음 75 · 목표=sol · 묶음 단위 반반 분할 20회
luna↔sol 보류 κ 평균 0.42 (sd 0.05)
선택 절차(분할마다 튜닝에서 고르고 보류에서 잼): 보류 κ 평균 0.62 (sd 0.10) · 튜닝 κ 평균 0.71 · 가장 자주 뽑힌 설정 pplx-decider-v1.2[cond] (6/20)
확정 설정: drex-max[choice] + pplx-decider-v1.2[link] + pplx-decider-v1.2[full] 문턱 0.85 · 보류 κ 0.67±0.07 (튜닝 0.68) · $0.055/천 건 · p50 0.66s · 그 외 보류 κ luna=0.38, sol∧sonnet=0.81

파레토(보류 κ 평균·$/천 건·p50)
| 설정 | 문턱(중앙) | 보류 κ | 튜닝 κ | $/천 건 | p50 s | 그 외 보류 κ |
|---|---|---|---|---|---|---|
| drex-max[link] + d1.2-ultra[cond] | 0.78 | 0.70±0.10 | 0.67 | 0.065 | 0.67 | luna=0.33, sol∧sonnet=0.84 |
| drex-max[choice] + pplx-decider-v1.2[link] + d1.2-ultra[cond] | 0.88 | 0.68±0.09 | 0.66 | 0.072 | 0.65 | luna=0.35, sol∧sonnet=0.84 |
| drex-max[choice] + d1.2-ultra[cond] | 0.85 | 0.68±0.10 | 0.66 | 0.063 | 0.64 | luna=0.34, sol∧sonnet=0.82 |
| pplx-decider-v1.2[link] + d1.2-ultra[cond] | 0.85 | 0.67±0.08 | 0.66 | 0.046 | 0.55 | luna=0.34, sol∧sonnet=0.84 |
| pplx-decider-v1.2[link] + pplx-decider-v1.2[full] | 0.85 | 0.66±0.06 | 0.64 | 0.029 | 0.59 | luna=0.39, sol∧sonnet=0.81 |
| pplx-decider-v1.2[cond] | 0.93 | 0.65±0.12 | 0.65 | 0.016 | 0.56 | luna=0.37, sol∧sonnet=0.78 |
| d1.2-ultra[cond] | 0.78 | 0.62±0.09 | 0.64 | 0.037 | 0.53 | luna=0.37, sol∧sonnet=0.75 |
| d1.2-ultra[choice] | 0.82 | 0.61±0.08 | 0.61 | 0.017 | 0.51 | luna=0.35, sol∧sonnet=0.78 |
| pplx-decider-v1.2[choice] | 0.95 | 0.57±0.09 | 0.60 | 0.009 | 0.55 | luna=0.38, sol∧sonnet=0.71 |
| jev-1.14[choice] | 0.90 | 0.57±0.09 | 0.47 | 0.033 | 0.39 | luna=0.38, sol∧sonnet=0.86 |

튜닝 κ 상위 8
| 설정 | 문턱(중앙) | 튜닝 κ | 보류 κ | $/천 건 | p50 s |
|---|---|---|---|---|---|
| pplx-decider-v1.2[link] + drex-max[cond] + pplx-decider-v1.2[full] | 0.82 | 0.69 | 0.67 | 0.097 | 0.75 |
| drex-max[choice] + pplx-decider-v1.2[link] + drex-max[cond] | 0.82 | 0.69 | 0.69 | 0.103 | 0.79 |
| pplx-decider-v1.2[link] + drex-max[cond] | 0.80 | 0.69 | 0.68 | 0.078 | 0.70 |
| drex-max[cond] + pplx-decider-v1.2[full] | 0.80 | 0.68 | 0.65 | 0.088 | 0.75 |
| drex-max[choice] + pplx-decider-v1.2[link] + pplx-decider-v1.2[full] | 0.85 | 0.68 | 0.67 | 0.055 | 0.66 |
| drex-max[link] + d1.2-ultra[cond] | 0.78 | 0.67 | 0.70 | 0.065 | 0.67 |
| drex-max[choice] + drex-max[link] + d1.2-ultra[cond] | 0.82 | 0.67 | 0.68 | 0.091 | 0.75 |
| pplx-decider-v1.2[link] + drex-max[cond] + d1.2-ultra[cond] | 0.80 | 0.67 | 0.64 | 0.115 | 0.72 |

## pairs  단위 319 · 묶음 30 · 목표=sol · 묶음 단위 반반 분할 20회
luna↔sol 보류 κ 평균 0.40 (sd 0.10)
선택 절차(분할마다 튜닝에서 고르고 보류에서 잼): 보류 κ 평균 0.56 (sd 0.18) · 튜닝 κ 평균 0.70 · 가장 자주 뽑힌 설정 pplx-decider-v1.2[cond] + gemini-decision-1[cond] (4/20)
확정 설정: pplx-decider-v1.2[cond] + gemini-decision-1[cond] 문턱 0.53 · 보류 κ 0.64±0.18 (튜닝 0.64) · $0.131/천 건 · p50 0.60s · 그 외 보류 κ luna=0.46, sol∧sonnet=0.65

파레토(보류 κ 평균·$/천 건·p50)
| 설정 | 문턱(중앙) | 보류 κ | 튜닝 κ | $/천 건 | p50 s | 그 외 보류 κ |
|---|---|---|---|---|---|---|
| pplx-decider-v1.2[full] + gemini-decision-1[cond] | 0.53 | 0.65±0.20 | 0.63 | 0.135 | 0.62 | luna=0.52, sol∧sonnet=0.66 |
| pplx-decider-v1.2[cond] + gemini-decision-1[cond] | 0.53 | 0.64±0.18 | 0.64 | 0.131 | 0.60 | luna=0.46, sol∧sonnet=0.65 |
| d1.2-ultra[full] + gemini-decision-1[cond] | 0.35 | 0.62±0.18 | 0.63 | 0.159 | 0.58 | luna=0.47, sol∧sonnet=0.65 |
| pplx-decider-v1.2[cond] + d1.2-ultra[full] | 0.53 | 0.59±0.16 | 0.58 | 0.060 | 0.58 | luna=0.56, sol∧sonnet=0.51 |
| pplx-decider-v1.2[cond] | 0.72 | 0.56±0.20 | 0.61 | 0.016 | 0.57 | luna=0.52, sol∧sonnet=0.50 |
| mammoth-1[full] | 0.40 | 0.51±0.15 | 0.53 | 0.100 | 0.49 | luna=0.45, sol∧sonnet=0.41 |
| jev-1.14[full] | 0.68 | 0.48±0.17 | 0.53 | 0.065 | 0.39 | luna=0.40, sol∧sonnet=0.45 |
| d1.2-ultra[full] | 0.35 | 0.47±0.20 | 0.57 | 0.044 | 0.52 | luna=0.44, sol∧sonnet=0.44 |
| pplx-decider-v1.2[link] | 0.95 | 0.44±0.15 | 0.53 | 0.009 | 0.54 | luna=0.39, sol∧sonnet=0.58 |
| d1.2-ultra[cond] | 0.40 | 0.36±0.22 | 0.47 | 0.037 | 0.53 | luna=0.37, sol∧sonnet=0.39 |

튜닝 κ 상위 8
| 설정 | 문턱(중앙) | 튜닝 κ | 보류 κ | $/천 건 | p50 s |
|---|---|---|---|---|---|
| pplx-decider-v1.2[cond] + drex-max[full] + gemini-decision-1[cond] | 0.44 | 0.65 | 0.59 | 0.191 | 0.74 |
| d1.2-ultra[full] + drex-max[full] + gemini-decision-1[cond] | 0.40 | 0.64 | 0.60 | 0.219 | 0.73 |
| pplx-decider-v1.2[cond] + gemini-decision-1[cond] | 0.53 | 0.64 | 0.64 | 0.131 | 0.60 |
| pplx-decider-v1.2[cond] + d1.2-ultra[full] + gemini-decision-1[cond] | 0.47 | 0.64 | 0.64 | 0.175 | 0.61 |
| drex-max[full] + gemini-decision-1[cond] + jev-1.14[full] | 0.47 | 0.63 | 0.50 | 0.240 | 0.72 |
| d1.2-ultra[full] + gemini-decision-1[cond] | 0.35 | 0.63 | 0.62 | 0.159 | 0.58 |
| pplx-decider-v1.2[full] + gemini-decision-1[cond] | 0.53 | 0.63 | 0.65 | 0.135 | 0.62 |
| drex-max[full] + gemini-decision-1[cond] | 0.44 | 0.63 | 0.52 | 0.175 | 0.72 |

## candidate  단위 725 · 묶음 107 · 목표=sol · 묶음 단위 반반 분할 20회
luna↔sol 보류 κ 평균 0.47 (sd 0.04)
선택 절차(분할마다 튜닝에서 고르고 보류에서 잼): 보류 κ 평균 0.42 (sd 0.09) · 튜닝 κ 평균 0.54 · 가장 자주 뽑힌 설정 d1.2-ultra[choice] (3/20)
확정 설정: d1.2-ultra[choice] + pplx-decider-v1.2[full] 문턱 0.30 · 보류 κ 0.46±0.08 (튜닝 0.50) · $0.043/천 건 · p50 0.60s · 그 외 보류 κ luna=0.41

파레토(보류 κ 평균·$/천 건·p50)
| 설정 | 문턱(중앙) | 보류 κ | 튜닝 κ | $/천 건 | p50 s | 그 외 보류 κ |
|---|---|---|---|---|---|---|
| d1.2-ultra[full] + pplx-decider-v1.2[full] + jev-1.14[choice] | 0.20 | 0.51±0.08 | 0.51 | 0.104 | 0.60 | luna=0.39 |
| d1.2-ultra[choice] + d1.2-ultra[full] | 0.40 | 0.50±0.07 | 0.49 | 0.063 | 0.54 | luna=0.41 |
| d1.2-ultra[full] + pplx-decider-v1.2[full] | 0.30 | 0.50±0.07 | 0.50 | 0.061 | 0.60 | luna=0.40 |
| d1.2-ultra[full] | 0.30 | 0.49±0.07 | 0.49 | 0.041 | 0.53 | luna=0.38 |
| d1.2-ultra[choice] | 0.40 | 0.46±0.11 | 0.49 | 0.023 | 0.51 | luna=0.36 |
| jev-1.13[choice] | 0.35 | 0.45±0.08 | 0.46 | 0.043 | 0.39 | luna=0.35 |
| jev-1.14[choice] | 0.30 | 0.44±0.08 | 0.46 | 0.043 | 0.39 | luna=0.37 |
| pplx-decider-v1.2[full] | 0.25 | 0.39±0.09 | 0.44 | 0.020 | 0.60 | luna=0.40 |
| pplx-decider-v1.2[choice] | 0.45 | 0.36±0.08 | 0.43 | 0.012 | 0.56 | luna=0.36 |
| reflex[choice] | 0.55 | 0.36±0.09 | 0.40 | 0.025 | 0.51 | luna=0.24 |

튜닝 κ 상위 8
| 설정 | 문턱(중앙) | 튜닝 κ | 보류 κ | $/천 건 | p50 s |
|---|---|---|---|---|---|
| d1.2-ultra[choice] + d1.2-ultra[full] + pplx-decider-v1.2[full] | 0.30 | 0.52 | 0.50 | 0.084 | 0.61 |
| d1.2-ultra[choice] + d1.2-ultra[full] + pplx-decider-v1.2[choice] | 0.32 | 0.52 | 0.49 | 0.075 | 0.57 |
| d1.2-ultra[full] + pplx-decider-v1.2[full] + jev-1.14[choice] | 0.20 | 0.51 | 0.51 | 0.104 | 0.60 |
| d1.2-ultra[full] + pplx-decider-v1.2[full] | 0.30 | 0.50 | 0.50 | 0.061 | 0.60 |
| d1.2-ultra[choice] + pplx-decider-v1.2[full] | 0.30 | 0.50 | 0.46 | 0.043 | 0.60 |
| d1.2-ultra[choice] + drex-max[full] | 0.30 | 0.50 | 0.44 | 0.083 | 0.71 |
| d1.2-ultra[full] + drex-max[full] | 0.30 | 0.50 | 0.45 | 0.102 | 0.72 |
| d1.2-ultra[choice] + d1.2-ultra[full] + jev-1.14[choice] | 0.40 | 0.50 | 0.49 | 0.106 | 0.54 |

## agenda  단위 423 · 묶음 14 · 목표=gold · 묶음 단위 반반 분할 20회
luna↔gold 보류 κ 평균 0.71 (sd 0.09)
선택 절차(분할마다 튜닝에서 고르고 보류에서 잼): 보류 κ 평균 0.72 (sd 0.08) · 튜닝 κ 평균 0.89 · 가장 자주 뽑힌 설정 d1.2-ultra[strict@4] + pplx-decider-v1.2[strict] (3/20)
확정 설정: pplx-decider-v1.2[strict] + d1.2-ultra[strict@8] 문턱 0.60 · 보류 κ 0.74±0.07 (튜닝 0.86) · $0.043/천 건 · p50 0.72s · 그 외 보류 κ luna=0.62, sol=0.71

파레토(보류 κ 평균·$/천 건·p50)
| 설정 | 문턱(중앙) | 보류 κ | 튜닝 κ | $/천 건 | p50 s | 그 외 보류 κ |
|---|---|---|---|---|---|---|
| mammoth-1[strict] + d1.2-ultra[strict@4] + mammoth-1[strict@4] | 0.28 | 0.82±0.06 | 0.87 | 0.163 | 0.63 | luna=0.65, sol=0.77 |
| mammoth-1[strict] + mammoth-1[strict@4] + d1.2-ultra[strict@8] | 0.30 | 0.81±0.06 | 0.85 | 0.163 | 0.72 | luna=0.61, sol=0.74 |
| d1.2-ultra[strict] + mammoth-1[strict] + mammoth-1[strict@4] | 0.26 | 0.81±0.05 | 0.86 | 0.163 | 0.56 | luna=0.67, sol=0.79 |
| d1.2-ultra[strict@4] + mammoth-1[strict@4] | 0.33 | 0.79±0.06 | 0.84 | 0.095 | 0.63 | luna=0.62, sol=0.74 |
| d1.2-ultra[strict] + mammoth-1[strict@4] | 0.30 | 0.78±0.07 | 0.82 | 0.095 | 0.56 | luna=0.66, sol=0.77 |
| d1.2-ultra[strict] + mammoth-1[strict] | 0.25 | 0.78±0.07 | 0.85 | 0.097 | 0.53 | luna=0.64, sol=0.76 |
| mammoth-1[strict] + pplx-decider-v1.2[strict] | 0.40 | 0.77±0.06 | 0.86 | 0.081 | 0.57 | luna=0.65, sol=0.77 |
| mammoth-1[strict] | 0.15 | 0.76±0.07 | 0.80 | 0.068 | 0.48 | luna=0.66, sol=0.75 |
| gpt-6-luna-decisions[chain] | 0.26 | 0.76±0.08 | 0.79 | 0.093 | 0.47 | luna=0.58, sol=0.72 |
| d1.2-ultra[strict] + pplx-decider-v1.2[strict] | 0.42 | 0.76±0.07 | 0.83 | 0.043 | 0.58 | luna=0.67, sol=0.75 |

튜닝 κ 상위 8
| 설정 | 문턱(중앙) | 튜닝 κ | 보류 κ | $/천 건 | p50 s |
|---|---|---|---|---|---|
| mammoth-1[strict] + pplx-decider-v1.2[strict] + d1.2-ultra[strict@8] | 0.42 | 0.88 | 0.78 | 0.111 | 0.72 |
| mammoth-1[strict] + d1.2-ultra[strict@4] + mammoth-1[strict@4] | 0.28 | 0.87 | 0.82 | 0.163 | 0.63 |
| mammoth-1[strict] + d1.2-ultra[strict@4] + pplx-decider-v1.2[strict] | 0.38 | 0.86 | 0.76 | 0.111 | 0.63 |
| d1.2-ultra[strict@4] + pplx-decider-v1.2[strict] | 0.50 | 0.86 | 0.75 | 0.043 | 0.63 |
| d1.2-ultra[strict@4] + pplx-decider-v1.2[strict] + d1.2-ultra[strict@8] | 0.47 | 0.86 | 0.74 | 0.073 | 0.77 |
| d1.2-ultra[strict] + mammoth-1[strict] + mammoth-1[strict@4] | 0.26 | 0.86 | 0.81 | 0.163 | 0.56 |
| pplx-decider-v1.2[strict] + d1.2-ultra[strict@8] | 0.60 | 0.86 | 0.74 | 0.043 | 0.72 |
| mammoth-1[strict] + pplx-decider-v1.2[strict] | 0.40 | 0.86 | 0.77 | 0.081 | 0.57 |

## recon  단위 360 · 묶음 13 · 목표=gold · 묶음 단위 반반 분할 20회
luna↔gold 보류 κ 평균 0.61 (sd 0.10)
선택 절차(분할마다 튜닝에서 고르고 보류에서 잼): 보류 κ 평균 0.59 (sd 0.08) · 튜닝 κ 평균 0.80 · 가장 자주 뽑힌 설정 pplx-decider-v1.2[chain] (3/20)
확정 설정: pplx-decider-v1.2[same] 문턱 0.30 · 보류 κ 0.63±0.11 (튜닝 0.75) · $0.012/천 건 · p50 0.55s · 그 외 보류 κ luna=0.59, sol=0.73

파레토(보류 κ 평균·$/천 건·p50)
| 설정 | 문턱(중앙) | 보류 κ | 튜닝 κ | $/천 건 | p50 s | 그 외 보류 κ |
|---|---|---|---|---|---|---|
| pplx-decider-v1.2[chain] | 0.62 | 0.65±0.11 | 0.73 | 0.013 | 0.56 | luna=0.56, sol=0.65 |
| gpt-6-luna-decisions[same] | 0.15 | 0.65±0.12 | 0.73 | 0.075 | 0.47 | luna=0.52, sol=0.58 |
| mammoth-1[same] | 0.40 | 0.64±0.08 | 0.75 | 0.062 | 0.48 | luna=0.58, sol=0.66 |
| reflex[same] | 0.07 | 0.64±0.11 | 0.72 | 0.026 | 0.51 | luna=0.54, sol=0.61 |
| pplx-decider-v1.2[same@8] | 0.55 | 0.63±0.10 | 0.73 | 0.011 | 0.79 | luna=0.51, sol=0.59 |
| pplx-decider-v1.2[same] | 0.30 | 0.63±0.11 | 0.75 | 0.012 | 0.55 | luna=0.59, sol=0.73 |
| jev-1.13[same] | 0.33 | 0.63±0.09 | 0.75 | 0.042 | 0.39 | luna=0.54, sol=0.68 |
| jev-1.14[same] | 0.53 | 0.62±0.11 | 0.77 | 0.042 | 0.39 | luna=0.54, sol=0.65 |
| pplx-decider-v1.2[same@4] | 0.54 | 0.61±0.09 | 0.73 | 0.011 | 0.67 | luna=0.53, sol=0.61 |
| jev-1.14[chain] | 0.91 | 0.58±0.07 | 0.69 | 0.044 | 0.39 | luna=0.52, sol=0.60 |

튜닝 κ 상위 8
| 설정 | 문턱(중앙) | 튜닝 κ | 보류 κ | $/천 건 | p50 s |
|---|---|---|---|---|---|
| mammoth-1[same] + jev-1.14[same] | 0.34 | 0.77 | 0.62 | 0.104 | 0.48 |
| mammoth-1[same] + jev-1.14[same] + drex-max[full] | 0.36 | 0.77 | 0.61 | 0.160 | 0.55 |
| mammoth-1[same] + jev-1.14[same] + d1.2-ultra[chain] | 0.30 | 0.77 | 0.61 | 0.132 | 0.52 |
| mammoth-1[same] + d1.2-ultra[chain] + jev-1.13[same] | 0.23 | 0.77 | 0.62 | 0.132 | 0.52 |
| jev-1.14[same] + jev-1.13[same] + jev-1.14[full] | 0.42 | 0.77 | 0.60 | 0.145 | 0.40 |
| jev-1.14[same] + d1.2-ultra[chain] + jev-1.14[full] | 0.32 | 0.77 | 0.61 | 0.132 | 0.52 |
| jev-1.14[same] + jev-1.14[full] + drex-max[full] | 0.41 | 0.77 | 0.61 | 0.160 | 0.55 |
| jev-1.14[same] | 0.53 | 0.77 | 0.62 | 0.042 | 0.39 |

## items  단위 227 · 묶음 59 · 목표=sol · 묶음 단위 반반 분할 20회
luna↔sol 보류 κ 평균 0.71 (sd 0.04)
선택 절차(분할마다 튜닝에서 고르고 보류에서 잼): 보류 κ 평균 0.77 (sd 0.04) · 튜닝 κ 평균 0.86 · 가장 자주 뽑힌 설정 pplx-decider-v1.2[v1] (4/20)
확정 설정: gemini-decision-1[v1] + pplx-decider-v1.2[full] 문턱 0.40 · 보류 κ 0.79±0.03 (튜닝 0.83) · $0.064/천 건 · p50 0.59s · 그 외 보류 κ luna=0.71

파레토(보류 κ 평균·$/천 건·p50)
| 설정 | 문턱(중앙) | 보류 κ | 튜닝 κ | $/천 건 | p50 s | 그 외 보류 κ |
|---|---|---|---|---|---|---|
| gemini-decision-1[v1] + d1.2-ultra[v2] + pplx-decider-v1.2[full] | 0.35 | 0.84±0.02 | 0.85 | 0.088 | 0.60 | luna=0.76 |
| d1.2-ultra[v2] | 0.45 | 0.83±0.03 | 0.81 | 0.024 | 0.53 | luna=0.73 |
| pplx-decider-v1.2[v2] | 0.35 | 0.80±0.03 | 0.81 | 0.012 | 0.57 | luna=0.71 |
| d1.2-ultra[v1] | 0.45 | 0.79±0.03 | 0.81 | 0.018 | 0.52 | luna=0.75 |
| pplx-decider-v1.2[v1] | 0.45 | 0.78±0.03 | 0.81 | 0.010 | 0.55 | luna=0.73 |
| mammoth-1[v1] | 0.48 | 0.76±0.03 | 0.81 | 0.053 | 0.48 | luna=0.71 |
| jev-1.14[full] | 0.32 | 0.70±0.04 | 0.76 | 0.044 | 0.39 | luna=0.60 |
| jev-1.14[v1] | 0.50 | 0.70±0.04 | 0.76 | 0.037 | 0.39 | luna=0.63 |
| reflex[v1] | 0.40 | 0.69±0.04 | 0.71 | 0.022 | 0.49 | luna=0.67 |

튜닝 κ 상위 8
| 설정 | 문턱(중앙) | 튜닝 κ | 보류 κ | $/천 건 | p50 s |
|---|---|---|---|---|---|
| gemini-decision-1[v1] + pplx-decider-v1.2[full] + jev-1.14[full] | 0.40 | 0.85 | 0.81 | 0.107 | 0.59 |
| gemini-decision-1[v1] + d1.2-ultra[v2] + pplx-decider-v1.2[full] | 0.35 | 0.85 | 0.84 | 0.088 | 0.60 |
| gemini-decision-1[v1] + pplx-decider-v1.2[full] + pplx-decider-v1.2[v2] | 0.35 | 0.84 | 0.82 | 0.076 | 0.62 |
| gemini-decision-1[v1] + d1.2-ultra[v2] + jev-1.14[full] | 0.35 | 0.84 | 0.80 | 0.118 | 0.57 |
| gemini-decision-1[v1] + pplx-decider-v1.2[full] + gemini-decision-1[v2] | 0.35 | 0.83 | 0.80 | 0.131 | 0.62 |
| gemini-decision-1[v1] + d1.2-ultra[v2] | 0.35 | 0.83 | 0.82 | 0.075 | 0.57 |
| gemini-decision-1[v1] + pplx-decider-v1.2[full] | 0.40 | 0.83 | 0.79 | 0.064 | 0.59 |
| pplx-decider-v1.2[full] + gemini-decision-1[v2] | 0.30 | 0.83 | 0.80 | 0.081 | 0.59 |
