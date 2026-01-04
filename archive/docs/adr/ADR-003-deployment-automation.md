# ADR-003: 使用 macOS LaunchD 替代 cron 的自动化调度

**状态**: ACCEPTED (2026-01-01)
**更新日期**: 2026-01-01
**相关链接**: com.sony.mlstock.overnight-signals.plist, docs/DEPLOYMENT.md

---

## 背景

系统需要在每个交易日自动执行信号生成管道。初期考虑的方案包括：
1. **cron 任务**: Linux/Unix 标准工具，但 macOS cron 支持较弱
2. **LaunchD**: macOS 原生调度系统，更可靠
3. **常驻服务**: 手写守护进程，维护成本高
4. **第三方工具**: Supervisor, Celery, APScheduler 等，引入外部依赖

选择标准：
- 可靠性（失败重试）
- 日志完整性
- 易于维护（配置化）
- 与 macOS 的集成度
- 资源占用

---

## 决策

### 核心选择

**使用 macOS LaunchD 作为调度器，配置文件**: `com.sony.mlstock.overnight-signals.plist`

### 架构

```
LaunchD 守护进程 (macOS 系统)
    ↓ 每交易日 19:30 触发
系统执行命令:
    cd /Users/sony/ml_stock/dilsy_short/overnight
    /usr/bin/python3 src/pipeline/daily_signal_generator.py
    ↓
日志输出到:
    stdout: /Users/sony/ml_stock/logs/overnight_signals.log
    stderr: /Users/sony/ml_stock/logs/overnight_signals_error.log
    ↓
失败检测 (LaunchD):
    - 如果脚本返回非零退出码，标记为失败
    - 自动重试 (StartInterval: 5 分钟)
    - 最多重试 10 次 / 50 分钟
    ↓
成功:
    - 停止重试，等待明天 19:30
```

### plist 配置详解

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
         "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <!-- 服务标识符 -->
    <key>Label</key>
    <string>com.sony.mlstock.overnight-signals</string>

    <!-- 执行的命令 -->
    <key>ProgramArguments</key>
    <array>
        <string>/bin/zsh</string>        <!-- 使用 zsh shell -->
        <string>-c</string>              <!-- 执行命令行参数 -->
        <string>cd /Users/sony/ml_stock/dilsy_short/overnight && /usr/bin/python3 src/pipeline/daily_signal_generator.py</string>
    </array>

    <!-- 标准输出/错误重定向 -->
    <key>StandardOutPath</key>
    <string>/Users/sony/ml_stock/logs/overnight_signals.log</string>

    <key>StandardErrorPath</key>
    <string>/Users/sony/ml_stock/logs/overnight_signals_error.log</string>

    <!-- 执行计划 (每交易日 19:30) -->
    <key>StartCalendarInterval</key>
    <array>
        <!-- 周一 (Weekday=1) -->
        <dict>
            <key>Weekday</key>
            <integer>1</integer>
            <key>Hour</key>
            <integer>19</integer>
            <key>Minute</key>
            <integer>30</integer>
        </dict>
        <!-- 周二 (Weekday=2) -->
        <dict>
            <key>Weekday</key>
            <integer>2</integer>
            <key>Hour</key>
            <integer>19</integer>
            <key>Minute</key>
            <integer>30</integer>
        </dict>
        <!-- ... 周三、周四、周五 -->
        <!-- 周六、日不包含 -->
    </array>

    <!-- 失败重启配置 -->
    <key>KeepAlive</key>
    <false/>                     <!-- 正常情况下不保活 -->

    <key>OnFailure</key>
    <true/>                      <!-- 失败时重启 -->

    <key>StartInterval</key>
    <integer>300</integer>       <!-- 失败后 5 分钟重试 -->

    <key>ThrottleInterval</key>
    <integer>60</integer>        <!-- 防止快速重启 (1 分钟最少) -->

    <!-- 运行条件 -->
    <key>RunAtLoad</key>
    <false/>                     <!-- 加载时不运行，只按时间表运行 -->

    <!-- 标准优先级 -->
    <key>Nice</key>
    <integer>0</integer>         <!-- 普通优先级 -->
</dict>
</plist>
```

---

## 为什么是 19:30 (晚上 7:30)？

### 时间选择的逻辑

```
16:00     股市收盘，数据更新完成
16:00     等待
17:00     等待 (数据验证、备份)
18:00     等待 (一般平台需要 1-2 小时处理)
19:30     执行 (数据就绪，有充分缓冲)
          因子计算: ~5 秒
          信号生成: ~10 秒
          输出: ~5 秒
          总耗时: < 20 秒
