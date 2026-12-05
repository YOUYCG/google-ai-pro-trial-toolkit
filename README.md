# Google AI Pro 试用档工具集（macOS + Windows）

在 **已 root 的 Android 模拟器**上，通过 Frida 注入 Google One 进程调用 Play BillingClient，
读出账号上所有 Google AI Pro 免费试用档（含普通页面看不到的隐藏 offer），可以只查询，
也可以一次把多档塞进同一个 Play 收银台。

> 只在自己的账号、自己的模拟器、自己的付款方式上用。
> 免费档到期会转成正式订阅，**记得按时取消** —— 到期日怎么算见 [docs/付费与取消.md](docs/付费与取消.md)。

同一个工具的两个平台版本，逻辑同源：

| 平台 | 目录 | 入口 | 状态 |
|---|---|---|---|
| **macOS** | [`macos/`](macos/) | 双击 `*.command` | 主力版本，近期在 MuMu Pro for Mac + Android 12 上逐项实测修复 |
| **Windows** | [`windows/`](windows/) | 双击 `*.bat` | 原始版本（`.bat` + `adb.exe`），功能未与 mac 版同步 |

## 两边有什么差别

mac 版是在 Windows 版基础上迁移并修 bug 得到的，主要差异：

| 项目 | Windows 版 | macOS 版 |
|---|---|---|
| adb | `adb.exe`，扫 `C:\Program Files\Netease\MuMu...` 等 | `adb`，brew / Android SDK / MuMu Pro 自带 / 自动下载 darwin platform-tools |
| frida | 装进系统 python | 装进项目 `.venv`（避开 Homebrew `externally-managed-environment`） |
| 环境记录 | `_env.local.bat` | `_env.local.sh` |
| 模拟器端口 | 全部连一遍 | 连上一个就停 + 按 `ro.serialno` 去重，避免同一台机三个别名 |
| 网络处理 | 会强停 Clash 类 App | **只清 `http_proxy`，绝不动 VPN**（强停 tun 会导致 Play 查询直接失败） |
| 拉起后诊断 | 无 | `--probe` 读屏分辨：绑卡页 / 密码页 / 「即将扣款」首屏 / 最终确认页 / Play 订阅页 |
| 价目 / 回查 | 无 | `--offers` `--offers-all` `--verify` `--plan` |
| 只开最长一份 | 无 | `--only-longest` |

> Windows 版目前**没有** mac 版后加的 `--offers / --offers-all / --only-longest / --allow-15 /
> --probe / --verify / --plan`。想要对齐，见文末 Roadmap。

## 快速开始（macOS）

```bash
git clone https://github.com/YOUYCG/google-ai-pro-trial-toolkit.git
cd google-ai-pro-trial-toolkit/macos

# 计费模块自备（见下）
mkdir -p _plan_a_lib/modules && cp /path/to/your/module_910.apk _plan_a_lib/modules/

./一键安装环境.command     # .venv + frida 16.5.9 + adb + 连模拟器
./00_环境自检与修复.command # 复核
./只扫描_不开单.command     # 只读扫描
```

## 快速开始（Windows）

```powershell
cd google-ai-pro-trial-toolkit\windows
# 计费模块：把 module_910.apk 放到 _plan_a_lib\modules\
一键安装环境.bat
00_环境自检与修复.bat
只扫描_不开单.bat
```

## 命令（macOS 版）

```bash
P=./.venv/bin/python

$P pro_trials.py --env --fix      # 环境自检 + 自动修复
$P pro_trials.py --list-devices   # 设备与账号
$P pro_trials.py --scan           # 只扫描，不拉起
$P pro_trials.py --offers         # 价目表：每份到期后怎么收费
$P pro_trials.py --offers-all     # 每个商品下的全部 offer（含被去重掉的）
$P pro_trials.py                  # 全部可用档 → 拉起叠加收银台
$P pro_trials.py --only-longest   # 只开最长的一份
$P pro_trials.py --allow-15       # 把 15 个月档纳入候选
$P pro_trials.py --skus a,b       # 指定 SKU
$P pro_trials.py --probe          # 只读屏看当前收银台状态
$P pro_trials.py --verify         # 读 Play library.db 回查订阅
$P pro_trials.py --plan           # 读 Google One 会员方案页
```

Windows 版（原始版）只有：

```bat
python pro_trials.py --env --fix
python pro_trials.py --scan
python pro_trials.py
python pro_trials.py --serial 127.0.0.1:16384
python pro_trials.py --list-devices
python pro_trials.py --skus a,b
```

## 目录结构

