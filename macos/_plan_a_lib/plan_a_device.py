"""Plan A 所需的 adb、root、Frida 和 Google One 环境函数（macOS 版）。

mac 差异：adb 无 .exe，默认从 brew / Android SDK / MuMu Pro 自带目录里找；
连模拟器端口时按 16384(MuMu Pro) → 5555(AVD) 顺序试。
"""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PKG = "com.google.android.apps.subscriptions.red"
VENDING = "com.android.vending"
ADB = None
SERIAL = None
FRIDA_PROCESS = None

ADB_CANDIDATES = [
    os.environ.get("ADB_PATH", "").strip(),
    os.environ.get("ANDROID_HOME", "").strip() and os.path.join(
        os.environ["ANDROID_HOME"], "platform-tools", "adb"),
    os.environ.get("ANDROID_SDK_ROOT", "").strip() and os.path.join(
        os.environ["ANDROID_SDK_ROOT"], "platform-tools", "adb"),
    os.path.expanduser("~/Library/Android/sdk/platform-tools/adb"),
    "/opt/homebrew/bin/adb",
    "/usr/local/bin/adb",
    "/opt/homebrew/share/android-commandlinetools/platform-tools/adb",
    "/Applications/MuMuPlayer.app/Contents/MacOS/MuMuEmulator.app/Contents/MacOS/tools/adb",
    os.path.expanduser("~/Applications/MuMuPlayer.app/Contents/MacOS/"
                       "MuMuEmulator.app/Contents/MacOS/tools/adb"),
    str(Path(__file__).resolve().parent.parent / "platform-tools" / "adb"),
    "adb",
]


def find_adb():
    for candidate in ADB_CANDIDATES:
        if not candidate:
            continue
        if candidate in ("adb", "adb.exe") or Path(candidate).exists():
            try:
                subprocess.run([candidate, "version"], capture_output=True, timeout=5)
                return candidate
            except Exception:
                continue
    sys.exit("找不到 adb。mac 上装一个：brew install --cask android-platform-tools\n"
             "或用 MuMu Pro 自带的：/Applications/MuMuPlayer.app/Contents/MacOS/"
             "MuMuEmulator.app/Contents/MacOS/tools/adb")


def sh(*args, timeout=60, check=False):
    command = [ADB] + (["-s", SERIAL] if SERIAL else []) + list(args)
    result = subprocess.run(command, capture_output=True, timeout=timeout)
    if check and result.returncode != 0:
        raise RuntimeError(result.stderr.decode("utf-8", "ignore")[:300])
    return result.stdout.decode("utf-8", "ignore").strip()


def note(message):
    print("   %s" % message, flush=True)


def ok(message):
    print("   [OK] %s" % message, flush=True)


def warn(message):
    print("   [!] %s" % message, flush=True)


def pick_device():
    global SERIAL
    output = sh("devices")
    lines = [line for line in output.splitlines()[1:] if "\tdevice" in line]
    if not lines:
        # MuMu Pro 是 16384，Android Studio AVD 走 emulator-5554 不需要 connect
        for port in ("16384", "16416", "7555", "6555", "5555", "62001", "21503"):
            try:
                sh("connect", "127.0.0.1:%s" % port, timeout=10)
            except Exception:
                pass
            output = sh("devices")
            lines = [line for line in output.splitlines()[1:] if "\tdevice" in line]
            if lines:
                note("已连接模拟器 127.0.0.1:%s" % port)
                break
    if not lines:
        sys.exit("没有检测到设备；请启动模拟器（MuMu Pro / AVD）并开启 ADB 调试")
    SERIAL = lines[0].split("\t")[0]
    ok("设备已连接：%s" % SERIAL)


def ensure_root():
    def current_id():
        try:
            return sh("shell", "id", timeout=15)
        except Exception:
            return ""

    uid = current_id()
    if "uid=0" not in uid:
        try:
            sh("root", timeout=20)
            time.sleep(2)
            uid = current_id()
        except Exception:
            pass
    if "uid=0" not in uid:
        try:
            uid = sh("shell", "su -c id", timeout=15)
        except Exception:
            uid = ""
    if "uid=0" not in uid:
        sys.exit("设备没有 root 权限；请在模拟器设置里开启 ROOT（MuMu Pro：设置 → 其他 → "
                 "ROOT 权限），开完要重启模拟器")


def kill_frida_processes():
    # toybox 的 xargs 不一定带 -r，先 pkill 再兜底 ps|awk|xargs
    sh("shell", "pkill -9 -f frida-server 2>/dev/null; "
                "ps -A | grep frida | awk '{print $2}' | xargs kill -9 2>/dev/null")