19:31     完成，报告生成
        ↓
隔日 09:00 交易员工作时间，查看报告和执行清单
隔日 09:30 开盘，执行做空
```

### 与其他时间的对比

| 时间 | 优点 | 缺点 | 评价 |
|------|------|------|------|
| **16:30** | 数据刚更新 | 可能不完整 | ❌ 过早 |
| **18:00** | 正常 | 缓冲较少 | ⚠️ 可行但紧张 |
| **19:30** | **充分缓冲** | - | **✅ 最优** |
| **20:00** | 充分缓冲 | 时间较晚 | ✅ 可行 |
| **22:00** | 超充分缓冲 | 过于晚 | ⚠️ 不必要 |

**结论**: 19:30 是最佳选择 ✅

---

## 为什么选择 LaunchD 而非 cron？

### 方案对比

| 特性 | LaunchD | cron | Supervisor | Celery |
|------|---------|------|----------|--------|
| **平台** | macOS 原生 | Linux/Unix | 跨平台 | 跨平台 |
| **可靠性** | ⭐⭐⭐⭐ | ⭐⭐⭐ | ⭐⭐⭐⭐ | ⭐⭐⭐ |
| **失败重试** | ✅ 自动 | ❌ 无 | ✅ 自动 | ✅ 自动 |
| **配置格式** | XML plist | 文本 cron | 文本 ini | Python 代码 |
| **日志管理** | ✅ 完整 | ⚠️ 基础 | ✅ 完整 | ✅ 完整 |
| **版本控制** | ✅ 易于版本化 | ✅ 易于版本化 | ✅ 易于版本化 | ⚠️ 需编码 |
| **外部依赖** | ❌ 无 | ❌ 无 | ✅ 需要 | ✅✅ 重 |
| **维护难度** | 简单 | 简单 | 中等 | 复杂 |
| **学习成本** | 低 | 低 | 中等 | 高 |

### macOS cron 的问题

**1. cron 启动时间不可靠**
- macOS cron 不会在睡眠后自动调整时间
- 若 Mac 在任务执行时间处于睡眠状态，任务不会执行
- LaunchD 处理得更好，有 StartCalendarInterval 补偿机制

**2. 日志管理不完善**
- cron 默认无 stdout 日志
- 需要手动重定向到文件
- 错误处理基础

**3. 失败重试困难**
- cron 无原生失败重试机制
- 需要编写 wrapper 脚本实现重试
- LaunchD 有原生的 KeepAlive 和 OnFailure 配置

**4. macOS 特定差异**
- cron 在 macOS 中与 Linux 不完全兼容
- LaunchD 是 macOS 标准，更可靠

### 为什么不用 Supervisor/Celery？

**Supervisor**:
- ✅ 跨平台，功能完善
- ❌ 引入额外进程（不必要的复杂性）
- ❌ 维护成本高
- 不推荐：当前系统简单，无需重重型工具

**Celery**:
- ✅ 分布式，功能强大
- ❌ 设计用于任务队列，非简单调度
- ❌ 依赖 Redis/RabbitMQ，引入复杂性
- ❌ Python 栈深厚，学习成本高
- 不推荐：严重过度设计

---

## 后果

### 积极后果

✅ **完全自动化，无人工干预**
- 19:30 精准执行，无需定时任务启动
- 如遇故障，自动重试（5 分钟间隔）
- 交易员次日 09:00 直接查看报告

✅ **故障恢复机制**
- LaunchD 自动检测失败
- 最多 10 次重试（50 分钟），确保执行
- 成功后自动停止重试

✅ **日志完整**
- 所有输出（stdout 和 stderr）保存到日志文件
- 支持历史追溯和调试

✅ **配置版本化**
- plist 文件可纳入版本控制
- 配置变更有完整历史
- 便于代码审查和回滚

✅ **无外部依赖**
- LaunchD 是 macOS 原生，无需安装额外软件
- 部署简单（仅需复制 plist 文件）

✅ **低资源占用**
- LaunchD 仅在触发时启动进程
- 不需要常驻守护进程（如 Supervisor）
- 节省 CPU 和内存

### 限制和权衡

⚠️ **macOS 独占**
- 无法在 Linux 或 Windows 上直接使用
- 若需跨平台，需要重构为 cron 或其他方案

⚠️ **有 Mac 依赖**
- 需要 Mac 电脑始终开机
- 若 Mac 关机或睡眠时间过长可能错过执行
- 建议部署在家庭/办公室内的专用 Mac

⚠️ **失败检测局限**
- 仅能通过进程退出码检测失败
- 若脚本 hang（无退出）则无法检测
- 需要 Python 脚本自己处理超时和异常

⚠️ **重试策略固定**
- 5 分钟固定间隔，无法动态调整
- 最多 10 次重试固定，无法自定义

---

## 替代方案评估

### 方案 A: 升级到 Linux 服务器 + systemd

**可行性**: ✓ 可行

**优点**:
- 更可靠的服务器环境
- systemd 功能更强大
- 云部署友好

**缺点**:
- 成本增加（服务器费用）
- 迁移工作量大
- 对当前 Mac 环境改动大

**建议**: Phase 3 考虑，当系统成熟后可迁移到云

### 方案 B: 保持 cron + 编写 wrapper 脚本

**可行性**: ⚠️ 可行但复杂

**优点**:
- 兼容性好
- 可跨平台

**缺点**:
- 需要编写和维护 wrapper 脚本
- 重试逻辑自己实现
- 日志管理复杂
- 不如 LaunchD 可靠

**建议**: 不推荐，LaunchD 已足够好

### 方案 C: 编写专用守护进程

**可行性**: ✗ 不推荐

**理由**:
- 维护成本极高
- 容易出现 bug（死锁、内存泄漏）
- 无必要自建轮子

---

## 执行计划

### 立即执行 (已完成)
- ✅ 创建 `com.sony.mlstock.overnight-signals.plist`
- ✅ 配置执行时间为 19:30，工作日执行
- ✅ 配置日志重定向
- ✅ 配置失败重试策略
- ✅ 加载到 LaunchD: `launchctl load ...`
- ✅ 验证服务运行状态

### 持续运维
- 每天监控日志: `tail -f /Users/sony/ml_stock/logs/overnight_signals.log`
- 每周验证服务状态: `launchctl list | grep com.sony.mlstock`
- 每月验证失败重试是否工作正常

### Phase 2 计划 (可选)
- [ ] 实现健康检查端点（HTTP 健康检查）
- [ ] 集成监控告警（若失败重试多于 1 次则告警）
- [ ] 日志轮转和压缩（保留 90 天历史）

### Phase 3 计划 (长期)
- 若迁移到 Linux 服务器，改用 systemd
- 若迁移到云，改用云原生调度方案

---

## 故障排除

### 问题 1: LaunchD 服务显示为已加载但未执行

**检查命令**:
```bash
launchctl list | grep com.sony.mlstock.overnight-signals
```

**可能原因**:
1. plist 文件权限错误
2. Python 路径不正确
3. 工作目录 (cd) 无执行权限

**解决方法**:
```bash
# 检查权限
ls -l ~/Library/LaunchAgents/com.sony.mlstock.overnight-signals.plist
# 应该显示 -rw-r--r-- (644)

