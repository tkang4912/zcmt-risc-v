# ESP32-P4 Zcmt 运行期函数重排——工作总览（交接文档）

> 本文档是整条工作线的唯一入口。新 session 从这里开始，不用翻旧记忆。
> 最后更新：2026-12-14。

## 一、一句话定位（创新点 G11）

**RISC-V MCU（ESP32-P4）× Zcmt 硬件跳转表（cm.jt/cm.jalt + jvt CSR 0x017）× 运行期函数簇定时重排**——用现成 CPU 硬件特性把 HARM（EuroS&P'22，TrustZone-M，首个 MCU 连续重随机化方案）最贵的软件插桩部分变便宜。查新确认：Zcmt 此前只有体积优化用途（MicroPython PR#19472，-15.45%），无安全/随机化用途；RISC-V MCU 版连续重随机化无人做。

**核心立论 = 开销数量级差**：HARM 平均 25~28%（密集调用程序 2 倍），我们 CoreMark +0.33%、密集调用重排 -0.14%。审稿人若说"HARM 架构移植"，用这个数量级差 + 同板 veneer 对照实验反驳。

## 二、关键实测数字（全部真机，可直接引用）

### 平台
微雪 ESP32-P4-NANO（rev v3.2），COM5（CH343），115200，控制台 GPIO38/37，CPU 400MHz，单核构建（UNICORE=y），ESP-IDF v5.5（G:\esp\esp-idf，工具 G:\esp\idf_tools）。

### 微基准（G:\esp\zcmt_bench，N=100000×3 取最小，cycle CSR 计时，预测器全开=真核口径）
| 配置 | 净周期/次调用 | 说明 |
|---|---|---|
| A0 直接 jal | **6** | 无 Zcmt 基准 |
| A1 jalr 寄存器间接 | 9 | |
| A2 lw+jalr 内存间接 | 11 | |
| B cm.jalt 静态（flash 驻留） | **15** | 裸 Zcmt：+9 周期=22.5ns |
| B' cm.jt | 15 | jt 无速度收益，只剩省 ra 意义 |
| C cm.jalt 搬移后（SRAM） | **13** | SRAM 取指快于 XIP，赚回 2 周期（紧循环口径，见待办④） |

预测器结论：MHCR bit 0x10/0x20/0x1000 全开不锁核，旧"BFE 锁核"结论**作废**。纯调用口径 jalt/direct = 2.0×（预测器关时 1.54×）。

### 定时重排（600ms 周期，密集调用场景）
- 端到端 **-0.13%~-0.14%**（21.356M→21.328M calls/s，2026-12-13 复测 6 遍全一致；12-11 首测 -0.13%）
- 单次搬移 avg 3.57µs / max 4.97µs；全事务（含缓存同步）6688 周期=16.7µs；占墙钟 0.0006%
- verify：抹掉种子函数体后 1000 次调用全落新地址（表项更新可见性 OK）
- 对比按调用次数重排 K=100 → +734%；**时间驱动才是不开销约束的正确设计**，周期由威胁模型决定（攻击窗口：HARM 实测 JIT-ROP ~600ms）

### 双核重随机化（G:\esp\zcmt_bench_dc，方案 A：IPI 停等，2026-12-14 完测）
机制：核 0 搬移前 `esp_ipc_call(1, park_fn)` 把核 1 停在 IPC 任务里；搬移完成后核 1 在 park_fn 内本地做缓存同步（esp_cache_msync M2C I/D + fence.i + jvt 重写）再放行。双核同时 cm.jalt 打同一槽位 32，jvt CSR 与 MHCR **每核一份**，核 1 必须自刷。
| 配置 | core0 | core1 | 说明 |
|---|---|---|---|
| 600ms 周期 | **-0.06%**（两次复测一致） | **-0.01%** | park avg 15.5µs/max 21.4µs；round avg 34µs/max 39.4µs |
| 50ms 高频压力档 | **-0.61%/-0.60%**（复测一致） | **-0.09%** | 6 秒 120 轮，park avg 16.3µs/max 17.5µs；round avg 34.6µs/max 39.3µs |
- 全程零 panic，verify core0/core1 双 OK；round 占墙钟 0.0006%。
- **GRACE-WIPE（宽限擦除，重要发现）**：P4 远端核取指路径上的陈旧表项**无法用 ISA 层手段清除**（I-cache/D-cache 失效、fence.i、jvt CSR 重写、哨兵翻转、核 1 预测器关，逐一试过全无效）。解法：搬移后不立即抹旧缓冲，靠 ping-pong 下一轮覆写自然"杀死"旧地址；陈旧表项永远落在字节相同的有效旧代码上，宽限期=一个重排周期。
- 对比：HARM 双核未做（TrustZone-M 单核方案），此处为零开销额外优势。