def stop_frida_server():
    global FRIDA_PROCESS
    if FRIDA_PROCESS and FRIDA_PROCESS.poll() is None:
        try:
            FRIDA_PROCESS.terminate()
            FRIDA_PROCESS.wait(timeout=3)
        except Exception:
            try:
                FRIDA_PROCESS.kill()
            except Exception:
                pass
    FRIDA_PROCESS = None
    kill_frida_processes()


def ensure_frida_server(port=27042):
    """用与主机完全一致的版本，并以常驻 ADB 会话保持服务存活。"""
    global FRIDA_PROCESS
    stop_frida_server()
    try:
        import frida
        version = frida.__version__
    except Exception:
        sys.exit("电脑没装 frida；先双击「一键安装环境.command」，或 "
                 "pip install --user frida==16.5.9")
    remote = "/data/local/tmp/frida-server-%s" % version
    if not sh("shell", "ls %s 2>/dev/null" % remote):
        abi = sh("shell", "getprop ro.product.cpu.abi") or "arm64-v8a"
        arch = {
            "arm64-v8a": "arm64", "armeabi-v7a": "arm", "armeabi": "arm",
            "x86_64": "x86_64", "x86": "x86",
        }.get(abi, "arm64")
        import lzma
        import urllib.request
        url = (
            "https://github.com/frida/frida/releases/download/%s/"
            "frida-server-%s-android-%s.xz" % (version, version, arch)
        )
        note("下载 %s" % url)
        packed = Path(tempfile.gettempdir()) / "plan-a-frida-server.xz"
        raw = Path(tempfile.gettempdir()) / "plan-a-frida-server"
        with urllib.request.urlopen(url, timeout=120) as response, open(packed, "wb") as target:
            target.write(response.read())
        with lzma.open(packed, "rb") as source, open(raw, "wb") as target:
            target.write(source.read())
        sh("push", str(raw), remote, timeout=180, check=True)
        sh("shell", "chmod 755 %s" % remote, check=True)
    command = [ADB] + (["-s", SERIAL] if SERIAL else []) + [
        "shell", "%s -l 0.0.0.0:%d" % (remote, port),
    ]
    FRIDA_PROCESS = subprocess.Popen(
        command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    for _ in range(30):
        listening = sh("shell", "ss -ltn 2>/dev/null | grep :%d || "
                               "netstat -ltn 2>/dev/null | grep :%d" % (port, port))
        if ":%d" % port in listening:
            ok("frida-server %s 已监听 %d" % (version, port))
            return
        if FRIDA_PROCESS.poll() is not None:
            break
        time.sleep(0.5)
    stop_frida_server()
    sys.exit("frida-server 启动失败；请查看设备 root 和端口状态")


def ensure_vending():
    if sh("shell", "pidof %s" % VENDING):
        return
    sh("shell", "monkey -p %s -c android.intent.category.LAUNCHER 1" % VENDING, timeout=30)
    for _ in range(20):
        time.sleep(1)
        if sh("shell", "pidof %s" % VENDING):
            time.sleep(2)
            return
    warn("Play 商店未启动；请手动打开 Play 商店后重试")


def ensure_network():
    """只清 HTTP 代理，绝不碰 VPN / 代理类 App。

    踩过的坑：模拟器用 Clash 的 tun 模式出网时，`am force-stop` 一下就等于拔网线，
    Play 立刻 QUERY_ERROR（An internal error occurred）。
    所以这里只做一件事——如果设备设了 http_proxy 就取消掉，其余一概不动。
    """
    proxy = sh("shell", "settings get global http_proxy")
    if proxy and proxy not in ("null", ":0"):
        sh("shell", "settings put global http_proxy :0")
        warn("已清除设备 HTTP 代理（原为 %s）" % proxy)

    tun = sh("shell", "ip -o link show 2>/dev/null | grep tun")
    if tun:
        note("检测到 tun 通道，网络走 VPN，保持不动")
    else:
        note("没有 tun 通道，网络走直连")


def launch_app():
    sh("shell", "am force-stop %s" % PKG)
    time.sleep(1)
    sh("shell", "monkey -p %s -c android.intent.category.LAUNCHER 1" % PKG)
    for attempt in range(25):
        time.sleep(1)
        pid = sh("shell", "pidof %s" % PKG)
        if pid.strip().isdigit():
            if attempt >= 3:
                time.sleep(2)
            return int(pid)
    sh("shell", "am start -n %s/%s.LauncherActivity" % (PKG, PKG))
    for _ in range(10):
        time.sleep(1)
        pid = sh("shell", "pidof %s" % PKG)
        if pid.strip().isdigit():
            time.sleep(2)
            return int(pid)
    return 0