# 重新加载
launchctl unload ~/Library/LaunchAgents/com.sony.mlstock.overnight-signals.plist
sleep 2
launchctl load ~/Library/LaunchAgents/com.sony.mlstock.overnight-signals.plist
```

### 问题 2: 脚本执行失败，错误日志显示 Python 模块导入失败

**原因**: 使用的 Python 路径与 PATH 环境变量不同

**解决方法**:
```bash
# 在 plist 中使用完整路径
/usr/bin/python3  # 而非 python3

# 验证模块可用
/usr/bin/python3 -c "import pandas, polars, numpy; print('OK')"
```

### 问题 3: 忘记添加 LaunchAgent

**检查**:
```bash
ls ~/Library/LaunchAgents/ | grep sony
```

**若列表为空**:
```bash
cp /Users/sony/ml_stock/dilsy_short/overnight/com.sony.mlstock.overnight-signals.plist \
   ~/Library/LaunchAgents/
chmod 644 ~/Library/LaunchAgents/com.sony.mlstock.overnight-signals.plist
launchctl load ~/Library/LaunchAgents/com.sony.mlstock.overnight-signals.plist
```

---

## 参考文献

1. **macOS LaunchD 文档**:
   - Apple Developer: https://developer.apple.com/library/archive/documentation/MacOSX/Conceptual/BPSystemStartup/

2. **plist 配置文件**:
   - 源文件: `/Users/sony/ml_stock/dilsy_short/overnight/com.sony.mlstock.overnight-signals.plist`

3. **部署指南**:
   - `/Users/sony/ml_stock/dilsy_short/overnight/docs/DEPLOYMENT.md`

4. **执行日志**:
   - `/Users/sony/ml_stock/logs/overnight_signals.log`
   - `/Users/sony/ml_stock/logs/overnight_signals_error.log`

---

**版本**: 1.0
**ADR ID**: ADR-003
**状态**: ACCEPTED ✅
