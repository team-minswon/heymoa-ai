#!/usr/bin/env bash
# 채팅 채점: sol(주장 판정 포함) → qwen4-max(등급만). 판정자마다 폴더 사본.
W=/home/min/Projects/HeyMoa/model-sweep
one() { local R=$1 j=$2 cap=$3; shift 3; local n=$(basename $j) L=$W/logs/grade-$(basename $R)-$(basename $j).log
  [ -d $R-$n ] || cp -rf $R $R-$n
  $W/run.sh grade $R-$n $j $cap "$@" > $L 2>&1; echo "$(basename $R) $n exit $? | $(grep -v 자리표시 $L | tail -2 | tr '\n' ' ')"; }
E10=$W/results/e010-ms-chat-qwen-fix-2026-11-18-chat; E8=$W/results/e008-ms-chat-pool-2026-11-17-chat
one $E10 openai/gpt-6-sol 12
one $E10 qwen/qwen4-max 5 --grades-only
one $E8 openai/gpt-6-sol 90
one $E8 qwen/qwen4-max 30 --grades-only