### CoreMark（G:\esp\coremark_p4，3 次取中位，波动 ±0.05%）
| 配置 | 分数 | 相对 |
|---|---|---|
| B0 无 Zcmt | 1067.49 | 基准 |
| B1 Zcmt 未随机化（98 调用点全 cm.jalt 化） | 1071.00 | **+0.33%** ≈ 零开销（CRC 全过） |
| B2@600ms | 1072.53 | +0.14% vs B1（簇 17 函数 4864B ping-pong，20µs/轮） |
| B2@100ms / @50ms | 1071.81 / 1071.55 | +0.08% / +0.05% |

B2 比 B1 快的原因：SRAM 执行略快于 flash XIP（与 HARM 在 LPC55 上观察到的 SRAM 红利同机制）。

### BEEBS 6 程序（G:\esp\beebs_p4，2026-12-14 完测，3 遍取中位，rdcycle 计时，重排引擎=逐函数 memcpy+msync+C2M/M2C+CSR 重写）

工程：`wrap_*.c` 按前缀重命名 6 程序符号 → 统一 harness（warmup 采 golden → 定时循环 → verify）；`zpatch_beebs.py` 自动扫 obj、排除内联/auipc/静态函数、替换 call→cm.jalt、生成 jvt_gen.c（42 槽，簇 29 函数 29120B，bufA/B 双缓冲 58KB）。主组件 `-mcmodel=medlow`（medlow 下符号引用全 lui+addi 绝对寻址，函数体搬移安全）。

| 程序 | B0 (ms) | B1 (ms) | B2@600ms | B2@100ms | B2@50ms |
|---|---|---|---|---|---|
| bs | 2669.9 | 3283.3 | 3460.5 | 3432.3 | **3326.7** |
| crc32 | 1701.4 | 1776.1 | **1680.9** | **1681.0** | 1776.5 |
| stringsearch1 | 1740.0 | 1609.3 | **1609.2** | 1706.3 | 1611.5 |
| whetstone | 2036.0 | 2032.4 | 2127.8 | **2032.9** | 2128.6 |
| rijndael | 3497.4 | 3382.3 | 3478.4 | 3480.1 | **3386.9** |
| picojpeg | 1835.1 | 1932.4 | **1837.9** | **1838.6** | 1935.3 |

要点：
- **重排事务本身极便宜**：单轮 9~150µs（max 407µs），50ms 档占墙钟 <0.3%。三遍逐位可复现（±1ms）。
- **B2 vs B0 总开销 0.92~1.30×**：最差 bs 1.25~1.30×（5.2M 次/秒 jalt 调用，交替目标搅动 BTB）；picojpeg 1.00~1.06×（HARM 同程序 2.07×）；rijndael 0.97~1.00×。全部优于 HARM 同程序。
- B1 vs B0（静态 jvt 化，不重排）：bs +23%，crc32/pj +4~5%，ss1 -7.5%、rij -3.3%（负值=cm.jalt 化后代码布局/I-cache 集合冲突改善，非调度噪声——三遍 ±1ms 复现）。
- bs B1 +23% 是纯 jalt 派发税：16.7M 次调用 × ~14 周期。zcmt_bench 密集调用 -0.06% 的场景是同槽连发（BTB 命中满血）；真实程序散布调用点后税显形。

### PinLock 应用（G://esp//pinlock_p4，2026-12-14 完测，3 遍 ±0.05ms 复现，对标 HARM PinLock）

