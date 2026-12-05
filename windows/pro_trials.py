# -*- coding: utf-8 -*-
"""
Pro 试用叠加开通工具
--------------------------------------------------
1. 环境自检（Python / adb / frida / 设备 / root / Google One / Play 商店 / 计费模块）
2. 环境不全时自动修复（装 frida、下发 frida-server、写 _env.local.bat）
3. 扫描所有已知的 Google AI Pro 免费试用 SKU（自动剔除 15 个月档）
4. 按试用时长排序（短的在前，长的在后）
5. 一次性塞进同一个 Play 收银台，点订阅即可全部叠加

用法：
    python pro_trials.py                    # 环境自检 + 扫描 + 拉起收银台
    python pro_trials.py --scan             # 只扫描，不拉起
    python pro_trials.py --env              # 只做环境自检与修复
    python pro_trials.py --serial 127.0.0.1:16448
    python pro_trials.py --list-devices
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import urllib.request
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

ADB_CANDIDATES = [
    str(HERE / "platform-tools" / "adb.exe"),
    r"C:\platform-tools\adb.exe",
    r"C:\adb\adb.exe",
    r"D:\platform-tools\adb.exe",
    r"D:\adb\adb.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"),
    os.path.expandvars(r"%USERPROFILE%\AppData\Local\Android\Sdk\platform-tools\adb.exe"),
    r"C:\Program Files\Netease\MuMu\nx_device\12.0\shell\adb.exe",
    r"D:\Program Files\Netease\MuMu\nx_device\12.0\shell\adb.exe",
    r"C:\Program Files\Netease\MuMuPlayer-12.0\shell\adb.exe",
    r"D:\Program Files\Netease\MuMuPlayer-12.0\shell\adb.exe",
    r"C:\Program Files\LDPlayer\LDPlayer9\adb.exe",
    r"D:\Program Files\LDPlayer\LDPlayer9\adb.exe",
    r"C:\Program Files\BlueStacks_nxt\HD-Adb.exe",
]

EMU_PORTS = ("16384", "16416", "16448", "7555", "62001", "21503", "5555")

ADB = ""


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
def check_python():
    head("Python")
    ver = "%d.%d.%d" % sys.version_info[:3]
    if sys.version_info < (3, 9):
        bad("Python %s 过低（需要 3.9+）：%s" % (ver, sys.executable))
        return False
    ok("Python %s" % ver)
    if "WindowsApps" in sys.executable:
        warn("当前是应用商店占位 Python，frida 可能装不上；建议换本机安装版")
    return True


def frida_version():
    code, out, _ = run([sys.executable, "-c", "import frida;print(frida.__version__)"], timeout=120)
    if code == 0:
        return out.strip()
    return ""


def check_frida(fix):
    head("frida（电脑端）")
    ver = frida_version()
    if ver:
        ok("frida %s" % ver)
        if not ver.startswith(REQUIRED_FRIDA):
            warn("建议用 %s，当前 %s；版本不一致时模拟器端 server 也要同步" % (REQUIRED_FRIDA, ver))
        return True
    bad("没装 frida")
    if not fix:
        note("运行 01_环境自检与修复.bat 会自动安装")
        return False
    note("正在安装 frida==%s ..." % REQUIRED_FRIDA)
    code, out, err = run([sys.executable, "-m", "pip", "install",
                          "frida==%s" % REQUIRED_FRIDA, "-q"], timeout=900)
    if code == 0 and frida_version():
        ok("frida 安装完成：%s" % frida_version())
        return True
    bad("frida 安装失败")
    if err:
        note(err.strip().splitlines()[-1] if err.strip() else "")
    note("手动执行：%s -m pip install frida==%s" % (sys.executable, REQUIRED_FRIDA))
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
        for cand in ADB_CANDIDATES:
            if not cand:
                continue
            p = Path(cand)
            if not p.is_file():
                continue
            code, _, _ = run([str(p), "version"], timeout=20)
            if code == 0:
                found = str(p)
                break
    if not found:
        bad("找不到 adb.exe")
        note("把 platform-tools 解压到本目录，或装到下面任一位置：")
        note("  %s" % (HERE / "platform-tools" / "adb.exe"))
        note(r"  C:\platform-tools\adb.exe")
        note(r"  %%LOCALAPPDATA%%\Android\Sdk\platform-tools\adb.exe")
        note("或直接启动 MuMu / LDPlayer，用它们自带的 adb")
        return ""
    ADB = found
    ok("adb：%s" % found)
    if "MuMu" in found or "Netease" in found:
        warn("用的是模拟器自带 adb，个别机器会和自带服务抢端口；有 platform-tools 时优先用它")
    run([ADB, "start-server"], timeout=60)
    return found


def list_devices(connect_auto=True):
    if not ADB:
        return []
    if connect_auto:
        for port in EMU_PORTS:
            run([ADB, "connect", "127.0.0.1:%s" % port], timeout=8)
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


def check_device():
    head("模拟器设备")
    devs = list_devices()
    if not devs:
        bad("没有检测到任何在线设备")
        note("请先启动模拟器，并在模拟器设置里打开「ADB 调试 / 本地连接」")
        note("已尝试自动连接端口：%s" % ", ".join(EMU_PORTS))
        return None

    ok("在线设备 %d 台" % len(devs))
    rows = []
    for d in devs:
        acct = device_account(d)
        code, boot, _ = run([ADB, "-s", d, "shell", "getprop sys.boot_completed"], timeout=15)
        booted = boot.strip() == "1"
        rows.append({"serial": d, "account": acct, "booted": booted})
        print("     %-22s %s  %s" % (d, "启动完成" if booted else "未启动完成",
                                     acct or "未登录 Google 账号"))

    # 直接用第一台「启动完成 + 有账号」的设备。实际使用中只会有台模拟器在跑。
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
    note("在模拟器设置里打开 root（MuMu：设置 → 其他 → root 权限）")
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
    bad("缺少 _plan_a_lib\\modules\\module_910.apk")
    note("这个文件是必须的（Billing 9.1.0），整个文件夹要完整解压")
    return False


def write_env_local():
    head("环境记录")
    p = HERE / "_env.local.bat"
    try:
        p.write_text('@echo off\r\nrem generated by pro_trials.py - do not edit\r\n'
                     'set "ADB_PATH=%s"\r\n' % ADB, encoding="ascii")
        ok("已写入 %s" % p.name)
    except Exception as exc:
        warn("写 _env.local.bat 失败：%s" % exc)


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
    global ADB
    if adb_ok:
        pass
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
def scan_trials(bridge, candidates):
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
        if abs(months - EXCLUDED_MONTHS) < 0.01:
            skipped.append(item)
            continue
        trials.append(item)

    trials.sort(key=lambda x: x["months"])
    if skipped:
        print("      已剔除 %d 个 15 个月档（该档拉起收银台会失败）：" % len(skipped))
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


def launch_stack(bridge, trials):
    if not trials:
        print("[X] 没有试用可以开通")
        return False
    items = [{"product": t["product"], "offerToken": t["token"], "keep": False}
             for t in trials]
    print("\n[3/3] 拉起收银台，共 %d 份试用 ..." % len(items))
    try:
        bridge.launch({"action": "launch", "stage": "stack-trials", "oldToken": "",
                       "items": items,
                       "expectedProducts": [t["product"] for t in trials]})
    except Exception as exc:
        print("      ❌ 拉起失败：%s" % exc)
        print("         原因：网络中断 / 上一单还在处理 / Play 缓存异常")
        return False
    print("      ✅ 收银台已拉起")
    return True


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------
def main():
    global ADB
    ap = argparse.ArgumentParser(description="Pro 试用叠加开通")
    ap.add_argument("--serial", default=None)
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--env", action="store_true", help="只做环境自检与修复")
    ap.add_argument("--fix", action="store_true", help="环境自检时自动安装缺失依赖")
    ap.add_argument("--list-devices", action="store_true")
    ap.add_argument("--skus", default=None)
    args = ap.parse_args()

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
        ADB = ADB or ""
        if args.env:
            return 0 if env_check(args.fix) else 1
        check_python()
        if not frida_version():
            bad("没装 frida")
            note("先跑 01_环境自检与修复.bat 或在 env 模式加 --fix")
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
        if args.env:
            return 0

    candidates = CANDIDATE_SKUS
    if args.skus:
        candidates = [s.strip() for s in args.skus.split(",") if s.strip()]

    M = load_bridge(serial)
    try:
        with M.FridaBridge() as bridge:
            trials = scan_trials(bridge, candidates)
            if trials is None:
                return 1
            print_trials(trials)
            if args.scan:
                print("\n（--scan 模式，不拉起收银台）")
                return 0
            if not trials:
                return 1
            if not launch_stack(bridge, trials):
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
  4. 等「正在处理」结束 —— 这 15 秒不能断网

⚠ 成交那 15 秒断网会导致订单作废，只能重来。
---------------------------------------------------------------""")
            return 0
    except Exception as exc:
        print("\n[X] 运行出错：%s" % exc)
        print("    如果是 frida 连接问题，重开模拟器里的 Google One 再试。")
        return 1


if __name__ == "__main__":
    sys.exit(main())
