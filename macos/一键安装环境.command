#!/bin/bash
# 一键安装环境.command —— macOS 双击运行
# 对应 Windows 版的 一键安装环境.bat
# 用法：双击 = 完整安装；命令行加参数 check = 只做检查
set -u
cd "$(dirname "$0")" || exit 1
# shellcheck disable=SC1091
. ./_common.sh

banner "Google AI Pro · 一键环境安装 (macOS)"
cat <<'TEXT'
  [1] 检查 Python（3.9+）
  [2] 建本地 .venv 并安装 frida 16.5.9
  [3] 查找 adb（brew / Android SDK / MuMu 自带 / 自动下载）
  [4] 连接模拟器
  [5] 环境自检
TEXT
echo

PY="$(base_python)" || die "找不到 python3，先执行：xcode-select --install"
echo "[1/5] Python：$PY"
"$PY" -V 2>&1 | sed 's/^/      /'
echo

if [ "${1:-}" = "check" ]; then
  echo "[check 模式] 只检查，不安装"
  echo
  if ! PY2="$(find_python)"; then die "没有可用解释器"; fi
  "$PY2" pro_trials.py --env
  pause_end
  exit $?
fi

# 后续步骤都在 .venv 里做（避免覆盖系统 python 里已有的 frida 17.x）
export PLAN_A_PY_BASE="$PY"
"$PY" setup_env.py
code=$?

echo
echo "------------------------------------------------------------"
if [ "$code" -eq 0 ]; then
  echo "  环境就绪。下一步双击「00_环境自检与修复.command」复核一遍，"
  echo "  然后双击「开通Pro试用叠加.command」开始。"
else
  echo "  安装没走完，看上面提示。常见原因："
  echo "    1. 模拟器没启动 / 没开 ADB 调试（MuMu：设置 → 其他 → 开启 ADB）"
  echo "    2. 模拟器没开 root（MuMu：设置 → 其他 → ROOT 权限，开完要重启模拟器）"
  echo "    3. frida 下载被网络挡住：换个网络重跑，或 brew install frida"
  echo "    4. 模拟器里没装 Play 商店 / Google One"
fi
echo "------------------------------------------------------------"
pause_end
exit "$code"