HARM/μRAI 式智能锁：串口收 4 位 PIN，SHA-256 校验（公版实现，非 mbedTLS），1000 PIN 交替（8 错/1 对/1 锁定）全程计时。CPU 端每 PIN 跑 1024 次 SHA-256 放大负载（独立精简 app 太瘦，放大后 13.2s 会话覆盖 226 个 50ms 重排周期）。Zcmt 簇=热校验路径（15 槽，3 重定位函数 1152B，sha256_transform/final/sha256）。

| 相位 | wall_ms | vs B0 | 重排轮次 |
|---|---|---|---|
| B0 基线 | 13225.7 | 基准 | - |
| B1 静态 jvt | 13218.6 | -0.05% | - |
| B2@600ms | 13286.8 | **+0.46%** | 23 轮，avg 15µs max 36µs |
| B2@100ms | 13193.4 | **-0.24%** | 130 轮，avg 14µs |
| B2@50ms | 13195.1 | **-0.23%** | 226 轮，avg 14µs max 17µs |

要点：真实应用场景下重随机化开销 **≈0**（600ms 档 +0.46%，50ms 档反而 -0.23%）；1000 PIN 校验全对（重定位下功能正确）。口径注意：HARM PinLock 是**全固件**随机化（12,584 函数/1,016 调用点），我们只重排热路径（15 槽）——覆盖面不同，论文如实写；全固件版可行（管线自动），留作扩展。
遗留：首发偶发崩溃——**已修复**：jvt_init 缺表区 cache 同步（详见待办 8）；修复后首发+10 轮压力全干净。

### BEEBS 22 程序（G:\esp\beebs_p4，2026-12-15 完测，3 遍取中位，对标 HARM Table 4 全表）

管线升级：zpatch_beebs.py 支持多程序（22 程序 42 簇函数 40KB 双缓冲 80KB、89/224 槽）；补丁后汇编导出 `main/gen_src/*.s` 由 ninja 正式编译（详见坑 22）。B0（.c 直编）与 B1/B2（gen_src 汇编）同一 cflags；**B0/B1 代码布局有差异，bs 这类密集微内核对布局敏感（B1/B0 1.44，昨天布局 1.19），其余程序 B1/B0 0.94~1.15**。

三遍中位 B2/B0 比率（B0 与 B1/B2 见 logs/b22_b0_final.txt、b22_b12_r1/2/3.txt）：

| 程序 | B0 ms | @600 | @100 | @50 | HARM@50ms |
|---|---|---|---|---|---|
| bs* | 2517 | 1.553 | 1.529 | 1.525 | -（自选） |
| crc32* | 1701 | 1.062 | 1.118 | 1.062 | -（自选） |
| stringsearch1* | 1740 | 0.986 | 0.932 | 0.932 | -（自选） |
| whetstone | 2037 | 1.023 | 1.070 | 1.024 | 1.19 |
| rijndael(=nettle-aes) | 3505 | 1.006 | 1.034 | 1.034 | 2.09 |
| picojpeg | 1837 | 1.120 | 1.068 | 1.121 | 2.07 |
| bubblesort | 1997 | 0.942 | 0.989 | 0.941 | 1.02 |
| dijkstra | 1988 | 1.056 | 1.014 | 1.071 | 1.19 |
| edn | 1935 | 1.001 | 1.050 | 1.001 | 1.04 |
| fasta | 2042 | 0.959 | 0.965 | 1.023 | 1.03 |
| fir | 1953 | 1.057 | 1.016 | 1.023 | 1.39 |
| huffbench | 2070 | 0.957 | 1.004 | 0.958 | 1.02 |
| levenshtein | 1934 | 1.016 | 1.016 | 1.066 | 1.09 |
| matmult-int | 1958 | 1.049 | 1.000 | 1.000 | 1.23 |
| qrduino | 2066 | 0.976 | 1.023 | 0.977 | 1.23 |
| sglib-dllist | 1925 | 1.081 | 1.032 | 1.082 | 1.23 |
| sglib-listinsertsort | 2035 | 0.982 | 1.029 | 0.982 | 1.24 |
| sglib-listsort | 1950 | 1.003 | 1.011 | 1.071 | 1.10 |
| sglib-rbtree | 1482 | 1.063 | 1.128 | 1.063 | 1.33 |
| slre | 2060 | 1.103 | 1.103 | 1.150 | 1.90 |
| sqrt | 1994 | 1.105 | 1.057 | 1.105 | 1.26 |
| st | 1961 | 1.098 | 1.050 | 1.050 | 1.29 |
| **几何平均** | | **1.049** | **1.051** | **1.052** | **1.25~1.28** |

