# Google AI Pro 试用档扫描 / 叠加工具 · macOS 版

在 **已 root 的 Android 模拟器**上，通过 Frida 注入 Google One 进程调用 Play BillingClient，
读出账号上所有 Google AI Pro 免费试用档（含普通页面看不到的隐藏 offer），可以只查询，
也可以一次把多档塞进同一个 Play 收银台。

> 只在自己的账号、自己的模拟器、自己的付款方式上用。
> 免费档到期会转成正式订阅，**记得按时取消**，怎么算、什么时候取消见 [docs/付费与取消.md](docs/付费与取消.md)。

原版是 Windows（`.bat` + `adb.exe`）。这份是 macOS 迁移版，并在真机（MuMu Pro for Mac + Android 12）
上逐项修过：路径、venv、frida 版本、设备去重、VPN 误杀、读屏诊断等。

---

## 功能

| 能力 | 说明 |
|---|---|
| 环境自检 / 自动修复 | Python、frida 16.5.9、adb、模拟器、root、Play 商店、Google One、计费模块 |
| 扫描试用档 | 直读 `ProductDetails` 的 offer token，按时长排序，自动剔除 15 个月档 |
| 价目表 | 每份试用到期后按什么价格、什么周期扣（非 0 元档不会被误选） |
| 拉起收银台 | 多档叠加，或只开最长一份；**脚本永不点购买** |
| 拉起后读屏诊断 | 自动分辨：绑卡页 / 密码页 / 首屏「即将扣款」/ 最终确认页 / Play 订阅页 |
| 订阅回查 | 读 Play `library.db` 确认是否真的订上 |
| 会员方案只读 | 读 Google One「会员方案」页：试用期、之后价格、生效日期 |

## 快速开始

```bash
git clone https://github.com/<your-name>/google-ai-pro-trial-macos.git
cd google-ai-pro-trial-macos

# 0) 计费模块（见下）
mkdir -p _plan_a_lib/modules
cp /path/to/your/module_910.apk _plan_a_lib/modules/

# 1) 建 .venv + 装 frida 16.5.9 + 找 adb + 连模拟器
./一键安装环境.command

# 2) 复核
./00_环境自检与修复.command

# 3) 只看
./只扫描_不开单.command
```

### 关于 `_plan_a_lib/modules/module_910.apk`

这个文件是 **Play Billing 9.1.0**（Google 版权），仓库里**不包含**。
脚本要求它在 `_plan_a_lib/modules/module_910.apk`，请自行准备（从自己的环境里提取/构建对应版本的计费库），
或用 `--billing-module-source` 指向你自己的 APK（`multiline_ultra.py` 支持该参数）。

没有它时，`--env` 自检会明确报 `缺少 _plan_a_lib/modules/module_910.apk`。

## 命令

```bash
P=./.venv/bin/python

$P pro_trials.py --env --fix      # 环境自检 + 自动修复
$P pro_trials.py --list-devices   # 看设备与账号
$P pro_trials.py --scan           # 只扫描，不拉起收银台
$P pro_trials.py --offers         # 价目表：每份到期后怎么收费
$P pro_trials.py --offers-all     # 每个商品下的全部 offer（能看出按商品去重丢了哪些）
$P pro_trials.py                  # 全部可用档 → 拉起叠加收银台
$P pro_trials.py --only-longest   # 只开最长的一份（少几个扣款点）
$P pro_trials.py --allow-15       # 把 15 个月档也纳入候选
$P pro_trials.py --skus a,b       # 只查/只开指定 SKU
$P pro_trials.py --probe          # 只读屏看当前收银台状态（不碰 frida）
$P pro_trials.py --verify         # 读 Play library.db 回查订阅
$P pro_trials.py --plan           # 读 Google One 会员方案页
$P pro_trials.py --serial 127.0.0.1:16384
```

## 目录结构

```
google-ai-pro-trial-macos/
  一键安装环境.command         .venv + frida + adb + 连模拟器 + 自检
  00_环境自检与修复.command     pro_trials.py --env --fix
  只扫描_不开单.command         pro_trials.py --scan
  开通Pro试用叠加.command       主流程（含 caffeinate 防睡眠）
  _common.sh                   Finder 启动补 PATH / 找 python / pause
  pro_trials.py                核心：自检、扫描、价目、拉起、读屏、回查
  setup_env.py                 .venv、frida、adb、设备连接
  requirements.txt             frida==16.5.9
  _plan_a_lib/
    multiline_ultra.py         Frida 桥接 + BillingFlowParams 构造
    plan_a_device.py           adb / root / frida-server / 网络
    plan_a_envcheck.py         独立环境自检
    modules/                   计费模块放这里（不入库）
  docs/
    使用说明.md                 完整说明：流程、差异、坑
    付费与取消.md               每份试用的到期日与取消截止日
```

## 原理（简述）

Play 的 `BillingFlowParams.setProductDetailsParamsList()` 接受**多个** `ProductDetailsParams`，
把多个免费试用 offer 一次性传进去，Play 会当作一单处理。

免费试用 offer 有**两个 pricing phase**：

```python
phases = row["phases"]
if phases and int(phases[0]["micros"]) == 0:   # 第 0 段是免费期
    months = period_to_months(phases[0]["period"])
    # phases[1] 才是试用结束后的正式价格
```

写成 `len(phases) == 1` 会一个都筛不出来。

脚本只负责「构造参数 + 拉起收银台 + 读屏核对」，**从不点击购买**。

## 已知坑（都是实测踩出来的）

| 现象 | 原因 | 处理 |
|---|---|---|
| 收银台弹「添加付款方式」 | 免费试用也要求有效支付方式 | 自己在模拟器里绑卡/PayPal/兑换代码，脚本不碰付款信息 |
| 拉起返回 0 但页面秒退 | Play 在收银台渲染阶段拒绝 | 看 `--probe` 状态；15 个月档已知会这样 |
| Play 订阅页是空的 | 通过 Billing 模块层购买，Play 客户端未同步 | 以网页版 `play.google.com/store/account/subscriptions` 为准 |
| 查询报 `An internal error occurred` | 模拟器网络断了（例如把 Clash 的 tun 停了） | 恢复 VPN；本版已删除「强停代理 App」的逻辑 |
| 多台同一设备别名 | 把 16384/5555/emulator-5554 全连了 | 本版「连上一个就停」+ 按 `ro.serialno` 去重 |
| `externally-managed-environment` | Homebrew python 限制 pip | 用项目里的 `.venv` |
| 成交瞬间「未连接到互联网」 | 那 15 秒断网，订单作废 | `caffeinate` 已开；别锁屏、别切网 |

## 隐私

仓库里不含任何账号、邮箱、卡号、截图、设备数据库。
运行时会生成 `_env.local.sh`（记本机 adb 路径）和 `multiline-ultra-report/`（订阅回查缓存），
两者都在 `.gitignore` 里，不会被提交。

脚本的行为边界：

- 不收集、不写入任何凭据；遇到「输入您的密码 / 在此设备上记住我的登录信息」会停手并提示你自己输入
- 不点击购买按钮，不代替你确认订单
- 不修改 `http_proxy` 以外的东西（VPN 一律不动）

## License

MIT，见 [LICENSE](LICENSE)。
仓库内不包含任何 Google 专有文件；`module_910.apk` 需自备。
