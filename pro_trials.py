# -*- coding: utf-8 -*-
"""Pro 试用叠加开通工具（macOS 版）
--------------------------------------------------------------
1. 环境自检（Python / adb / frida / 设备 / root / Google One / Play 商店 / 计费模块）
2. 环境不全时自动修复（装 frida、下发 frida-server、写 _env.local.sh）
3. 扫描所有已知的 Google AI Pro 免费试用 SKU（自动剔除 15 个月档）
4. 按试用时长排序（短的在前，长的在后）
5. 一次性塞进同一个 Play 收银台，点订阅即可全部叠加

mac 版相对 Windows 版改了这些：
  · adb 可执行文件叫 adb（没有 .exe），默认从 brew / Android SDK / MuMu Pro / 本地下载里找
  · 环境记录写 _env.local.sh（原来是 _env.local.bat），由 _common.sh 自动 source
  · pip 装 frida 时兼容 Homebrew 的 externally-managed-environment（--user / --break-system-packages）
  · 自动连模拟器端口改成「连上一个就停」，不再把 6 个端口全连一遍造出一堆重复设备
  · 同一台设备的多个别名（emulator-5554 / 127.0.0.1:5555 / 127.0.0.1:16384）自动去重
  · 输出全部走 UTF-8，macOS Terminal 直接可读

用法：
    python3 pro_trials.py                   # 环境自检 + 扫描 + 拉起收银台
    python3 pro_trials.py --scan            # 只扫描，不拉起
    python3 pro_trials.py --env             # 只做环境自检与修复
    python3 pro_trials.py --serial 127.0.0.1:16384
    python3 pro_trials.py --list-devices
"""

import argparse
import calendar
import datetime
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path


# ---------------------------------------------------------------------------
# 候选 SKU 清单
# ---------------------------------------------------------------------------
# 「15 个月」的 Pro 试用已知会失败（拉起时被 Play 拒绝），直接不进候选。
# 如果某个 SKU 查出来的时长正好是 15 个月，scan 阶段还会再剔一次。
EXCLUDED_MONTHS = 15.0

CANDIDATE_SKUS = [
    "g1.2tb.ai.18months_eft",
    "g1.2tb.ai.12months_eft",
    "g1.2tb.ai.9months_eft",
    "g1.2tb.ai.6months_eft",
    "g1.2tb.ai.4months_eft",
    "g1.2tb.ai.3months_eft",
    "g1.2tb.ai.2months_eft",
    "g1.2tb.ai.1month_eft",
    "g1.2tb.ai.subs_variant",
    "g1.5tb.ai.12months_eft",
    "g1.5tb.ai.6months_eft",
    "g1.30tb.ai.12months_eft",
    "g1.play.2tb.ai",
    "g1.play.2tb.ai.student",
    "g1.play.ai",
    "g1.ai.2tb.12months_eft",
    "g1.ai.5tb.12months_eft",
    "g1.gemini.2tb.12months_eft",
]

HERE = Path(__file__).resolve().parent
LIB_DIR = HERE / "_plan_a_lib"
MODULE_APK = LIB_DIR / "modules" / "module_910.apk"
REQUIRED_FRIDA = "16.5.9"

PLATFORM_TOOLS_URL = "https://dl.google.com/android/repository/platform-tools-latest-darwin.zip"

# MuMu Pro 的 adb 藏在 MuMuEmulator.app 里面，不在 PATH 上
MUMU_ADB_PATHS = [
    "/Applications/MuMuPlayer.app/Contents/MacOS/MuMuEmulator.app/Contents/MacOS/tools/adb",
    str(Path.home() / "Applications" / "MuMuPlayer.app" / "Contents" / "MacOS"
        / "MuMuEmulator.app" / "Contents" / "MacOS" / "tools" / "adb"),
]


def _env_path(name):
    value = os.environ.get(name, "").strip()
    return value


def adb_candidates():
    home = Path.home()
    env = [os.environ.get("ADB_PATH", "").strip()]
    for key in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        root = _env_path(key)
        if root:
            env.append(str(Path(root) / "platform-tools" / "adb"))
    fixed = [
        str(HERE / "platform-tools" / "adb"),
        str(home / "Library" / "Android" / "sdk" / "platform-tools" / "adb"),
        "/opt/homebrew/bin/adb",
        "/usr/local/bin/adb",
        "/opt/homebrew/share/android-commandlinetools/platform-tools/adb",
        "/usr/local/share/android-commandlinetools/platform-tools/adb",
    ] + MUMU_ADB_PATHS
    seen, out = set(), []
    for c in env + fixed:
        if c and c not in seen:
            seen.add(c)
            out.append(c)
    return out


# 把常见存放位置扫一遍（有界、浅层），mac 上 SDK 常被随手解压到奇怪的地方
ADB_SCAN_PATTERNS = (
    "platform-tools/adb",
    "*/platform-tools/adb",
    "*/*/platform-tools/adb",
)