*自选程序（不在 HARM 19 表内）。**22 程序无一高于 HARM 同程序**；除 bs（5.2M jalt/s 密集微内核+布局敏感）外全部 ≤1.15。单轮重排 avg 9µs~3ms（与簇切片大小成正比），最大 9.7ms（fir 首轮），占墙钟 <0.6%。全部 verify PASS/GOLD-OK（重定位下功能正确）。

### 与 HARM 对比（原文 Table 3/4，NXP LPC55S69 M33@150MHz）
| | HARM | 我们 |
|---|---|---|
| BEEBS 19 程序平均 | **+25%~28%**（周期 200/100/50ms） | **+4.9%~+5.2%**（600/100/50ms，22 程序几何平均）；19 程序逐个对比全部更低 |
| PinLock（真实应用） | ≈0%（其 Table 4 最平的一行） | **≈0%（-0.24%~+0.46%）**，覆盖面口径见上文 |
| 最坏（nettle-aes/picojpeg，密集调用） | **2.03~2.09×** | rijndael 1.03×、picojpeg 1.12×；最坏 bs 1.53×（自选程序，HARM 未测） |
| CoreMark vs 纯 SRAM | -12.4%（374.7 vs 428.0） | +0.33%（B1 vs B0） |
| 重排动作附加开销 | ≥200ms 时 ≤5.8%；50ms 时 Iperf -19% | 单轮 9µs~3ms（随簇切片），占墙钟 <0.6% |
| 单次重排 | ~18ms 级（调用调整占大头，直接调用占 78% 总开销） | 3.6µs~3ms（簇越大越贵，无调用调整项） |
| 代码膨胀 | 10~16% | 调用点 2B cm.jalt（vs jal 4B / auipc+jalr 8B） |

丑话：平台不同（150MHz vs 400MHz），HARM 有 SRAM 加速红利（428 vs flash 262 = +63%）抵消部分插桩税。**论文必须做同板对照（veneer 版 vs 表驱动版）**，见待办⑤。

## 三、真机坑清单（QEMU 没有、P4 特有，部署/复现必读）

