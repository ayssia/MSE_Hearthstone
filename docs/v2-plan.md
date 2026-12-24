# v2 重构方案与 CardmonyOS 首轮配准研判

> 启动日期：2026-12-24  
> 上一代归档：`archive/v1` 分支 / `archive/v1-final` 标签

---

## 1. 为什么从头重开（v1 → v2）

- **v1 的价值**：摸清了炉石客户端 3D Prefab、`.resS` 流式网格、`UberTextLineWrapper` 排版源码、运行时 `RenderDump` 探针以及 MSE 2.6.4 编译与改造路径（完整保留在 `archive/v1`）。
- **v1 的瓶颈**：逐层从客户端重烘贴图需要自行处理数十套职业/稀有度/变体材质与着色的工程细节，长期陷在单个普通随从卡的细节修补上，难以快速铺开全卡型。
- **v2 的破局思路**：采用 **[CardmonyOS](https://github.com/Wolceorght/CardmonyOS)**（MIT 开源）已经提取并像素对齐好的 **330 张官方图层 PNG** 作为统一美术底座，只把工程精力集中在最核心的差距——**用客户端真值替换掉 CardmonyOS 肉眼调出来的卡名框、说明框、数值与种族排版**；先跑通精确的参考渲染器覆盖全卡型，再统一导出对接 MSE。

---

## 2. CardmonyOS 素材体检与首次坐标系配准（实测）

通过 `src/calibrator/probe_cardmonyos.py` 对 `vendor/CardmonyOS/src/assets/img/`（331 张 PNG）实测：

### 2.1 素材覆盖与统一规格
- **分辨率**：330 张卡牌图层全部统一为 **`540 × 670`**（另 1 张为自定义水印示例 `164×165`）。
- **卡型与配件全覆盖**：
  - 6 大卡型：`minion`（随从）、`spell`（法术）、`weapon`（武器）、`location`（地标）、`hero`（英雄）、`power`（英雄技能）
  - 12 职业 + 中立，全部自带双职业左右拆分图层（`*-left-*` / `*-right-*`）
  - 4 档稀有度宝石与基座、各卡型传说龙形、单/双种族条、法术派系条
  - DK 三槽符文（血/冰/邪）、锻造/可交易/准备徽标、阵营旗、60+ 拓展包水印

### 2.2 坐标系与客户端等比性验证（核心利好）
测量 6 大卡型主底板（`alpha >= 128`）在 `540×670` 中的包围盒：

| 图层 | X 范围 | Y 范围 | 尺寸 | 中心 |
|---|---|---|---|---|
| `minion-warlock.png` | `80 .. 459` | `68 .. 640` | `380 × 573` | `(269.5, 354.0)` |
| `spell-mage.png` | `80 .. 459` | `103 .. 640` | `380 × 538` | `(269.5, 371.5)` |
| `weapon-warrior.png` | `80 .. 459` | `85 .. 640` | `380 × 556` | `(269.5, 362.5)` |
| `hero-mage.png` | `80 .. 459` | `66 .. 640` | `380 × 575` | `(269.5, 353.0)` |
| `power-base.png` | `80 .. 459` | `136 .. 644` | `380 × 509` | `(269.5, 390.0)` |
| `location-mage.png` | `71 .. 486` | `280 .. 640` | `416 × 361` | `(278.5, 460.0)` |

与客户端 `Card_Hand_Ally` 真实 3D 网格（宽 `1.9778`、含卡图金属环上溢高 `2.9756` 世界单位）对照：
- `ppu_x = 380 / 1.9778 = 192.13 px / unit`
- `ppu_y = 573 / 2.9756 = 192.57 px / unit`
- **结论**：X/Y 比例误差仅 **0.2%（< 1 px）**，CardmonyOS 素材是**严格等比无畸变的官方正交投影**（约 `192.2 px/unit`，约为 v1 原生 339.15 ppu 的 `0.5667×`）。这意味着：**我们可以对每种卡型做一次刚体相似配准 `(ppu, ox, oy)`，直接把客户端 3D Prefab 的卡名条带网格、说明框、挡块与宝石中心数学投影到 `540×670` 画布上，彻底告别肉眼调参。**

---

## 3. CardmonyOS 现有排版短板 vs v2 客户端精确方案

| 模块 | CardmonyOS 当前做法（`CardGenerate.vue`） | v2 客户端真值替代方案 |
|---|---|---|
| **卡名** | 6 条手调 SVG `<path>` + CSS `perspective(100px) rotateX` + `skewX` + 字符数粗缩 | 从 `hs-client` 提取 6 卡型真实 3D `CurvedText` 条带网格并映射到 `540×670`，走客户端 `RT → 逐三角逆映射` 光栅化（字体 `GLEI00M_t_Outline`） |
| **说明文字** | 按「中 2 / 英 1」查 4–6 档固定字号表 + CSS `shape-outside` 近似绕排 | 严格复刻 `truth/decompiled/ubertext_src/UberTextLineWrapper.cs`：真实 `Width×Height` 框 + 中文禁则 + `0.95` 循环缩字号 + `Underwear` 逐词收窄（含法术 `UnderwearFlip` / 异形容器）+ 1px 外扩粗体 |
| **宝石数字** | 用 `AR LisuGB Medium` + 64 次 `shadowBlur` 叠影模拟描边 | 换回客户端真字体 `truth/fonts/BelweNumbers__d8e73c8f.ttf` + 各宝石真实 `em`、基线偏移与客户端分色描边 |
| **种族 / 法术派系** | 固定坐标与字号，无超长等比压缩 | 复刻客户端 `ResizeToFitAndGrow` 单/双行闭式贴合与超宽等比缩放 |

---

## 4. 两阶段路线图与当前完成状态

### 阶段一：客户端取证 + 540×670 精确参考渲染器（已完成）
1. **M1 — 6 卡型几何配准标定（`src/calibrator/`）** ✅
   - 从 `hs-client` 一次性提取 6 大卡型 Prefab（`Card_Hand_Ally`、`Card_Hand_Ability`、`Card_Hand_Weapon`、`Card_Hand_Location`、`Card_Hand_Hero`、`History_HeroPower`）的精确 `(ppu, ox, oy)`（残差 `< 1.6 px`）、全部 6 套 `CurvedText` 网格（`truth/specs/curved_meshes/*.npz`）以及含 `zhCN` 本地化覆盖的 `UberText` 规格（`truth/specs/card_specs.json`）。
   - 同步完成 DK 符文 / 关键词徽标 / 多职业丝带 / 拓展包水印客户端运行时取证（`truth/specs/accessories_client_truth.json`）。
2. **M2 — 精确文字排版与整卡参考渲染器（`src/renderer/`）** ✅
   - 实现客户端 1:1 `UberTextLineWrapper` 排版（`src/renderer/uber_layout.py`，8/8 客户端 dump 全过）、全卡型弯曲/平直卡名与 `BelweNumbers` 宝石数字/种族排版（`src/renderer/text_render.py`）、精准孔洞漫水填充卡图遮罩与全配件/水印合成（`src/renderer/card_renderer.py`）。

### 阶段二：MSE 2.6.4 引擎升级与 HearthstoneV2 模板重构（已完成）
3. **M3 — 模板架构设计与 MSE 引擎对接（`src/mse_export/` + `patches/mse-v2-2.6.4.patch`）** ✅
   - 归档旧版 v1 模板至 `archive_mse_v1/`，从零重建全新 `HearthstoneV2.mse-game` + `HearthstoneV2-cos.mse-style`（`540×670`，`card view dpi: 300`，零外部依赖，零控制台警告）。
   - 升级 MSE 2.6.4 C++ 引擎并导出可复现补丁 `patches/mse-v2-2.6.4.patch`：
     - `hs name` 支持 6 卡型动态切换 `mesh`（`minion`/`spell`/`weapon`/`location`/`hero`/`power`）、脚本化 `em`/`tracking`/`stroke`/`shrink_to`/`rt_width`/`rt_height` 以及越界 UV 透明裁切（修复英雄卡弯曲网格边缘）；
     - `text` 排版引擎新增 `underwear flip`（支持法术卡顶部双角挡块收窄与回宽）。
   - 全量支持 6 大卡型、12 职业单/双职业、5 档稀有度与传说金龙框、19 种 DK 1~3 符文组合、可交易/锻造/备战徽标、多职业丝带、6 阵营旗与 52 套拓展包（+20 套迷你系列）混合模式水印（羊皮纸 `multiply` / 武器 `color dodge`）。
   - 通过 `src/mse_export/verify_mse_v2.py` 全量无头渲染验收，输出 `out/m3_six_types_mse_vs_m2.png` 与 `out/m3_accessories_mse_vs_m2.png` 逐卡对照验证。
