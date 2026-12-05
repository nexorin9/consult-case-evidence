#!/usr/bin/env bash
# 信息科一键自检：doctor + index --rebuild + replay，输出落 logs/。
# 用法：bash scripts/selfcheck.sh [就诊号]   默认 V0006-03（合成夹具，三源齐全）
set -u
cd "$(dirname "$0")/.." || exit 1

VISIT="${1:-V0006-03}"
STAMP="$(date +%Y%m%d_%H%M%S)"
LOGDIR="logs"
mkdir -p "$LOGDIR"
LOG="$LOGDIR/selfcheck_${STAMP}.log"

run() {
  echo "===== $* =====" | tee -a "$LOG"
  PYTHONPATH=src python3 -m consult_evidence.cli "$@" 2>&1 | tee -a "$LOG"
  echo "[exit ${PIPESTATUS[0]}]" | tee -a "$LOG"
}

echo "# 会诊证据系统一键自检 $(date '+%F %T') · 就诊号 $VISIT" | tee "$LOG"
run doctor --json
run index --rebuild
run replay --visit-no "$VISIT"
echo "===== 完成，日志：$LOG =====" | tee -a "$LOG"