1. **cm.jalt 会改写 ra**（=pc+2），调用前必须保存调用者 ra，否则 ret 自指死循环。
2. **PMP IDRAM 拆分**（CONFIG_ESP_SYSTEM_PMP_IDRAM_SPLIT=y）把 IRAM 设 RX，运行期写代码触发 store fault。已关闭；正式部署需处理此保护。
3. **CLIC mcause 高位**：bit30 MINHV、29:28 MPP、23:16 MPIL，异常号只在低 12 位，比较前 `and 0xfff`。
4. **fence.i 不足以让 I-fetch 看到运行期改的代码**：需 C2M 写回 D-cache + fence.i + M2C|TYPE_INST 显式失效（64B 对齐）。
5. **抹除范围越界**：函数和 trap handler 必须 .p2align 6（64 对齐），wipe 才不会打到邻居。
6. **callee-saved 寄存器**：尾跳板用 s0 必须 save/restore。
7. trap handler 用 mscratch 保存区，setup 存 IDF 原 mscratch，cleanup 恢复。
8. jvt 基址=表地址（标准 spec）；PR#19472 的 -128 是 MicroPython 索引重映射，不需要。
9. **第 9 坑（最重要）**：改写 jvt 表项后 cm.jalt 取到旧表项——fence.i、C2M、代码区 M2C 都不够，必须 **表区 M2C|TYPE_INST 失效 + jvt CSR 重写（同值）** 二者合用。此前"表项更新可见性"并未真正验证过，bench 才暴露。
10. **WDT 真相**：INT WDT 由 FreeRTOS tick hook 喂（int_wdt.c），300ms 上限不可改大；复位根因疑似任务上下文 portSET_INTERRUPT_MASK_FROM_ISR 后 CLIC 阈值恢复不当杀死 tick。受控测量环境处置=UNICORE=y + INT_WDT=n + TASK_WDT=n。遗留疑问：tick 是否真死未单独证实；真实部署须先验证 esp_timer 回调+搬移不破坏 tick。
11. **esp_cache_msync 用于周期重排是灾难**：~1ms/次 + 全缓存失效风暴，CoreMark 实测 -65%。重排副本为逐字节相同代码，D-cache 一致性天然冗余，**最小同步（memcpy + fence.i + jvt CSR 重写）即可**，20µs/轮且 CRC 全过。
12. **GCC14 esp fork 不自动生成 cm.jalt**（实测），需后处理补丁（见下 zpatch.py）。
13. cm.jt 无链接，callee 不能 ret，跳回点必须是 cm.jt 下一条指令（写成跳回 cm.jt 本身=死循环）。
14. 板卡在主机 COM5 直连；VM(192.168.124.104) 无 USB 设备，勿把测试路由到 VM。
15. **裸 mstatus MIE 开关破坏跨核路径（坑 10 双核版）**：bench_jalt 里 `csrci mstatus,8` 会让 esp_ipc_call 永久挂死（跨核 yield/notify 被破坏）。双核阶段全部改用 bench_jalt_ie（无 mstatus 开关的爆发循环版）。
16. **esp_ipc_call 挂死第二根因**：CONFIG_ESP_IPC_USES_CALLERS_PRIORITY=y 时 IPC 回调以调用者优先级执行，被更高优先级任务永久压住 → 必须关。IPC 任务栈默认 1024B 装不下 park_fn 的 msync/printf，需 CONFIG_ESP_IPC_TASK_STACK_SIZE=4096。
17. **P4 远端核取指路径陈旧表项不可清**（见 GRACE-WIPE）：M2C I+D 失效 + fence.i + CSR 重写只对本核有效，另一核 I-fetch 路径的旧表项无 ISA 层清除手段，只能宽限覆写。
18. HP_WDT 复位（rst:0x7）：park_fn 用瞬时翻转标志握手会漏拍；改为消费者清除协议（mover 置 1，park_fn 消费后清 0）。
19. **esp_cache_msync 对齐要求是 64B 不是 32B**（P4 cache line=0x40）：起始地址和长度都必须 64 对齐，否则调用被拒绝，且**报错路径走 ESP_LOG→UART 打印，一次几毫秒**——症状是"单轮重排恒定 12ms"，实际缓存同步根本没执行。日志里 `E (xxx) cache: ... not aligned with cache line size (0x40)B` 即此坑。
20. **-O2 会把内层函数内联/尾调用化，call 没了就没法补丁**：热点函数加 `__attribute__((noinline))`；尾调用（`return f()`）用 volatile 中转变量强制普通调用；纯函数+常量实参会被常量传播整删调用点（noinline 也拦不住，只能接受）。static/inline 函数跨编译单元不可链接，进簇必须去 static。
21. **重排必须逐函数 msync 合并为整窗一次**：29KB×14 次 msync 慢；且 medlow 模式是函数体可搬移的前提（medany 的 auipc PC 相对寻址搬移即坏）。jvt 预测器每核一份：BEEBS/真实程序要先 `csrw 0x7c1, mhcr|0x1030`（RS|BFE|BTB，zcmt_bench 验证值），否则散布调用点每次 cm.jalt 罚 ~14 周期（bs 实测 +23%）。
22. **补丁器直写 obj 会被 ninja 冲掉**：ninja 检测到 obj 被外部修改（mtime ≠ .ninja_log 记录）→ 从 .c 重编覆盖，cm.jalt 全丢（6 程序版侥幸存活、22 程序版翻车，ELF 里 jalt=0 才暴露）。正路=补丁器把补丁后 .s 导出到 `main/gen_src/`，CMakeLists 按 gen_src 非空自动切换（build#1 .c / build#2 .s + BEEBS_WITH_ZCMT）。配套坑：a) static/编译器拆分符号（.part.0/.constprop.0）是 local，不能跨 TU 引用——簇只收 global，local 的用同文件蹦床 `zsl_<file>_<sym>: tail <sym>`（全局）做 jvt 表项；b) 带点符号名用 `__asm__("原名")` 别名；c) libc 符号（rand/printf/memset…）不重声明、引标准头；d) 全局变量撞名（Seed/array/InitSeed…2013 年代码通病）wrap 里 #define 前缀；e) fir 这类"结果无人用"的 benchmark 被 GCC 整个 DCE（benchmark() 13 周期 = 空壳），输出改 volatile + 返回读值；f) esp_cache_msync 标志是 BIT 常量，生成文件里 extern 声明+手写宏避免 esp_cache.h 连带 stdio 冲突；g) jvt 只 224 槽（32..255），22 程序用 89 槽还有余量，更多程序注意溢出（脚本有 assert）。
23. **CMakeLists 的 if() 里不能调 set_source_files_properties**（"command is not scriptable"）——先在 if 里 set 变量，register 之后再条件调用。file(GLOB) 在 configure 时求值，生成 gen_src 后必须真正 reconfigure（idf.py reconfigure）才生效。

