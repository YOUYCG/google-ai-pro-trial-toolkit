#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""setup_env.py —— 一键准备运行环境（macOS 版）

做五件事：
  1. 检查 Python 版本（3.9+）
  2. 建本地 .venv，并把 frida 16.5.9 装进去（17.x 移除了 Java bridge，脚本跑不了）
     —— 装进 .venv 是为了绕开 Homebrew 的 externally-managed-environment，也不污染系统
  3. 找 adb：环境变量 → PATH → brew / Android SDK / MuMu Pro 自带 → 都没有就自动下载
     platform-tools-latest-darwin.zip
  4. 连接模拟器（按端口挨个试，连上一个就停，避免造出一堆重复设备）
  5. 用 .venv 里的 python 跑 pro_trials.py --env --fix 自检

用法：
    双击「一键安装环境.command」，或  python3 setup_env.py
"""

import os
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
VENV = BASE / ".venv"
VENV_PY = VENV / "bin" / "python"
REQUIRED_FRIDA = "16.5.9"
PLATFORM_TOOLS_URL = "https://dl.google.com/android/repository/platform-tools-latest-darwin.zip"

MUMU_ADB = "/Applications/MuMuPlayer.app/Contents/MacOS/MuMuEmulator.app/Contents/MacOS/tools/adb"

ADB_CANDIDATES = [
    os.environ.get("ADB_PATH", ""),
    os.environ.get("ANDROID_HOME", ""),
    os.environ.get("ANDROID_SDK_ROOT", ""),
    str(BASE / "platform-tools" / "adb"),
    str(Path.home() / "Library" / "Android" / "sdk" / "platform-tools" / "adb"),
    "/opt/homebrew/bin/adb",
    "/usr/local/bin/adb",
    "/opt/homebrew/share/android-commandlinetools/platform-tools/adb",
    MUMU_ADB,
]

ADB_SCAN_PATTERNS = ("platform-tools/adb", "*/platform-tools/adb", "*/*/platform-tools/adb")
EMU_PORTS = ("16384", "16416", "16448", "7555", "6555", "5555", "62001", "21503")


def step(msg):
    print(f"\n▶ {msg}", flush=True)


def ok(msg):
    print(f"   ✅ {msg}", flush=True)


def warn(msg):
    print(f"   ⚠️  {msg}", flush=True)


def die(msg):
    print(f"\n❌ {msg}", flush=True)
    sys.exit(1)


def run(cmd, timeout=180):
    return subprocess.run(cmd, capture_output=True, text=True, errors="ignore", timeout=timeout)


def check_python():
    step("检查 Python")
    v = sys.version_info
    print(f"   {platform.python_version()}  ({platform.machine()})  {sys.executable}")
    if v < (3, 9):
        die("Python 版本太低，请装 3.10+：xcode-select --install  或  brew install python@3.12")
    if platform.machine() and platform.machine() not in ("arm64", "x86_64"):
        warn(f"没见过的 CPU 架构：{platform.machine()}")
    ok("Python 可用")


def ensure_venv():
    step("准备隔离环境 .venv")
    if VENV_PY.exists():
        out = run([str(VENV_PY), "-V"]).stdout.strip()
        ok(f"已存在：{VENV}  ({out})")
        return str(VENV_PY)
    print(f"   创建 {VENV}")
    r = run([sys.executable, "-m", "venv", str(VENV)], timeout=300)
    if r.returncode != 0 or not VENV_PY.exists():
        tail = (r.stderr or r.stdout).strip().splitlines()[-2:]
        die("创建 .venv 失败：%s\n   先补 pip：%s -m ensurepip --upgrade"
            % (" / ".join(tail), sys.executable))
    ok(f"已创建：{VENV_PY}")
    return str(VENV_PY)


def venv_frida_version(py):
    code = "import frida;print(frida.__version__)"
    r = run([py, "-c", code], timeout=120)
    return r.stdout.strip() if r.returncode == 0 else ""


def install_frida(py):
    step(f"安装 frida {REQUIRED_FRIDA}（注入必需）")
    ver = venv_frida_version(py)
    if ver.startswith("16."):
        ok(f"已安装 frida {ver}")
        return
    if ver:
        warn(f"当前是 frida {ver}，17.x 不能用，重装 16.5.9")

    base = ["-m", "pip", "install", "--no-cache-dir", "--disable-pip-version-check",
            "--upgrade", f"frida=={REQUIRED_FRIDA}"]
    variants = [
        (base, "默认源"),
        (base + ["-i", "https://pypi.tuna.tsinghua.edu.cn/simple"], "清华镜像"),
        (base + ["-i", "https://mirrors.aliyun.com/pypi/simple/"], "阿里云镜像"),
    ]
    for extra, label in variants:
        print(f"   pip install frida=={REQUIRED_FRIDA}（{label}）")
        r = run([py] + extra, timeout=1800)
        if r.returncode == 0:
            break
        tail = (r.stderr or r.stdout).strip().splitlines()
        if tail:
            print("   " + tail[-1][:180])
    ver = venv_frida_version(py)
    if ver.startswith("16."):
        ok(f"frida {ver} 安装完成")
        return
    die("frida 安装失败：%s\n   手动执行：%s -m pip install frida==%s"
        % (ver or "未知", py, REQUIRED_FRIDA))


def scan_for_adb():
    roots = [
        Path.home() / "Library" / "Android",
        Path.home() / "Downloads",
        Path.home() / "Documents",
        Path.home() / "Android",
        Path.home() / "dev",
        Path("/opt/homebrew/share"),
        Path("/usr/local/share"),
    ]
    for root in roots:
        if not root.is_dir():
            continue
        for pattern in ADB_SCAN_PATTERNS:
            try:
                for hit in root.glob(pattern):
                    if hit.is_file() and os.access(str(hit), os.X_OK):
                        return str(hit)
            except (OSError, ValueError):
                continue
    return ""


def download_platform_tools():
    dest = BASE / "platform-tools"
    print(f"   下载 platform-tools 到 {dest}")
    tmp = Path(tempfile.gettempdir()) / "platform-tools-darwin.zip"
    try:
        with urllib.request.urlopen(PLATFORM_TOOLS_URL, timeout=300) as r, open(tmp, "wb") as f:
            f.write(r.read())
    except Exception as exc:
        die("下载失败：%s\n   mac 上有代理就别走 python urllib，直接："
            "brew install --cask android-platform-tools" % exc)
    with zipfile.ZipFile(tmp) as z:
        z.extractall(BASE)
    tmp.unlink(missing_ok=True)
    adb = dest / "adb"
    if adb.exists():
        adb.chmod(0o755)
        ok(f"platform-tools 就绪：{adb}")
        return str(adb)
    die("platform-tools 解压后没找到 adb")


def find_adb():
    step("查找 adb")
    for c in ADB_CANDIDATES:
        if not c:
            continue
        p = Path(c)
        if p.is_dir():                       # ANDROID_HOME 是目录，往下补一层
            p = p / "platform-tools" / "adb"
        if p.is_file() and os.access(str(p), os.X_OK):
            ok(f"使用 {p}")
            return str(p)
    w = shutil.which("adb")
    if w:
        ok(f"使用 PATH 里的 {w}")
        return w
    hit = scan_for_adb()
    if hit:
        ok(f"扫描到 {hit}")
        return hit
    if Path(MUMU_ADB).is_file():
        ok(f"使用 MuMu Pro 自带 {MUMU_ADB}")
        return MUMU_ADB
    warn("没找到 adb，开始自动下载 platform-tools")
    return download_platform_tools()


def connect_emulator(adb):
    step("连接模拟器")
    def devices():
        r = run([adb, "devices"], timeout=30)
        return [l.split("\t")[0].strip()
                for l in r.stdout.splitlines()[1:] if "\tdevice" in l]

    got = devices()
    if got:
        ok(f"已连接：{', '.join(got)}")
        return got[0]

    for port in EMU_PORTS:
        run([adb, "connect", f"127.0.0.1:{port}"], timeout=15)
        got = devices()
        if got:
            ok(f"已连接 127.0.0.1:{port}：{got[0]}")
            return got[0]
    warn("没有连上设备。请确认模拟器已启动，并在设置里开启 ADB 调试")
    print("   如果是 MuMu 的 adb 和 brew 的 adb 抢 5037 端口，先执行：")
    print(f"     {adb} kill-server")
    return None


def run_check(adb, py):
    step("运行环境自检（pro_trials.py --env --fix）")
    env = dict(os.environ)
    env["ADB_PATH"] = adb
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    r = subprocess.run([py, "pro_trials.py", "--env", "--fix"], cwd=str(BASE),
                       env=env, capture_output=True, text=True, errors="ignore")
    out = (r.stdout or "") + (r.stderr or "")
    print(out.strip())
    return r.returncode == 0


def fix_permissions():
    """保证 .command 双击可执行（从压缩包/网盘拿下来常丢执行位）。"""
    changed = []
    for f in BASE.glob("*.command"):
        mode = f.stat().st_mode
        if not mode & 0o100:
            f.chmod(mode | 0o755)
            changed.append(f.name)
    for f in (BASE / "_common.sh",):
        if f.exists() and not f.stat().st_mode & 0o100:
            f.chmod(0o755)
            changed.append(f.name)
    if changed:
        ok("已补可执行权限：%s" % ", ".join(changed))


def main():
    print("=" * 62)
    print("  Google AI Pro / Ultra 试用叠加 · 环境安装（macOS）")
    print("=" * 62)
    check_python()
    py = ensure_venv()
    install_frida(py)
    adb = find_adb()
    fix_permissions()
    serial = connect_emulator(adb)

    print()
    print("=" * 62)
    if not serial:
        print("  ⚠️  没连上模拟器。装好模拟器、开启 ADB 调试后重跑本文件。")
        print("=" * 62)
        return 1

    good = run_check(adb, py)
    print("=" * 62)
    if good:
        print("  ✅ 环境就绪。下一步双击「00_环境自检与修复.command」复核，")
        print("     再双击「开通Pro试用叠加.command」开始开通。")
    else:
        print("  ⚠️  自检未全绿，按上面 [X] / [!] 提示处理。")
    print("=" * 62)
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
