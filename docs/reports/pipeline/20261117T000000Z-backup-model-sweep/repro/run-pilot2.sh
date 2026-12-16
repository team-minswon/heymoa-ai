#!/usr/bin/env bash
# 새 오픈 모델 7개 파일럿 + 채팅 범위 셋. 한 번에 하나씩.
cd /home/min/Projects/HeyMoa/model-sweep
for d in ${DEFS:-pilot2-sum pilot2-live chat-scope pilot2-chat}; do
  free -g | sed -n 2p
  ./run-1690.sh run $PWD/defs/$d.yaml > logs/$d.log 2>&1
  echo "$d exit $? | $(grep -v 자리표시 logs/$d.log | grep -E '기대|멈춤|오류' | tail -2 | tr '\n' ' ')"
done
