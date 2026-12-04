# HDA 示例在 Aspen Plus V14 里的复现步骤

对象：`examples/process-hda-aspen`（甲苯加氢脱烷基制苯，含回流）。
现成文件：`E:\ai2aspen\hda_gui.bkp`（已按本手册填好并求解，可打开逐页对照）。
结果出处：本仓库 2026-11-17 真机运行（Aspen Plus V14，PENG-ROB，SI 单位集），
`converged: true`、无消息、全厂能量闭包残差 −0.0003 kW。

---

## 0. 准备

1. 打开 Aspen Plus V14 → **New（新建）** → 空白模拟（Blank Simulation）。
2. 单位集建议 **SI**：`Home → Setup → Global → Units → SI`（默认 ENG 会把 bar/°C 当 psia/°F 解释）。

## 1. 组分（Components → Specifications）

| 组分 ID（GUI 里输入） | 解析后的名称 | 角色 |
| --- | --- | --- |
| `C7H8` | TOLUENE（甲苯） | 反应物 A |
| `H2` | HYDROGEN | 反应物 B |
| `C6H6` | BENZENE（苯） | 产物 |
| `CH4` | METHANE | 产物 |

> **坑**：不要输入 `C7H8-1`、`C6H6-1` 这类带异构体后缀的名字。Aspen 会**接受**进组分表但
> `ANAME` 留空，随后**整张流程图拒算**（所有块 not solved、无 BLKMSG）。只认分子式或学名。

## 2. 物性方法（Methods → Specifications）

- **Base method（基础方法）**：`PENG-ROB`（Peng-Robinson）。

## 3. 画流程图（Flowsheet）

| 位号 | 模型（Model Palette） | 说明 |
| --- | --- | --- |
| M1 | **MIXER**（混合器） | 甲苯 + 氢气 + 循环气三股汇合 |
| H1 | **HEATER**（加热器） | 反应器进料加热到 600 K |
| R1 | **RSTOIC**（化学计量反应器） | 转化率 0.75 的 HDA 反应 |
| E1 | **HEATER**（用作冷却器） | 反应器出料冷却到 325 K |
| F1 | **FLASH2**（闪蒸罐） | 325 K / 350 kPa 气液分离 |
| X1 | **FSPLIT**（分流器） | 气相 20% 放空、80% 循环 |

流股连接（共 10 股物料 + 2 股能量）：

| 流股 | 从 | 到 | 说明 |
| --- | --- | --- | --- |
| S1 | 进料 | M1 | 纯甲苯 |
| S2 | 进料 | M1 | H₂ 95% + CH₄ 5% |
| S3 | M1 | H1 | 混合后进料 |
| S4 | H1 | R1 | 600 K 反应器进料 |
| S5 | R1 | E1 | 绝热反应器出料 |
| S6 | E1 | F1 | 325 K 冷却后 |
| S7 | F1（V） | X1 | 闪蒸气相 |
| S8 | F1（L） | 产品 | 粗苯 |
| S9 | X1 | 产品 | 放空 |
| S10 | X1 | M1 | 循环气 |
| Q1 | H1 | — | 加热负荷（能量流） |
| Q2 | E1 | — | 冷却负荷（能量流） |

## 4. 输入数据

### 4.1 进料（双击流股 → Input）

| 流股 | Temperature | Pressure | Total flow | 组成（Mole-Frac） |
| --- | --- | --- | --- | --- |
| S1 | 30 °C（303.15 K） | 3.5 bar（350 kPa） | 100 kg/hr | C7H8 = 1.0 |
| S2 | 30 °C | 3.5 bar | 3.4 kg/hr | H2 = 0.95，CH4 = 0.05 |

### 4.2 各块规格

| 块 | 页面 | 字段与值 |
| --- | --- | --- |
| H1 | Input | Temperature = **600 K**（327 °C）；Pressure = **3.5 bar** |
| R1 | Input → Reactions | 反应 `C7H8 + H2 → C6H6 + CH4`；**Conversion = 0.75**，关键组分 **C7H8** |
| R1 | Input → 规格 | **Adiabatic**（绝热）；Pressure = 3.5 bar，Duty = 0 |
| E1 | Input | Temperature = **325 K**（52 °C）；Pressure = **3.5 bar** |
| F1 | Input | Temperature = **325 K**（52 °C）；Pressure = **3.5 bar**（气液闪蒸） |
| X1 | Input → Splits | S9（放空）= **0.2**，S10（循环）取余量 0.8 |
| S10 | 撕裂流 | `Convergence → Tear` 里把 S10 加为撕裂流，初值随便给（如 30 °C、3.5 bar、100 kg/hr 循环气组成） |