def scan_for_adb():
    roots = [
        Path.home() / "Library" / "Android",
        Path.home() / "Downloads",
        Path.home() / "Documents",
        Path.home() / "Android",
        Path.home() / "dev",
        Path("/opt/homebrew/share"),
        Path("/usr/local/share"),
        Path("/Applications"),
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


# MuMu Pro（16384）在前，Android Studio AVD 走 emulator-5554 不需要 connect
EMU_PORTS = ("16384", "16416", "16448", "7555", "6555", "5555", "62001", "21503")

ADB = ""
SERIAL = ""


# ---------------------------------------------------------------------------
# 输出
# ---------------------------------------------------------------------------
def ok(msg):
    print("   [OK] %s" % msg, flush=True)


def warn(msg):
    print("   [!]  %s" % msg, flush=True)


def bad(msg):
    print("   [X]  %s" % msg, flush=True)


def note(msg):
    print("   ... %s" % msg, flush=True)


def head(msg):
    print("\n== %s ==" % msg, flush=True)


# ---------------------------------------------------------------------------
# 子进程
# ---------------------------------------------------------------------------
def run(cmd, timeout=120):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           encoding="utf-8", errors="replace")
        return p.returncode, p.stdout or "", p.stderr or ""
    except FileNotFoundError:
        return 127, "", "not found"
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    except Exception as exc:
        return 1, "", str(exc)


def sh(*args, timeout=60):
    return run([ADB] + list(args), timeout=timeout)


# ---------------------------------------------------------------------------
# 环境自检
# ---------------------------------------------------------------------------
def in_venv():
    """sys.prefix != base_prefix 是最可靠的判定（sys.executable.resolve() 会跟穿符号链接）。"""
    if sys.prefix != getattr(sys, "base_prefix", sys.prefix):
        return True
    return (HERE / ".venv").as_posix() in Path(sys.executable).as_posix()


def check_python():
    head("Python")
    ver = "%d.%d.%d" % sys.version_info[:3]
    if sys.version_info < (3, 9):
        bad("Python %s 过低（需要 3.9+）：%s" % (ver, sys.executable))
        note("mac 上最快的办法：xcode-select --install，或 brew install python@3.12")
        return False
    ok("Python %s" % ver)
    note("解释器：%s" % sys.executable)
    if in_venv():
        ok("运行在项目自带的 .venv 里（frida 不会污染系统 python）")
    else:
        warn("没用 .venv。Homebrew 的 python 会拒绝直接 pip install（externally-managed），"
             "建议先双击「一键安装环境.command」，它会建 .venv")
    return True


def frida_version():
    code, out, _ = run([sys.executable, "-c", "import frida;print(frida.__version__)"], timeout=120)
    if code == 0:
        return out.strip()
    return ""


def install_frida():
    base = ["-m", "pip", "install", "--no-cache-dir", "--disable-pip-version-check",
            "frida==%s" % REQUIRED_FRIDA]
    attempts = [
        (base, "默认"),
        (base + ["--user"], "--user"),
        (base + ["--break-system-packages"], "--break-system-packages"),
        (base + ["-i", "https://pypi.tuna.tsinghua.edu.cn/simple"], "清华镜像"),
        (base + ["-i", "https://pypi.tuna.tsinghua.edu.cn/simple", "--break-system-packages"],
         "清华镜像 + --break-system-packages"),
    ]
    for extra, label in attempts:
        note("pip install frida==%s（%s）" % (REQUIRED_FRIDA, label))
        code, out, err = run([sys.executable] + extra, timeout=900)
        if code == 0:
            ok("frida 安装完成（%s）" % label)
            return True
        tail = (err or out).strip().splitlines()
        if tail:
            note(tail[-1][:160])
    return False


def check_frida(fix):
    head("frida（电脑端）")
    ver = frida_version()
    if ver:
        ok("frida %s" % ver)
        if not ver.startswith(REQUIRED_FRIDA):
            warn("建议用 %s，当前 %s；电脑端和模拟器端 frida-server 版本必须完全一致"
                 % (REQUIRED_FRIDA, ver))
        return True
    bad("没装 frida")
    if not fix:
        note("双击「00_环境自检与修复.command」会自动安装")
        return False
    note("正在安装 frida==%s ..." % REQUIRED_FRIDA)
    if install_frida() and frida_version():
        ok("frida 安装完成：%s" % frida_version())
        return True
    bad("frida 安装失败")
    note("手动执行：%s -m pip install --user frida==%s" % (sys.executable, REQUIRED_FRIDA))
    note("mac + Homebrew python 报 externally-managed 时，先跑「一键安装环境.command」建 .venv 最稳")
    return False


def find_adb():
    global ADB
    head("adb")
    found = ""
    which = shutil.which("adb")
    if which and Path(which).is_file():
        code, _, _ = run([which, "version"], timeout=20)
        if code == 0:
            found = which
    if not found:
        for cand in adb_candidates():
            p = Path(cand)
            if not p.is_file():
                continue
            code, _, _ = run([str(p), "version"], timeout=20)
            if code == 0:
                found = str(p)
                break
    if not found:
        found = scan_for_adb()
        if found:
            ok("扫到 adb：%s" % found)
    if not found:
        bad("找不到 adb")
        note("任选一种装法：")
        note("  1) brew install --cask android-platform-tools")
        note("  2) 把 platform-tools 解压到本目录：%s" % (HERE / "platform-tools" / "adb"))
        note("  3) 用 MuMu Pro 自带的：%s" % MUMU_ADB_PATHS[0])
        note("  4) 直接双击「一键安装环境.command」，它会自动下载 platform-tools")
        return ""
    ADB = found
    ok("adb：%s" % found)
    if "MuMu" in found:
        warn("用的是 MuMu 自带的 adb，它和 brew / SDK 的 adb server 抢 5037 端口时"
             "会出现「设备列表是空的」；先执行 adb kill-server 再重跑")
    run([ADB, "start-server"], timeout=60)
    return found


def _raw_devices():
    code, out, _ = run([ADB, "devices"], timeout=20)
    if code != 0:
        return []
    devs = []
    for line in out.splitlines()[1:]:
        line = line.strip()
        if not line or "\t" not in line:
            continue
        serial, state = line.split("\t", 1)
        if state.strip() == "device":
            devs.append(serial.strip())
    return devs


