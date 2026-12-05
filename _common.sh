#!/bin/bash
# _common.sh —— mac 版公共启动逻辑（由各个 .command 文件 source，不要单独双击）
#
# 解决 macOS 双击启动的三个老毛病：
#   1. Finder 启动的 shell 只带极简 PATH，找不到 brew 装的 python3 / adb
#   2. 中文文件名、含空格的路径，必须按脚本自身目录定位，不能靠当前目录
#   3. 窗口跑完就关，看不到报错，所以统一给一个“按任意键关闭”

set -u

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR" || exit 1

# Finder 启动时的 PATH 补全（Apple Silicon 是 /opt/homebrew，Intel 是 /usr/local）
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/local/sbin:$HOME/.local/bin:/opt/homebrew/share/android-commandlinetools/platform-tools:$PATH"

# 上一次自检写下的 adb 路径（mac 版是 .sh，不是 .bat）
if [ -f "$DIR/_env.local.sh" ]; then
  # shellcheck disable=SC1091
  . "$DIR/_env.local.sh"
fi

export PYTHONIOENCODING=utf-8
export PYTHONUTF8=1
export PYTHONDONTWRITEBYTECODE=1

BANNER_WIDTH=62

banner() {
  local title="$1"
  local line
  line="$(printf "%${BANNER_WIDTH}s" "" | tr ' ' '=')"
  echo "$line"
  echo "  $title"
  echo "$line"
}

pause_end() {
  echo
  if [ -t 0 ]; then
    read -r -n 1 -s -p "按任意键关闭窗口 ..." || true
    echo
  fi
}

# 找一个 >=3.9 的 python3；base_python 会打印到 stdout
base_python() {
  local c
  for c in /opt/homebrew/bin/python3.13 /opt/homebrew/bin/python3.12 /opt/homebrew/bin/python3.11 \
           /opt/homebrew/bin/python3.10 /opt/homebrew/bin/python3 \
           /usr/local/bin/python3.13 /usr/local/bin/python3.12 /usr/local/bin/python3.11 \
           /usr/local/bin/python3.10 /usr/local/bin/python3 \
           python3.13 python3.12 python3.11 python3.10 python3; do
    if command -v "$c" >/dev/null 2>&1; then
      if "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; then
        command -v "$c"
        return 0
      fi
    fi
  done
  return 1
}

# 优先用项目自带的 .venv（frida 16.x 装在隔离环境里，不污染系统 python）
find_python() {
  if [ -x "$DIR/.venv/bin/python" ]; then
    echo "$DIR/.venv/bin/python"
    return 0
  fi
  base_python
}

# 没有 .venv 就建一个（frida 由 pro_trials.py --fix / setup_env.py 装进去）
ensure_venv() {
  if [ -x "$DIR/.venv/bin/python" ]; then
    return 0
  fi
  local base
  if ! base="$(base_python)"; then
    echo "[X] 找不到 python3（需要 3.9 或更高）"
    echo "    先装一个：xcode-select --install   或   brew install python@3.12"
    return 1
  fi
  echo "[..] 正在创建隔离环境 .venv（首次约 10 秒，只做一次）"
  if ! "$base" -m venv "$DIR/.venv" >/dev/null 2>&1; then
    echo "[X] 创建 .venv 失败：$base -m venv .venv"
    echo "    可先补一次 pip：$base -m ensurepip --upgrade"
    return 1
  fi
  echo "[OK] 隔离环境就绪：$DIR/.venv"
  return 0
}

# 统一的“找不到依赖就退出”出口
die() {
  echo
  echo "[X] $*"
  pause_end
  exit 1
}