## 四、安全架构共识（已讨论定稿，实验未做）

- **表不降级**：jvt 表写权限、重排逻辑、CSR 全留 M 态。
- **应用代码关进 U 态**：可正常 cm.jalt 调用（仅执行），读不出表内容（无 R）、写不了表（无 W）、改不了基址（jvt CSR 为 M 态专属，U 态写触发异常）。
- 机制=PMP 非 LOCKED 规则（M 态不受限 / U 态 X-only）——正是"重排代码要写表、威胁面代码不能读表"跨态场景的设计用途。
- 残余风险（论文如实讨论）：U 态可逐槽探测（主动试探成本高 + 600ms 重排使旧信息作废=方案立足点）；**flash 原始函数体不可抹 = 残余地址面**，HARM 同样存在（其原件也在 flash，靠 TrustZone 管入口）。可选补法：开机后改写 flash 原件为垃圾指令 / 解除映射 / 收窄威胁模型。
- jvt 表 XoM 潜力：Zcmt 两次隐式取指均需执行权限（ISA 规范背书），理论可 X-only，P4 上未验证。

## 五、安全口径 TODO（论文如实写，勿吹）

1. 旧缓冲抹零后未做行级 cache 失效（同代码副本使陈旧 I-cache 执行无功能影响，严格安全口径须补）。
2. flash 原始函数体不可抹（内存映射只读）= 残余地址面。
3. ~~单核验证~~；双核版已实测（2026-12-14，IPI 停等 + 宽限擦除，600ms -0.06%/-0.01%，50ms -0.61%/-0.09%，零崩溃）。遗留：核 1 在 park 窗口内整核暂停（几十 µs），正式部署需评估对实时任务的暂停可见性。
4. U 态 + PMP 仅执行链路未实现验证（ESP-IDF 默认不开 U 态，需手写 PMP CSR）。
5. 攻击实验未做：HARM 式"植入漏洞实测攻击窗口"是投稿的分水岭，纯性能数字不够。

## 六、待办清单（按优先级）