def list_devices(connect_auto=True):
    """先看已经连上的；一台都没有时才按端口挨个连，连上一个就停。"""
    if not ADB:
        return []
    devs = _raw_devices()
    if devs or not connect_auto:
        return devs
    for port in EMU_PORTS:
        run([ADB, "connect", "127.0.0.1:%s" % port], timeout=8)
        devs = _raw_devices()
        if devs:
            note("已连接模拟器 127.0.0.1:%s" % port)
            break
    return devs


def device_account(serial):
    """读设备上已登录的 Google 账号，拿不到就返回空。"""
    code, out, _ = run([ADB, "-s", serial, "shell",
                        "dumpsys account 2>/dev/null | grep -o 'Account {[^}]*}'"], timeout=25)
    if code == 0 and out.strip():
        m = re.search(r"Account \{name=([^,]+), type=com\.google\}", out)
        if m:
            return m.group(1).strip()
    # 退一步：读 GMS 数据库
    code, out, _ = run([ADB, "-s", serial, "shell",
                        "content query --uri content://com.google.android.gms.accounts/accounts "
                        "2>/dev/null"], timeout=25)
    if code == 0 and out.strip():
        m = re.search(r"name=([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+)", out)
        if m:
            return m.group(1).strip()
    return ""


def device_ident(serial):
    """同一台设备的多个别名（emulator-5554 / 127.0.0.1:5555）靠 ro.serialno 认亲。"""
    code, out, _ = run([ADB, "-s", serial, "shell", "getprop ro.serialno"], timeout=12)
    ident = (out or "").strip()
    return ident or serial


def check_device():
    head("模拟器设备")
    devs = list_devices()
    if not devs:
        bad("没有检测到任何在线设备")
        note("请先启动模拟器（MuMu Pro / Android Studio AVD），"
             "并在设置里打开「ADB 调试 / 本地连接」")
        note("已尝试自动连接端口：%s" % ", ".join(EMU_PORTS))
        if shutil.which("adb") and ADB and "MuMu" in ADB:
            note("如果模拟器明明开着却看不到设备，执行一次：%s kill-server" % ADB)
        return None

    ok("在线设备 %d 台" % len(devs))
    rows, seen_ident = [], {}
    for d in devs:
        ident = device_ident(d)
        if ident in seen_ident:
            note("%s 和 %s 是同一台设备（serialno=%s），跳过重复项"
                 % (d, seen_ident[ident], ident))
            continue
        seen_ident[ident] = d
        acct = device_account(d)
        code, boot, _ = run([ADB, "-s", d, "shell", "getprop sys.boot_completed"], timeout=15)
        booted = boot.strip() == "1"
        rows.append({"serial": d, "account": acct, "booted": booted})
        print("     %-22s %s  %s" % (d, "启动完成" if booted else "未启动完成",
                                     acct or "未登录 Google 账号"))

    good = [r for r in rows if r["booted"] and r["account"]]
    if not good:
        bad("检测不到 Google 账号 —— 环境有问题")
        note("请按顺序排查：")
        note("  1) 模拟器里是否已经登录 Google 账号（设置 → 账号）")
        note("  2) Google Play 服务 / Play 商店 是否装好并能正常打开")
        note("  3) 模拟器是否能联网（浏览器打开 www.google.com）")
        note("  4) 刚开机的话账号列表可能还没加载完，等 30 秒重跑")
        return None

    pick = good[0]
    ok("选中设备：%s" % pick["serial"])
    ok("账号：%s" % pick["account"])
    return pick["serial"]


def check_root(serial):
    head("root 权限")
    code, out, _ = sh("-s", serial, "shell", "id", timeout=20)
    out = (out or "").strip()
    if "uid=0" in out:
        ok("已 root")
        return True
    note("尝试提权 ...")
    sh("-s", serial, "root", timeout=20)
    code, out, _ = sh("-s", serial, "shell", "id", timeout=20)
    if "uid=0" in (out or ""):
        ok("已 root")
        return True
    bad("没有 root 权限")
    note("在模拟器设置里打开 root（MuMu Pro：设置 → 其他 → ROOT 权限，开完要重启模拟器）")
    return False


def check_packages(serial):
    head("必要应用")
    ok_all = True
    code, out, _ = sh("-s", serial, "shell", "pm list packages", timeout=40)
    pkgs = out or ""
    for label, pkg in (("Play 商店", "com.android.vending"),
                       ("Google One", "com.google.android.apps.subscriptions.red"),
                       ("Google Play 服务", "com.google.android.gms")):
        if pkg in pkgs:
            ok("%s 已安装" % label)
        else:
            bad("%s 未安装（%s）" % (label, pkg))
            ok_all = False
    if not ok_all:
        note("在模拟器里装好 Play 商店 + Google One，并登录账号后再跑")
    return ok_all


def check_module():
    head("计费模块")
    if MODULE_APK.is_file():
        ok("module_910.apk 存在（%.0f KB）" % (MODULE_APK.stat().st_size / 1024))
        return True
    bad("缺少 _plan_a_lib/modules/module_910.apk")
    note("这个文件是必须的（Billing 9.1.0），整个文件夹要完整拷贝")
    return False


def write_env_local():
    head("环境记录")
    p = HERE / "_env.local.sh"
    try:
        p.write_text(
            "# generated by pro_trials.py - do not edit\n"
            "export ADB_PATH=%s\n" % shlex.quote(ADB),
            encoding="utf-8",
        )
        ok("已写入 %s（下次启动自动复用这个 adb）" % p.name)
    except Exception as exc:
        warn("写 _env.local.sh 失败：%s" % exc)