> **坑**：循环流股不登记撕裂流，Aspen 直接拒跑整图（所有块 2105474、无 Run-Status）。
> 闪蒸罐只有压力没有温度时要用 **PD 规格**（Pressure + Duty = 0 表示绝热闪蒸），否则输入不完整。

## 5. 运行

1. 点 **Run（F4）**，或 `Home → Run → Run`。
2. Control Panel 预期：`->Simulation calculations completed ...`，无 ERROR。
3. 若有 `REACTION PHASE ... IS LIQUID WHEREAS VALID PHASE IN REACTOR IS VAPOR ONLY`，
   说明反应相态选错（本案例为 **Vapor**）。

## 6. 结果（真机数值，供核对）

### 6.1 关键流股

单位是 **K**（SI 单位集；早先版本把这一列标成 °C，数值其实一直是 K）。

| 流股 | T（K） | P（bar） | 流量（kg/hr） | 摩尔分数（主要） |
| --- | --- | --- | --- | --- |
| S3 | 325.13 | 3.5 | 208.42 | TOL .144 / H2 .322 / BZ .064 / CH4 .470 |
| S4 | **600.00** | 3.5 | 208.42 | 同 S3 |
| S5 | **667.98** | 3.5 | 208.42 | TOL .036 / H2 .213 / BZ .172 / CH4 .579 |
| S6 | 325.00 | 3.5 | 208.42 | 同 S5 |
| S7（气相） | 325.00 | 3.5 | 131.28 | TOL .009 / H2 .243 / BZ .091 / CH4 .658 |
| S8（液相/粗苯） | 325.00 | 3.5 | 77.14 | TOL .231 / BZ .763 / CH4 .006 |
| S9（放空） | 325.00 | 3.5 | 26.26 | 同 S7 |
| S10（循环） | 325.00 | 3.5 | 105.02 | 同 S7 |

### 6.2 单元结果

| 单元 | 结果 |
| --- | --- |
| H1 | 负荷 **+49.027 kW** |
| R1 | 转化率 **0.75**；HDA 反应量 **0.8526 kmol/hr**；绝热（duty 0） |
| E1 | 负荷 **−55.566 kW**（移出） |
| F1 | 绝热闪蒸（duty 0） |
| 全厂能量闭包 | **ok，残差 −0.0003 kW**（容差 0.168 kW） |

> 注意 S5 的温度（667.98 K）高于 S4（600 K）：HDA 放热、绝热床温升约 68 K，
> 这是正常的物理结果，不是错误。闪蒸在 325 K / 3.5 bar 下才有液相产物（77.14 kg/hr 粗苯）；
> 早先把 325 当成 °C 会得到 598 K 的闪蒸，全部气化、液相为 0，这不是本案例的设定。


## 录屏与截图（2026-11-17）

- 录屏：[media/hda_demo.mp4](media/hda_demo.mp4)（1 分 20 秒，1920x1080）：全屏流程图 →
  F4 运行 → Control Panel 显示 `Simulation calculations completed ...`、`No Warnings were
  issued during Input Translation`、`No Errors or Warnings were issued during Simulation`，
  状态栏变为"结果可供查询"。
- 截图：
  - 流程图：[media/hda_flowsheet.png](media/hda_flowsheet.png)
  - E1 输入页（325 K / 350000 N/sqm）：[media/hda_e1_input.png](media/hda_e1_input.png)
  - Control Panel 收敛结果：[media/hda_control_panel.png](media/hda_control_panel.png)

> 说明：录屏覆盖"运行到结果"；逐页的"填写数据"以本文的表格为准。
>
> **建模与填参过程没有录像**，原因（2026-11-17 实测）：用 COM 在可见 GUI 里逐步建块时，
> 块拿不到流程图坐标，Aspen 把它们按"每块向左下一级"的级联摆开，后面的块直接落到画布外、
> 流股绕远路；保存、COM 重开、GUI 重开都原样重现这个级联（不会再自动整理），Aspen V14 也
> 没有自动布局命令。RSTOIC 的
> `NREAC`/`COEF` 等规格节点在纯 COM 建块时尚未实例化（需要先写 `Input\COMMENT`，本仓库
> worker 的顺序），脚本在反应器规格处中止；手工键盘驱动 Aspen 表单也不可靠（焦点会在
> 表单控件之间乱跳）。要人工录制时，按本文第 1-5 节顺序操作即可。


## 复现方式：位置用鼠标、数据用接口（2026-11-17）

