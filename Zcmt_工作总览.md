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

### 与 HARM 对比（原文 Table 3/4，NXP LPC55S69 M33@150MHz）
| | HARM | 我们 |
|---|---|---|
| BEEBS 19 程序平均 | **+25%~28%**（周期 200/100/50ms） | 未测（待办①） |
| 最坏（nettle-aes/picojpeg，密集调用） | **2.03~2.09×** | -0.14%（密集调用+600ms 重排） |
| CoreMark vs 纯 SRAM | -12.4%（374.7 vs 428.0） | +0.33%（B1 vs B0） |
| 重排动作附加开销 | ≥200ms 时 ≤5.8%；50ms 时 Iperf -19% | 20µs/轮，0.0006% |
| 单次重排 | ~18ms 级（调用调整占大头，直接调用占 78% 总开销） | 3.6~20µs |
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

1. **BEEBS 6 程序**走 zpatch 同管线（nettle-aes、picojpeg 优先=HARM 最痛处，加 whetstone/crc32/stringsearch/bsearch）；源码已克隆 G:\esp\bench_src\beebs。
2. **同板 veneer 对照**（HARM 式软件插桩版 vs 表驱动版，P4 上跑）——反驳"架构移植"的铁证。
3. **攻击实验**：植入 ROP gadget/泄漏漏洞，实测重排前后攻击窗口（对标 HARM ~600ms）。
4. **SRAM 红利核实**：紧循环量得 cm.jalt 13 vs 15 周期，但端到端 600ms 相位未兑现（实测 -0.13% 而非理论 +11%）——需设计实验分辨"真实收益"还是"紧循环测量假象"。查实是额外卖点，查不实就不写。
5. U 态 + PMP 仅执行实验（设计共识见第四节，被暂停中）。
6. Guru Meditation 转储定位（MCAUSE=0xdeadc0de，每遍同位置出现，不影响结果）。
7. mini bench 五项测试的 cache 同步描述补注记（最小同步认知修正，见坑 11）。
8. ~~双核版~~ **已完成**（2026-12-14：方案 A IPI 停等 + GRACE-WIPE，见第二节双核小节）；能耗评估（HARM 用电流采样，BEEBS/CoreMark/PinLock）仍待做。
9. 256 项表外函数处理 / 32 槽 cm.jt 返回桩聚类复用（返回跳板复用 jvt 表方案：call 点重写 ra←返回桩地址，ret→cm.jt 槽→真实返回点，零新增硬件；32 槽够不够=原型第一验证项）。

## 七、环境与命令

### 构建三部曲（coremark_p4；zcmt_bench 直接 idf.py build 即可）
```
cmd /c "set MSYSTEM=&& set IDF_TOOLS_PATH=G:\esp\idf_tools&& call G:\esp\esp-idf\export.bat >nul 2>&1&& cd /d G:\esp\coremark_p4&& idf.py build"
python main/zpatch.py        # 在工程目录下，补丁管线
# 再跑一次 idf.py build      # jvt_gen.c/重定位表进固件
```

### zcmt_bench_dc 构建（WorkBuddy 工具沙箱禁 cmd.exe，用 PowerShell 原生环境变量，pyenv 的 python 会抢 PATH 必须用 IDF 自带 python）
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
- `zcmt_bench_dc\` — 双核重随机化 bench（bench_hw.S 含 bench_jalt_ie；bench_main.c 双核 demo；sdkconfig：UNICORE=n、IPC_CALLERS_PRIORITY=n、IPC 栈 4096、WDT 全关）

### 本文件夹
- `Zcmt_工作总览.md` — 本文档
- `Zcmt_P4_CoreMark_BEEBS_测试方案.md` — 完整测试方案（含第八节结果表格）
- `logs\bench_predon.txt` — 预测器分项使能实验串口存档
- `logs\bench_dense_600ms.txt` — 密集调用 600ms 重排复测串口存档（6 遍）
- `logs\dc_50ms_run1.txt` / `dc_50ms_run2.txt` — 双核 50ms 压力档存档（两次复测）
- `scripts\capture_serial.py` — 串口抓取脚本（150s，RTS 复位）
- `scripts\capture_bench.py` — 参数化串口抓取（秒数可调，双核 bench 用）
- `memory_ref\` — 原始工作日志摘录（12-08/11/13 中 Zcmt 相关段落）

### 旧项目（fr_layout，创新点检索主线，勿混淆）
- external_papers.csv（60 行）、gaps.csv（G11 评级"中高→高(实证升级)"）、论文创新点笛卡尔积分析.xlsx（351 公式）、开题报告副本（N12 Linux pkey 主线，Zcmt 以"机制原语预验证"口径融入第 8 节）
- fr_paper\ 105 篇 PDF；HARM 原文 = `RT30_HARM防_TrustZone-M微控制器连续函数重随机化_首个MCU方案_EuroSP2022_Shi_Guan_UGA.pdf`（文本已提取：fr_layout\.workbuddy\tmp\harm_pdf\harm.md）

## 九、下一步建议路线

投稿定位：机制已领先（开销数量级差），缺"证明能打"的评估。天花板 CCF-B 附近（TIFS/TDSC/TMC 需完整安全评估），保底中科院 2-3 区 SCI / CCF-B 刊（JSA/TECS）。优先级：BEEBS 补全 → 同板 veneer 对照 → 攻击实验 → flash 残余面补法（三选一：开机改写原件/解除映射/收窄威胁模型）→ U 态 PMP → 能耗。