```
google-ai-pro-trial-toolkit/
├─ README.md                      ← 本文件
├─ LICENSE                        MIT
├─ .gitattributes                 .bat=CRLF / .command/.sh/.py=LF
├─ .gitignore                     屏蔽 venv、_env.local.*、*.db、截图、*.apk
├─ macos/
│  ├─ 一键安装环境.command / 00_环境自检与修复.command
│  ├─ 只扫描_不开单.command / 开通Pro试用叠加.command
│  ├─ _common.sh                 Finder 启动补 PATH、找 python、pause
│  ├─ pro_trials.py              核心（含价目、读屏、回查）
│  ├─ setup_env.py               .venv / frida / adb / 设备连接
│  ├─ requirements.txt           frida==16.5.9
│  ├─ 使用说明.md                完整说明：流程、差异、坑
│  └─ _plan_a_lib/
│     ├─ multiline_ultra.py      Frida 桥接 + BillingFlowParams 构造
│     ├─ plan_a_device.py        adb / root / frida-server / 网络
│     ├─ plan_a_envcheck.py      独立环境自检
│     └─ modules/                计费模块放这里（不入库）
├─ windows/
│  ├─ 一键安装环境.bat / 00_环境自检与修复.bat
│  ├─ 只扫描_不开单.bat / 开通Pro试用叠加.bat
│  ├─ pro_trials.py / setup_env.py
│  ├─ 使用说明.md                Windows 原始说明
│  └─ _plan_a_lib/               同上（Windows 版实现）
└─ docs/
   └─ 付费与取消.md              各档到期日与取消截止日（脱敏样例）
```

## 关于 `module_910.apk`

`_plan_a_lib/modules/module_910.apk` 是 **Play Billing 9.1.0**（Google 专有），仓库**不包含**。
请自备并放到对应目录，或用参数指向自己的文件：

```bash
python _plan_a_lib/multiline_ultra.py --billing-module-source /path/to/module_910.apk --stage inspect
```

缺了会由 `--env` 自检明确报出。

## 原理（简述）

Play 的 `BillingFlowParams.setProductDetailsParamsList()` 接受**多个** `ProductDetailsParams`，
把多个免费试用 offer 一次传进去，Play 会当作一单处理。

免费试用 offer 有**两个 pricing phase**：

```python
phases = row["phases"]
if phases and int(phases[0]["micros"]) == 0:      # 第 0 段是免费期
    months = period_to_months(phases[0]["period"])
    # phases[1] 才是试用结束后的正式价格
```

写成 `len(phases) == 1` 会一个都筛不出来。

脚本只负责「构造参数 + 拉起收银台 + 读屏核对」，**从不点击购买**。

## 已知坑

| 现象 | 原因 | 处理 |
|---|---|---|
| 收银台弹「添加付款方式」 | 免费试用也要求有效支付方式 | 自己在模拟器里绑卡 / PayPal / 兑换代码；脚本不碰付款信息 |
| 拉起返回 0 但页面秒退 | Play 在收银台渲染阶段拒绝 | mac 版用 `--probe` 看状态；15 个月档已知会这样 |
| Play 订阅页是空的 | 通过 Billing 模块层购买，Play 客户端未同步 | 以网页版 `play.google.com/store/account/subscriptions` 为准 |
| `An internal error occurred` | 模拟器网络断了（如把 Clash 的 tun 停了） | 恢复 VPN；mac 版已删除「强停代理 App」逻辑 |
| 同一台机出现多个设备名 | 16384 / 5555 / emulator-5554 全连了 | mac 版「连上一个就停」+ 按 `ro.serialno` 去重 |
| `externally-managed-environment` | Homebrew python 限制 pip | mac 版用项目内 `.venv` |

更多见 [macos/使用说明.md](macos/使用说明.md)。

## 隐私与行为边界

仓库不含任何账号、邮箱、卡号、截图、设备数据库；运行时生成的 `_env.local.*`、
`multiline-ultra-report/` 均已在 `.gitignore` 中。

脚本的行为边界：

- 不收集、不写入任何凭据；遇到「输入您的密码 / 在此设备上记住我的登录信息」会停手并提示你自己输入
- 不点击购买按钮，不代替你确认订单
- 除清空 `http_proxy` 外不修改网络设置，VPN 一律不动

## Roadmap

- [ ] 把 mac 版新增的 `--offers / --offers-all / --only-longest / --allow-15 / --probe / --verify / --plan` 反向移植到 `windows/`
- [ ] 抽出 `core/`（平台无关的扫描、价目、Billing 参数构造），两个平台只留适配层
- [ ] 读屏诊断支持英文界面（`Add payment method` / `Subscribe`）

## License

MIT，见 [LICENSE](LICENSE)。仓库不包含任何 Google 专有文件。