def env_check(fix):
    print("=" * 64)
    print("  Pro 试用叠加 · 环境自检%s" % ("（自动修复）" if fix else ""))
    print("=" * 64)
    py_ok = check_python()
    fr_ok = check_frida(fix)
    adb_ok = find_adb()
    if not adb_ok:
        print("\n[X] 环境不完整，请先解决 adb 问题\n")
        return None
    serial = check_device()
    if not serial:
        print("\n[X] 环境不完整，请在模拟器里登录 Google 账号\n")
        return None
    root_ok = check_root(serial)
    pkg_ok = check_packages(serial)
    mod_ok = check_module()
    write_env_local()
    if not (py_ok and fr_ok and root_ok and pkg_ok and mod_ok):
        print("\n[X] 环境自检未通过，按上面提示处理后再跑\n")
        return None
    print("\n[OK] 环境自检通过\n")
    return serial


# ---------------------------------------------------------------------------
# 周期 → 月数
# ---------------------------------------------------------------------------
_PERIOD_RE = re.compile(r"P(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)W)?(?:(\d+)D)?")


def period_to_months(period):
    if not period:
        return 0.0
    m = _PERIOD_RE.fullmatch(str(period).strip())
    if not m:
        return 0.0
    years = int(m.group(1) or 0)
    months = int(m.group(2) or 0)
    weeks = int(m.group(3) or 0)
    days = int(m.group(4) or 0)
    return years * 12 + months + weeks * 7 / 30.0 + days / 30.0