上面 1-6 节是逐页点击的路线。同一张图又用混合方式重建了一遍：**块的位置用鼠标点出来**
（只有 GUI 交互会写流程图坐标），**其余全部走 COM**，GUI 在前后台显示从无到有。跑通后与
`hda_gui.bkp` 逐位一致：S3 208.42、S7 131.28、S8 77.14、S9 26.26、S10 105.02 kg/hr；
H1 **+49.028 kW**、E1 **−55.567 kW**；S8 组成苯 0.7634 / 甲苯 0.2308。
成图：[media/hda_gui_auto_flowsheet.png](media/hda_gui_auto_flowsheet.png)（`E:\ai2aspen\hda_gui_auto.bkp`）。

| 环节 | 通道 | 为什么 |
| --- | --- | --- |
| 新建文档、单位集 SI、组分、物性方法 | COM（`Setup\Global\Input\INSET`、`Components\Specifications\Input\TYPE`、`Properties\Specifications\Input\GBASEOPSET`） | 结果确定、无坐标需求；GUI 前台逐行显示表格被填满 |
| 6 个块的位置 | 鼠标：点模型选项板的类别页签 → 点模型图标 → 点画布坐标 | COM 建的块没有坐标（级联排布），只有 GUI 交互会写坐标 |
| 流股、端口连接、进料、块规格、反应、撕裂流、求解 | COM | 快且可校验 |

踩到的坑（每一个都会让脚本静默跑偏）：

1. **模型选项板保持待放状态**：放完一块后，任何画布点击都会再放一块。脚本里画布点击的
   次数必须正好等于要放的块数，否则会多出 B7、B8 之类的废块。
2. **类别页签会随选择滚动**，像素位置每次不同（同一窗口里"反应器"一次在 707、一次在 770）。
   可靠的定位法是点击前先截一帧量当前位置，或者点无障碍树里的 `tab` 元素。
3. **RStoic 没有 `NREAC` 节点**：反应个数由 `COEF`/`COEF1` 的行决定；系数写在
   `COEF\1\<组分> MIXED`（本机把组分与子流股合成一个元素名），而且 Aspen 自己会给每个
   组分多建一行同样的行 —— `hda_gui.bkp` 里也是一模一样的成对行，不是缺陷。
4. **`Elements.Remove` 在本机未实现**（报"该功能尚未生效"），写错的行删不掉，只能重建块。
5. **保存**：从零建的文档点"保存"走 `另存为` 对话框（类型 `*.apwz`）；输入 `.bkp` 文件名会
   弹"确认另存为 → 是"，确认后同时写出 `.bkp`、`.apw`、`.def` 三个文件，标题随之变成文件名。
6. **温度是 K**：`simulation.yaml` 里 `temperature: K`，H1/E1/F1 的 600/325/325 都是 K
   （不是 °C）；写成 598.15 会让闪蒸在 598 K 全气化、液相为 0。

## 整厂自动化录屏（HDA 示例，2026-11-18）

[media/hda_build_demo.mp4](media/hda_build_demo.mp4)（62 秒）：从**空白模拟**开始，先到
「设置 → 组分列表」页写组分（C7H8/H2/C6H6/CH4，SI 单位集），写物性方法 PENG-ROB，回到
流程图逐块/逐流股构建本手册的 6 块流程（M1/H1/R1/E1/F1/X1、S1–S10），运行后 Control Panel
打开，浮层给出收敛结果（6 块 8321、S8 = 77.14 kg/h @ 325.0 K）。右下角浮层逐条打印实际
COM 调用（`FindNode(path).Value = ...`、`Elements.Add("M1!MIXER")`）。

**版面**：块的坐标来自 COM 的级联摆放，缩放至全图（66%）后是清晰的阶梯状，6 块可读。
24 块以上的整厂（hda-1）用同样的纯 COM 建法会堆成一条竖列（14% 全图仍不可读）；`Input\COORD`
写入不生效（实测），而模型选项板的**自动**放置又要求逐类目点图标——24 块的可读版面需要
人工放块（选项板逐块点画布）或拖拽整理，这是后续单独的一步。

## 7. 常见问题（本仓库真机踩过的）

1. **组分名**：`C7H8-1` 之类不接受；用 `C7H8`/`C6H6`。
2. **单位集**：ENG 下 350 会被当 psia；统一 SI 再输数据。
3. **循环**：必须在 `Convergence → Tear` 登记撕裂流。
4. **RStoic** 只有一个产品出口，不要再接第二股"vapor"产品。
5. **RadFrac** 必须显式写 `Condenser`（TOTAL/PARTIAL-V/NONE），否则输入不完整。
6. **DSTWU**：`COND` 必须写 YES（默认 NO 是再沸吸收塔，会报 `K-VALUE ... ZERO`），
   且反应/物流相态要与塔一致（液相反应不能进气相塔）。
