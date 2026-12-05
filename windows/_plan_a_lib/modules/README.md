# modules/

把 **Play Billing 9.1.0** 的模块 APK 放这里，文件名必须是：

```
_plan_a_lib/modules/module_910.apk
```

## 为什么仓库里没有这个文件

它是 Google 的专有组件，版权不属于本项目，所以不入库（`.gitignore` 已排除 `*.apk`）。

## 怎么准备

任选一种：

1. 从你自己的环境里提取对应版本的计费库，重命名为 `module_910.apk` 放到本目录
2. 用参数直接指向你自己的文件：

   ```bash
   ./.venv/bin/python _plan_a_lib/multiline_ultra.py \
       --billing-module-source /path/to/your/module_910.apk --stage inspect
   ```

## 缺了会怎样

```
== 计费模块 ==
   [X]  缺少 _plan_a_lib/modules/module_910.apk
   ... 这个文件是必须的（Billing 9.1.0），整个文件夹要完整拷贝
```

`--env` 自检会直接报这一项，扫描/拉起也不会继续。