def months_label(m):
    if m <= 0:
        return "?"
    if abs(m - round(m)) < 0.01:
        n = int(round(m))
        if n % 12 == 0 and n >= 12:
            return "%d 个月(%d 年)" % (n, n // 12)
        return "%d 个月" % n
    return "%.1f 个月" % m


# ---------------------------------------------------------------------------
# 加载桥接库
# ---------------------------------------------------------------------------
def load_bridge(serial):
    for p in (str(LIB_DIR), str(HERE)):
        if os.path.isdir(p) and p not in sys.path:
            sys.path.insert(0, p)
    try:
        import multiline_ultra as M
    except Exception as exc:
        bad("无法导入计费桥接库：%s" % exc)
        note("请确认 _plan_a_lib 目录与本脚本在同一级")
        raise SystemExit(1)
    try:
        import plan_a_device as device
        device.SERIAL = serial
        device.pick_device = lambda: None
        device.ADB = ADB or device.find_adb()
    except Exception as exc:
        bad("无法导入设备模块：%s" % exc)
        raise SystemExit(1)
    return M


# ---------------------------------------------------------------------------
# 扫描
# ---------------------------------------------------------------------------
def scan_trials(bridge, candidates, exclude_15=True):
    print("[1/3] 查询 %d 个候选 SKU ..." % len(candidates))
    try:
        offers = bridge.query(candidates)
    except Exception as exc:
        print("      ❌ 查询失败：%s" % exc)
        print("         原因：网络中断 / Play 未就绪 / frida 掉了")
        return None
    print("      返回 %d 条 offer" % len(offers))

    trials, skipped = [], []
    seen = set()
    for row in offers:
        prod = row.get("product")
        token = row.get("token")
        if not prod or not token or prod in seen:
            continue
        phases = row.get("phases")
        if not isinstance(phases, list) or not phases:
            continue
        h = phases[0]
        try:
            micros = int(h.get("micros") or -1)
        except (TypeError, ValueError):
            continue
        if micros != 0:
            continue
        months = period_to_months(h.get("period"))
        if months <= 0:
            continue
        seen.add(prod)
        item = {"product": prod, "offerId": row.get("id") or "(base)",
                "token": token, "period": h.get("period"), "months": months}
        if exclude_15 and abs(months - EXCLUDED_MONTHS) < 0.01:
            skipped.append(item)
            continue
        trials.append(item)

    trials.sort(key=lambda x: x["months"])
    if skipped:
        print("      已剔除 %d 个 15 个月档（老版本说会失败；"
              "2026-12 实测本机可拉起，要它就用 --allow-15）：" % len(skipped))
        for s in skipped:
            print("        - %s" % s["product"])
    return trials


def print_trials(trials):
    if not trials:
        print("      ❌ 没有可用免费试用")
        return
    print("\n[2/3] 可用免费试用（已按时长排序，长的在最后）：")
    print("      %-3s %-32s %-16s %s" % ("#", "SKU", "Offer", "时长"))
    print("      " + "-" * 70)
    for i, t in enumerate(trials, 1):
        print("      %-3d %-32s %-16s %s"
              % (i, t["product"], t["offerId"], months_label(t["months"])))
    print("      " + "-" * 70)
    print("      共 %d 份，最长 %s，最短 %s"
          % (len(trials), months_label(trials[-1]["months"]),
             months_label(trials[0]["months"])))
    print("      权益可持续约 %s（取最长那份，不是累加）"
          % months_label(trials[-1]["months"]))


# ---------------------------------------------------------------------------
# 拉起后读屏诊断：Play 到底有没有把收银台显示出来、卡在哪一步
# ---------------------------------------------------------------------------
# 注意：只认「添加付款方式」这种拦截标题；
# 正常收银台里也有「您可能会在付款方式中看到一笔临时冻结款项」这种说明，不能算拦截
PAY_HINTS = ("添加付款方式", "添加 PayPal", "添加卡", "兑换代码")
CARD_HINTS = ("Mastercard", "Visa", "Discover", "American Express", "银联", "JCB")
TRIAL_HINTS = ("今天应付", "免费试用", "订阅", "试用", "Subscribe", "Trial")


def ui_texts(serial):
    """uiautomator dump 抓屏上所有可见文字，失败就返回空表。"""
    if not (ADB and serial):
        return []
    remote = "/sdcard/_pa_ui.xml"
    code, _out, _err = run([ADB, "-s", serial, "shell", "uiautomator dump %s" % remote],
                           timeout=30)
    if code != 0:
        return []
    local = Path(tempfile.gettempdir()) / "_pa_ui.xml"
    code, _out, _err = run([ADB, "-s", serial, "pull", remote, str(local)], timeout=30)
    if code != 0 or not local.is_file():
        return []
    try:
        root = ET.parse(str(local)).getroot()
    except Exception:
        return []
    out = []
    for node in root.iter("node"):
        text = (node.get("text") or "").strip()
        desc = (node.get("content-desc") or "").strip()
        for value in (text, desc):
            if value and value not in out:
                out.append(value)
    return out



def ui_nodes(serial):
    """返回 [(y, x, text)]，按 y 排序。用来把「开始日期」和右侧金额配成一行。"""
    if not (ADB and serial):
        return []
    remote = "/sdcard/_pa_ui.xml"
    if run([ADB, "-s", serial, "shell", "uiautomator dump %s" % remote], timeout=30)[0] != 0:
        return []
    local = Path(tempfile.gettempdir()) / "_pa_ui.xml"
    if run([ADB, "-s", serial, "pull", remote, str(local)], timeout=30)[0] != 0:
        return []
    if not local.is_file():
        return []
    try:
        root = ET.parse(str(local)).getroot()
    except Exception:
        return []
    rows = []
    for node in root.iter("node"):
        text = (node.get("text") or "").strip()
        if not text:
            continue
        bounds = node.get("bounds") or ""
        m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", bounds)
        if not m:
            continue
        x1, y1, x2, y2 = (int(v) for v in m.groups())
        rows.append(((y1 + y2) // 2, (x1 + x2) // 2, text))
    rows.sort()
    return rows


def screen_timeline(serial):
    """从多份叠加的确认页里解出「开始日期 → 以后每月多少钱」。"""
    rows = ui_nodes(serial)
    timeline, current = [], ""
    for _y, _x, text in rows:
        if text.startswith("开始日期") and "年" in text:
            current = text
        elif "US$" in text and "/month" in text and current:
            timeline.append((current.replace("开始日期：", "").strip(), text.strip()))
            current = ""
    groups = [t for _y, _x, t in rows if "以及另外" in t]
    return timeline, groups


def probe_checkout(serial):
    """看一眼收银台真实状态，返回 'payment' / 'checkout' / 'unknown'。"""
    head("收银台自检（读屏）")
    code, out, _err = run(
        [ADB, "-s", serial, "shell",
         "dumpsys window 2>/dev/null | grep -E 'mCurrentFocus|mFocusedApp'"], timeout=20)
    focus = (out or "").strip().replace("\n", " | ")
    if focus:
        note("前台：%s" % focus[:180])
    on_billing = ("billing" in focus) or ("vending" in focus)

    texts = ui_texts(serial)
    joined = " ".join(texts)
    if texts:
        preview = [t for t in texts if len(t) <= 40][:10]
        note("屏幕文字：%s" % (" / ".join(preview) if preview else "(空)"))

    # 付款前的 Google 身份验证页：必须本人输密码，脚本不参与
    if any(k in joined for k in ("输入您的密码", "在此设备上记住我的登录信息", "忘记了密码")):
        print("      🔐 卡在【输入您的密码】：Play 要你本人验证 Google 账号。")
        print("         这一步必须你自己在模拟器里输密码 —— 本脚本不收集、不写任何凭据。")
        print("         输完点【验证】→ 回到订阅说明页 → 再点一次【订阅】成交。")
        print("         想以后不重复弹：勾上「在此设备上记住我的登录信息」。")
        return "auth"

    trial_line = next((t for t in texts if "免费试用" in t and len(t) <= 48), "")
    price_line = next((t for t in texts if "US$" in t or "¥" in t or "month" in t.lower()), "")
    # 优先取「2028年6月6日」这种真正的收费起始日，别把「开始日期：今天」当成日期
    date_line = next((t for t in texts if "年" in t and "月" in t and len(t) <= 24), "")
    card_line = next((t for t in texts if any(k in t for k in CARD_HINTS) and len(t) <= 40), "")

    wall = "添加付款方式" in joined
    if not wall and not trial_line:
        wall = any(h in joined for h in ("添加 PayPal", "兑换代码", "添加卡"))

    if wall and not trial_line:
        print("      ⚠️  卡在【添加付款方式】：这个 Google 账号还没绑支付方式。")
        print("         Play 的规矩：免费试用也必须有有效付款方式，0 元单一样。")
        print("         处理：在模拟器里点「添加卡 / 添加 PayPal / 兑换代码」自己绑好，")
        print("               然后重跑本脚本，就会出「今天应付 US$0.00」的确认页。")
        print("         付款信息本脚本不碰，也不该碰。")
        return "payment"

    if "即将扣款" in joined:
        title = next((t for t in texts if "另外" in t and "件" in t), "") or "单份"
        free_items = [t for t in texts if "免费试用" in t]
        m0 = re.search(r"US\$([\d.]+)", joined)
        print("      ✅ 收银台已就绪（还没到最终确认页）：%s" % title)
        print("         今日应付：US$%s%s" % (m0.group(1) if m0 else "0.00",
                                            "（页面写的就是 US$0.00）" if m0 and m0.group(1) == "0.00" else ""))
        if free_items:
            print("         含免费试用条目 %d 个，例如：%s" % (len(free_items), free_items[0][:40]))
        print("         → 点【订阅】进最终确认页，核对各份到期日后再点一次【订阅】成交。")
        if card_line:
            print("         支付方式：%s" % card_line)
        return "checkout"

    timeline, groups = screen_timeline(serial)
    if timeline and not trial_line:
        count = None
        m = re.search(r"另外\s*(\d+)\s*件", joined)      # 标题「+ 另外 7 件」最准
        if m:
            count = int(m.group(1)) + 1
        label = ("共 %d 份" % count) if count else "多份（折叠显示，以标题「+ 另外 N 件」为准）"
        print("      ⚠️  这是【多份叠加】的最终确认页：%s —— 还没成交。" % label)
        print("         按页面上的价格时间线，成交后你会这样被扣：")
        for date, amount in timeline:
            print("           %s 起   %s" % (date, amount))
        print("         今天应付 US$0.00，但上面每个日期都会各扣一笔。")
        print("         → 只想白嫖最长的一份：按返回键退出这单，"
              "跑 pro_trials.py --only-longest（只订 1 份，扣款点也只剩 1 个）。")
        print("         → 确认要全部叠上：点底部【订阅】才成交。")
        return "confirm"

    if trial_line:
        print("      ✅ 收银台已就绪，逐项核对：")
        print("         套餐：%s" % trial_line)
        if date_line:
            print("         收费起始：%s" % date_line)
        if price_line:
            print("         之后价格：%s" % price_line)
        print("         支付方式：%s" % (card_line or "未显示（可能需要下拉才能看到）"))
        print("         今日应付：免费试用期内应为 US$0.00")
        print("         → 核对无误后：点【订阅】→ 确认页再点一次【订阅】→ 等处理完（别断网）")
        if "订阅" in joined:
            print("         屏幕上已有【订阅】按钮，可以直接点。")
        return "checkout"

    if not on_billing:
        print("      ⚠️  前台不是 Play 收银台：Google One 可能被切到后台了。")
        print("         把 Google One 切回前台，或直接重跑本脚本。")
        return "unknown"

    print("      ⚠️  收银台在前台，但没读到金额/试用字样（可能还在加载）。")
    print("         等两秒再看，或重跑本脚本。")
    return "unknown"


# ---------------------------------------------------------------------------
# 价目表：每份试用到期后到底怎么收费
# ---------------------------------------------------------------------------
def add_months(day, months):
    total = int(round(months))
    y, m = divmod(day.month - 1 + total, 12)
    year, month = day.year + y, m + 1
    return datetime.date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def _price_of(phase):
    try:
        micros = int(phase.get("micros") or 0)
    except (TypeError, ValueError):
        micros = 0
    return micros / 1_000_000.0


def describe_pricing(rows):
    """把 query 回来的 offers 摊平成：免费期 + 到期日 + 之后每期多少钱。"""
    today = datetime.date.today()
    items, seen = [], set()
    for row in rows:
        prod = row.get("product")
        token = row.get("token")
        if not prod or not token or prod in seen:
            continue
        phases = row.get("phases")
        if not isinstance(phases, list) or not phases:
            continue
        free = phases[0]
        if _price_of(free) != 0:
            continue
        months = period_to_months(free.get("period"))
        if months <= 0:
            continue
        seen.add(prod)
        paid = None
        for phase in phases[1:]:
            if _price_of(phase) > 0:
                paid = phase
                break
        items.append({
            "product": prod,
            "offerId": row.get("id") or "(base)",
            "months": months,
            "free_label": months_label(months),
            "end_date": add_months(today, months),
            "paid": paid,
            "paid_price": (paid or {}).get("formatted") or "-",
            "paid_period": (paid or {}).get("period") or "-",
            "paid_months": period_to_months((paid or {}).get("period")),
        })
    items.sort(key=lambda x: x["months"])
    return items, today


def print_pricing(items, today):
    print("\n[价目] 今天 %s —— 免费期内扣款 US$0.00，到期后各自转正式订阅" % today)
    print("      %-32s %-8s %-12s %-14s %s"
          % ("SKU", "免费期", "到期日", "之后价格", "之后周期"))
    print("      " + "-" * 96)
    for it in items:
        paid_period = it["paid_period"]
        per = {"P1M": "每月", "P1Y": "每年", "P6M": "每 6 个月", "P3M": "每 3 个月"}.get(
            paid_period, paid_period)
        print("      %-32s %-8s %-12s %-14s %s"
              % (it["product"], it["free_label"], it["end_date"], it["paid_price"], per))
    print("      " + "-" * 96)

    monthly = [it for it in items if it["paid_period"] == "P1M" and it["paid"]]
    yearly = [it for it in items if it["paid_period"] == "P1Y" and it["paid"]]
    if monthly:
        unit = monthly[0]["paid_price"]
        print("      %d 份是「每月 %s」：全部到期且都不取消 → 每月合计 %d × %s"
              % (len(monthly), unit, len(monthly), unit))
    if yearly:
        print("      %d 份是年付档：%s" % (len(yearly), "、".join(
            "%s=%s" % (it["product"], it["paid_price"]) for it in yearly)))
    print("      权益时长 = 最长那份（%s），不是 9 份累加" % items[-1]["free_label"])
    print("      每份的「XX 之前取消」按各自到期日算；取消后仍可用到该日期")


# ---------------------------------------------------------------------------
# 订阅回查：直接读 Play 的 library.db，确认到底有没有真订上
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# 只读：读 Google One「会员方案」页，确认当前方案 / 试用期 / 之后价格
# ---------------------------------------------------------------------------
def read_plan(serial):
    head("会员方案（Google One）")
    run([ADB, "-s", serial, "shell",
         "am start -n com.google.android.apps.subscriptions.red/"
         "com.google.android.apps.subscriptions.red.LauncherActivity"], timeout=40)
    time.sleep(5)
    rows = ui_nodes(serial)
    tab = next((x for x in rows if x[2] == "会员方案"), None)
    if tab:
        run([ADB, "-s", serial, "shell", "input tap %d %d" % (tab[1], tab[0])], timeout=20)
        time.sleep(5)
        rows = ui_nodes(serial)

    texts = [t for _y, _x, t in rows]
    joined = " ".join(texts)
    keys = ("当前方案", "试用", "US$", "月", "年", "取消", "下次付款")
    shown = [t for t in texts if any(k in t for k in keys) and len(t) <= 60]
    for t in shown[:18]:
        print("      %s" % t)
    if "试用" in joined and "US$0" in joined.replace(" ", ""):
        print("\n      ✅ 结论：当前在免费试用期，本期应付 US$0")
        print("         → 试用结束前取消即可，取消不影响已到手权益")
    elif "US$0" in joined.replace(" ", ""):
        print("\n      ✅ 本期应付 US$0")
    return 0


def verify_subscription(serial):
    head("订阅回查（Play library.db）")
    for p in (str(LIB_DIR), str(HERE)):
        if os.path.isdir(p) and p not in sys.path:
            sys.path.insert(0, p)
    try:
        import multiline_ultra as M
        import plan_a_device as device
    except Exception as exc:
        bad("导入桥接库失败：%s" % exc)
        return 1
    device.ADB = ADB
    device.SERIAL = serial
    try:
        rows = M.query_library_purchases(device)
    except Exception as exc:
        bad("读取 library.db 失败：%s" % exc)
        note("需要 root；或 Play 还没落库，等 10 秒再查")
        return 1
    if not rows:
        warn("没有查到任何 g1.* 订阅 —— 说明这单还没成立")
        return 1

    import datetime
    print("      %-40s %-12s %-20s %s" % ("products", "token", "下单时间", "state"))
    print("      " + "-" * 92)
    for row in sorted(rows, key=lambda r: int(r.get("purchaseTime") or 0), reverse=True):
        ts = int(row.get("purchaseTime") or 0) / 1000.0
        when = "-"
        if ts > 0:
            when = datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
        print("      %-40s %-12s %-20s %s"
              % (",".join(row.get("products") or []),
                 (row.get("purchaseToken") or "")[:10] + "…", when,
                 row.get("purchaseState")))
    print("      " + "-" * 92)
    products = sorted({p for row in rows for p in (row.get("products") or [])})
    print("      在册订阅：%s" % "、".join(products))
    if any("18months" in p for p in products):
        print("      ✅ 18 个月那档在册")
    print("      下一步：Play → 头像 → 付款和订阅 → 订阅，核对「下次付款日期」")
    return 0


def launch_stack(bridge, trials, serial=None):
    if not trials:
        print("[X] 没有试用可以开通")
        return False
    items = [{"product": t["product"], "offerToken": t["token"], "keep": False}
             for t in trials]
    print("\n[3/3] 拉起收银台，共 %d 份试用 ..." % len(items))
    try:
        launched = bridge.launch({"action": "launch", "stage": "stack-trials", "oldToken": "",
                                  "items": items,
                                  "expectedProducts": [t["product"] for t in trials]}) or {}
    except Exception as exc:
        print("      ❌ 拉起失败：%s" % exc)
        print("         原因：网络中断 / 上一单还在处理 / Play 缓存异常 / 没有可用 Activity")
        return False

    code = launched.get("code")
    if code != 0:
        print("      ❌ Play 拒绝了这单，收银台不会出现（ResponseCode=%s）" % code)
        print("         debugMessage：%s" % (launched.get("message") or "(空)"))
        print("         常见含义：")
        print("           1  USER_CANCELED      上一步弹窗被关掉")
        print("           2  SERVICE_UNAVAILABLE  Play 服务没起来 / 网络断了")
        print("           3  BILLING_UNAVAILABLE 当前账号或地区不支持这些 SKU")
        print("           4  ITEM_UNAVAILABLE    这些档位在这个账号上已下架 / 已领过")
        print("           5  DEVELOPER_ERROR     参数被拒（多半是 offerToken 过期）")
        print("           7  ITEM_ALREADY_OWNED  已经有一份在生效，先取消再叠加")
        return False

    print("      ✅ launchBillingFlow 返回 0（Play 接受了这单）")
    probe_checkout(serial or SERIAL)
    return True


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------
def main():
    global ADB, SERIAL
    ap = argparse.ArgumentParser(description="Pro 试用叠加开通（macOS）")
    ap.add_argument("--serial", default=None)
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--env", action="store_true", help="只做环境自检与修复")
    ap.add_argument("--fix", action="store_true", help="环境自检时自动安装缺失依赖")
    ap.add_argument("--list-devices", action="store_true")
    ap.add_argument("--skus", default=None)
    ap.add_argument("--probe", action="store_true", help="只读屏看当前收银台状态，不搞 frida")
    ap.add_argument("--offers", "--pricing", dest="offers", action="store_true",
                    help="只查价目：每份试用到期后怎么收费")
    ap.add_argument("--offers-all", dest="offers_all", action="store_true",
                    help="列出每个商品下的全部 offer（不按商品去重，能看出脚本丢了哪些）")
    ap.add_argument("--only-longest", dest="only_longest", action="store_true",
                    help="只开最长的一份试用（其余不开，少埋扣款点）")
    ap.add_argument("--allow-15", dest="allow_15", action="store_true",
                    help="不再剔除 15 个月档（实测它到底能不能拉起）")
    ap.add_argument("--verify", action="store_true", help="回查是否真的订上了（读 library.db）")
    ap.add_argument("--plan", action="store_true", help="只读 Google One 会员方案页：试用期与之后价格")
    args = ap.parse_args()

    if args.plan:
        if not find_adb():
            return 1
        devs = list_devices()
        serial = args.serial or (devs[0] if devs else "")
        if not serial:
            print("没有在线设备")
            return 1
        return read_plan(serial)

    if args.verify:
        if not find_adb():
            return 1
        devs = list_devices()
        serial = args.serial or (devs[0] if devs else "")
        if not serial:
            print("没有在线设备")
            return 1
        ok("设备：%s" % serial)
        return verify_subscription(serial)

    if args.probe:
        if not find_adb():
            return 1
        devs = list_devices()
        if not devs:
            print("没有在线设备")
            return 1
        probe_checkout(args.serial or devs[0])
        return 0

    if args.list_devices:
        find_adb()
        devs = list_devices()
        if not devs:
            print("没有在线设备")
            return 1
        for d in devs:
            print("%-22s %s" % (d, device_account(d) or "未登录 Google 账号"))
        return 0

    # 指定了设备就直接用它，但仍做基础环境检查
    if args.serial:
        if not find_adb():
            return 1
        if args.env:
            return 0 if env_check(args.fix) else 1
        check_python()
        if not frida_version():
            bad("没装 frida")
            note("先双击「00_环境自检与修复.command」，或在 env 模式加 --fix")
            return 1
        if not check_module():
            return 1
        serial = args.serial
        if serial not in list_devices():
            bad("设备 %s 不在线" % serial)
            run([ADB, "connect", serial], timeout=10)
            if serial not in list_devices():
                return 1
        acct = device_account(serial)
        if not acct:
            bad("设备 %s 上检测不到 Google 账号 —— 环境有问题" % serial)
            note("请确认模拟器已登录 Google 账号、装好 Play 商店和 Google One、网络正常")
            return 1
        ok("设备 %s（%s）" % (serial, acct))
    else:
        serial = env_check(args.fix)
        if not serial:
            return 1
        SERIAL = serial
        if args.env:
            return 0

    candidates = CANDIDATE_SKUS
    if args.skus:
        candidates = [s.strip() for s in args.skus.split(",") if s.strip()]

    M = load_bridge(serial)
    try:
        with M.FridaBridge() as bridge:
            if args.offers_all:
                offers = bridge.query(candidates)
                print("\n=== 全部 offer（同一商品可能有多个，脚本默认只取第一个免费档） ===")
                rows = sorted(offers, key=lambda r: (r["product"], str(r.get("id"))))
                for r in rows:
                    free = [p for p in r["phases"] if p["micros"] == "0"]
                    tag = ("免费 %-6s" % free[0]["period"]) if free else "无免费档 "
                    print("      %-30s %-22s %s phases=%d"
                          % (r["product"], str(r.get("id")), tag, len(r["phases"])))
                free_rows = [r for r in rows
                             if any(p["micros"] == "0" for p in r["phases"])]
                products = sorted({r["product"] for r in free_rows})
                print("\n      免费 offer %d 条，但只有 %d 个不同商品 —— 收银台最多塞 %d 份"
                      % (len(free_rows), len(products), len(products)))
                print("      （同一商品只能有一份订阅，多塞同一个商品的 offer 没有意义）")
                return 0

            if args.offers:
                offers = bridge.query(candidates)
                items, today = describe_pricing(offers)
                print_pricing(items, today)
                print("\n（--offers 模式，只读价目，不拉起收银台）")
                return 0
            trials = scan_trials(bridge, candidates,
                                 exclude_15=not args.allow_15)
            if trials is None:
                return 1
            print_trials(trials)
            if args.only_longest and trials:
                keep = trials[-1]
                print("\n[!] --only-longest：只开最长的一份 %s（%s），"
                      "另外 %d 份不开 —— 免费时长一样，扣款点少 %d 个"
                      % (keep["product"], months_label(keep["months"]),
                         len(trials) - 1, len(trials) - 1))
                trials = [keep]
            if args.scan:
                print("\n（--scan 模式，不拉起收银台）")
                return 0
            if not trials:
                return 1
            if not launch_stack(bridge, trials, serial):
                return 1
            print("""
---------------------------------------------------------------
在模拟器里核对收银台：

  • 标题「Google AI Pro (5 TB) + 另外 N 件」
  • 今天应付必须是 US$0.00
  • 显示「以及另外 N 个」是折叠，不是漏项

确认无误：
  1. 点【订阅】
  2. 出现最终确认页（各份时长 + 「XX 之前取消」）
  3. 再点一次【订阅】
  4. 等「正在处理」结束 —— 这 15 秒不能断网、不能让 Mac 睡眠

⚠ 成交那 15 秒断网会导致订单作废，只能重来。
⚠ 本次运行已用 caffeinate 阻止休眠，窗口关掉后自动恢复。
---------------------------------------------------------------""")
            return 0
    except Exception as exc:
        print("\n[X] 运行出错：%s" % exc)
        print("    如果是 frida 连接问题，重开模拟器里的 Google One 再试。")
        return 1


if __name__ == "__main__":
    sys.exit(main())
