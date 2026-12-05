#!/bin/bash
# 只扫描_不开单.command —— macOS 双击运行
# 对应 Windows 版的 只扫描_不开单.bat
# 只查账号上有哪些免费试用，绝不拉起收银台
set -u
cd "$(dirname "$0")" || exit 1
# shellcheck disable=SC1091
. ./_common.sh

banner "只扫描 · 不开单 (macOS)"
echo "只读查询：不会打开收银台，不会产生任何订单。"
echo

ensure_venv || die "隔离环境创建失败"
PY="$(find_python)" || die "找不到 python3，先双击「一键安装环境.command」"
"$PY" pro_trials.py --scan
code=$?
echo
pause_end
exit "$code"
