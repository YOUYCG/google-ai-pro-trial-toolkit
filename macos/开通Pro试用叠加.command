#!/bin/bash
# 开通Pro试用叠加.command —— macOS 双击运行
# 对应 Windows 版的 开通Pro试用叠加.bat
set -u
cd "$(dirname "$0")" || exit 1
# shellcheck disable=SC1091
. ./_common.sh

banner "Google AI Pro · 免费试用叠加 (macOS)"
cat <<'TEXT'
  今日应付：US$0.00
  收银台里的【订阅】需要你亲手点两次
  「正在处理」那 15 秒不要断网、不要锁屏、不要让 Mac 睡眠
TEXT
echo

# 防止处理那 15 秒里 Mac 睡过去导致订单作废
if command -v caffeinate >/dev/null 2>&1; then
  caffeinate -dimsu -w $$ &
  CAFFEINATE_PID=$!
  trap 'kill "$CAFFEINATE_PID" 2>/dev/null' EXIT
  echo "[OK] 已临时阻止休眠（caffeinate，进程 $CAFFEINATE_PID）"
else
  echo "[!]  没找到 caffeinate，建议手动把「系统设置 → 锁定屏幕」的休眠调长"
fi
echo

ensure_venv || die "隔离环境创建失败"
PY="$(find_python)" || die "没有可用 python3；先双击「一键安装环境.command」"
"$PY" pro_trials.py "$@"
code=$?

echo
echo "------------------------------------------------------------"
case "$code" in
  0) echo "  收银台已拉起。请在模拟器里核对金额后手动点两次【订阅】。" ;;
  1) echo "  执行中断：看上面的 [X] / [!] 提示。" ;;
  *) echo "  退出码 $code。" ;;
esac
echo "------------------------------------------------------------"
pause_end
exit "$code"