1. ~~BEEBS 6 程序~~ **已完成**（2026-12-14：6 程序三相位实测，见第二节 BEEBS 小节；坑 19-21）。遗留：whetstone/crc32/pj 的 B2 与 B1 存在 ±5% 系统性涨落（三遍 ±1ms 确定性复现，疑似 bufA/B 布局与 I-cache 集合冲突，机理未查清）；bs 的 jalt 派发税 14 周期/次可在论文中与 zcmt_bench 密集场景对照讨论。
2. **同板 veneer 对照**（HARM 式软件插桩版 vs 表驱动版，P4 上跑）——反驳"架构移植"的铁证。
3. **攻击实验**：植入 ROP gadget/泄漏漏洞，实测重排前后攻击窗口（对标 HARM ~600ms）。
4. **SRAM 红利核实**：紧循环量得 cm.jalt 13 vs 15 周期，但端到端 600ms 相位未兑现（实测 -0.13% 而非理论 +11%）——需设计实验分辨"真实收益"还是"紧循环测量假象"。查实是额外卖点，查不实就不写。
5. U 态 + PMP 仅执行实验（设计共识见第四节，被暂停中）。
6. Guru Meditation 转储定位（MCAUSE=0xdeadc0de，每遍同位置出现，不影响结果）。
7. mini bench 五项测试的 cache 同步描述补注记（最小同步认知修正，见坑 11）。
8. ~~双核版~~ **已完成**（2026-12-14：方案 A IPI 停等 + GRACE-WIPE，见第二节双核小节）；能耗评估（HARM 用电流采样，BEEBS/CoreMark/PinLock）仍待做。
8. ~~PinLock 首发崩溃~~ **已修复加固（2026-12-14 晚）**：根因锁定为 jvt_init() 写 jvt 表后未做 cache 同步（BEEBS/双核版坑 9 配方漏套用）——表项写进 D-cache 就直接 csrw，若 cm.jalt 取表项不走同一 cache 视图，冷启动首跳会拿到垃圾目标。修复：jvt_init 增加表区 C2M + M2C|TYPE_INST 同步后再 fence.i/CSR（pinlock 与 beebs 生成器同步修）。另查明 -march 无 zcmt（全固件只有手工补丁的 32 个调用点用 cm.jalt），排除 switch 表假说。修复后首发全会话 + 10 轮 RTS 压力全干净，数据与修复前 ±0.3ms 一致。观测加固：主机脚本现在校验 ESP-ROM 横幅，可区分真崩溃与陈旧输出（原始 2 次崩溃缺异常类型数据，也可能是复位未生效的陈旧输出）。
9. 256 项表外函数处理 / 32 槽 cm.jt 返回桩聚类复用（返回跳板复用 jvt 表方案：call 点重写 ra←返回桩地址，ret→cm.jt 槽→真实返回点，零新增硬件；32 槽够不够=原型第一验证项）。

## 七、环境与命令

### 构建三部曲（coremark_p4；zcmt_bench 直接 idf.py build 即可）
```
cmd /c "set MSYSTEM=&& set IDF_TOOLS_PATH=G:\esp\idf_tools&& call G:\esp\esp-idf\export.bat >nul 2>&1&& cd /d G:\esp\coremark_p4&& idf.py build"
python main/zpatch.py        # 在工程目录下，补丁管线
# 再跑一次 idf.py build      # jvt_gen.c/重定位表进固件
```

### beebs_p4 构建三部曲（管线=build#1 → zpatch_beebs.py → build#2）
```
# build#1：CMakeLists 里 BEEBS_WITH_ZCMT 注释态（无 rr_beebs/jvt_gen 也可先建）
idf.py build                # 生成未补丁 obj
python main/zpatch_beebs.py # 扫 obj→改 .s→call 换 cm.jalt→回写 obj→生成 jvt_gen.c
# build#2：把 define 改为 set_source_files_properties(app_main.c ...)（只给 app_main，
#   整组件加 define 会触发全量重编译冲掉补丁），再 idf.py build
```
注意：改了 beebs 源码（noinline/volatile/去 static）必须从头走 build#1 重测 B0。

### zcmt_bench_dc / beebs_p4 构建（WorkBuddy 工具沙箱禁 cmd.exe，用 PowerShell 原生环境变量，pyenv 的 python 会抢 PATH 必须用 IDF 自带 python）
```
$env:IDF_PATH="G:\esp\esp-idf"; $env:IDF_TOOLS_PATH="G:\esp\idf_tools"
$env:PATH="G:\esp\idf_tools\tools\riscv32-esp-elf\esp-14.4.0_20261030\riscv32-esp-elf\bin;G:\esp\idf_tools\tools\cmake\3.30.2\bin;G:\esp\idf_tools\tools\ninja\1.12.1;C:\Windows\System32;$env:PATH"
& G:\esp\idf_tools\python_env\idf5.5_py3.13_env\Scripts\python.exe G:\esp\esp-idf\tools\idf.py -p COM5 build|flash
```

### 烧录 + 串口抓取（不进交互 monitor）
```
idf.py -p COM5 flash
scripts/capture_serial.py    # pyserial 115200，RTS 复位后抓 150s 存档
```
抓取用 IDF 自带 python：`G:\esp\idf_tools\python_env\idf5.5_py3.13_env\Scripts\python.exe`

### sdkconfig 关键项（两工程一致）
UNICORE=y、CONFIG_ESP_INT_WDT=n、TASK_WDT=n（coremark_p4 另有 TASK 栈 8192）、PMP IDRAM_SPLIT 关。

