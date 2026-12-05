#!/bin/bash
# 00_环境自检与修复.command —— macOS 双击运行
# 对应 Windows 版的 00_环境自检与修复.bat
set -u
cd "$(dirname "$0")" || exit 1
# shellcheck disable=SC1091
. ./_common.sh

banner "环境自检与修复 (macOS)"
cat <<'TEXT'

  本脚本会：
    1. 检查 Python（3.9+）
    2. 检查 / 安装 frida 16.5.9（装进本地 .venv，不动系统 python）
    3. 查找 adb（brew / Android SDK / MuMu 自带 / 自动下载 platform-tools）
    4. 找到模拟器与上面的 Google 账号
    5. 检查 root / Play 商店 / Google One / 计费模块

  修复模式已开启（--fix）。
TEXT
echo

ensure_venv || die "隔离环境创建失败"
PY="$(find_python)" || die "找不到 python3"
echo "[..] 使用解释器：$PY"
"$PY" -V 2>&1 | sed 's/^/     /'
echo

"$PY" pro_trials.py --env --fix
code=$?

echo
echo "------------------------------------------------------------"
if [ "$code" -eq 0 ]; then
  echo "  环境就绪。下一步：双击「开通Pro试用叠加.command」"
  echo "  只想看有哪些试用：双击「只扫描_不开单.command」"
else
  echo "  自检没全绿，按上面的提示处理后重跑本文件。"
  echo "  常见原因：模拟器没开 / 没开 ADB 调试 / 没登录 Google 账号 / 没 root"
fi
echo "------------------------------------------------------------"
pause_end
exit "$code"