## 八、文件地图

### 工程（都在 G:\esp\）
- `zcmt_test\` — 第一个真机验证工程（五项 ALL PASS：CSR 读写/cm.jt/cm.jalt/运行期搬移/攻击拦截）
- `zcmt_bench\` — 密集调用微基准（bench_hw.S + bench_main.c；build\hello_world.bin 就是它的产物）
- `coremark_p4\` — CoreMark 移植 + 补丁管线（main/zpatch.py：compile_commands 取参数→gcc -S→`call <sym>` 替换为 `.2byte 0xa082|((slot-32)<<2)`+3×c.nop→回写 obj→objdump -t 收尺寸→生成 jvt_gen.c + rr_cluster 表；main/jvt_gen.c 表+双缓冲；main/rr_reloc.c ping-pong 重排；RELOC_EXCLUDE 含函数指针函数/libc/libgcc/rr_tick 自身）
- `bench_src\coremark` + `beebs\` — 已克隆的源码（待办①用）
- `pinlock_p4` — PinLock 应用工程（待办①延伸）
- `zcmt_bench_dc\` — 双核重随机化 bench（bench_hw.S 含 bench_jalt_ie；bench_main.c 双核 demo；sdkconfig：UNICORE=n、IPC_CALLERS_PRIORITY=n、IPC 栈 4096、WDT 全关）

### 本文件夹
- `Zcmt_工作总览.md` — 本文档
- `Zcmt_P4_CoreMark_BEEBS_测试方案.md` — 完整测试方案（含第八节结果表格）
- `logs\bench_predon.txt` — 预测器分项使能实验串口存档
- `logs\bench_dense_600ms.txt` — 密集调用 600ms 重排复测串口存档（6 遍）
- `logs\dc_50ms_run1.txt` / `dc_50ms_run2.txt` — 双核 50ms 压力档存档（两次复测）
- `logs\b22_b0_final.txt` / `b22_b12_r1/2/3.txt` — BEEBS 22 程序 B0/B1/B2 正式数据（3 遍中位）
- `logs\pinlock_b0.txt` / `pinlock_run1/4/5.txt` — PinLock B0/B1/B2 正式数据（3 遍 ±0.05ms）
- `scripts\pinlock_test.py` — PinLock 主机脚本（逐相位喂 1000 PIN）
- `logs\beebs_b0_final4.txt` — B0 最终基线（medlow+noinline 源码）
- `logs\beebs_b12_run3/4/5.txt` — B1/B2 三相位正式数据（3 遍，±1ms 复现）
- `logs\beebs_rr_diag2.txt` — 坑 19 定位存档（msync 64B 对齐报错→UART 日志耗时）
- `scripts\capture_serial.py` — 串口抓取脚本（150s，RTS 复位）
- `scripts\capture_bench.py` — 参数化串口抓取（秒数可调，双核 bench 用）
- `memory_ref\` — 原始工作日志摘录（12-08/11/13 中 Zcmt 相关段落）

### 旧项目（fr_layout，创新点检索主线，勿混淆）
- external_papers.csv（60 行）、gaps.csv（G11 评级"中高→高(实证升级)"）、论文创新点笛卡尔积分析.xlsx（351 公式）、开题报告副本（N12 Linux pkey 主线，Zcmt 以"机制原语预验证"口径融入第 8 节）
- fr_paper\ 105 篇 PDF；HARM 原文 = `RT30_HARM防_TrustZone-M微控制器连续函数重随机化_首个MCU方案_EuroSP2022_Shi_Guan_UGA.pdf`（文本已提取：fr_layout\.workbuddy\tmp\harm_pdf\harm.md）

## 九、下一步建议路线

投稿定位：机制已领先（开销数量级差），缺"证明能打"的评估。天花板 CCF-B 附近（TIFS/TDSC/TMC 需完整安全评估），保底中科院 2-3 区 SCI / CCF-B 刊（JSA/TECS）。优先级：BEEBS 补全 → 同板 veneer 对照 → 攻击实验 → flash 残余面补法（三选一：开机改写原件/解除映射/收窄威胁模型）→ U 态 PMP → 能耗。
