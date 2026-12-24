# MSE Hearthstone v2 — 客户端级精确制卡与 MSE 模板工程

以 **[CardmonyOS](https://github.com/Wolceorght/CardmonyOS)**（MIT 协议）全套 6 大卡型官方对齐素材（`540×670`）为视觉底座，结合炉石客户端一手取证真值（Unity Prefab / Mesh / 字体 / 反编译 `UberText` / 运行时 `RenderDump`），重造**与客户端 1:1 精确对齐的卡名、说明文字、数值与种族排版引擎**。

采用**两条腿走路**路线：
1. **阶段一（参考渲染器与全卡型标定）**：先在 Python / Web 中用客户端真值精确标定全部 6 大卡型（随从 / 法术 / 武器 / 地标 / 英雄 / 英雄技能），实现与客户端截图的逐像素验收。
2. **阶段二（MSE 模板对接）**：基于阶段一锁定的全卡型参数与素材，统一生成并接入 MSE 模板（按需从 `archive/v1` 复用已验证的 MSE 2.6.4 引擎改造补丁）。

> **v1 历史归档**：上一代原型（MSE 2.6.4 源码改造 §1–§40、旧版 `forensics/` 取证工具链与全量记录）已完整冻结在 Git 分支 `archive/v1` 与标签 `archive/v1-final`，随时可通过 `git checkout archive/v1` 或 `git show archive/v1:<path>` 查阅或提取。

---

## 目录结构

| 路径 | 归属 | 说明 |
|---|---|---|
| `src/calibrator/` | 入库 | 客户端 Prefab / 运行时 dump → CardmonyOS `540×670` 坐标系配准与参数提取工具 |
| `src/renderer/` | 入库 | 阶段一：客户端 1:1 精确文字与整卡参考渲染器 |
| `src/mse_export/` | 入库 | 阶段二：6 卡型网格 C++ 生成器、MSE v2 模板打包器与自动化验收脚本 |
| `patches/` | 入库 | MSE 2.6.4 引擎增量补丁（`mse-v2-2.6.4.patch`：6 卡型动态 `hs name` 网格、法术 `underwear_flip` 等） |
| `truth/decompiled/` | 入库 | 反编译自客户端的 `Blizzard.T5.UberText` 与 `FontService` 源码（排版绝对真值） |
| `truth/mesh6.py` | 入库 | Unity 6000 `.resS` 流式网格解码器 |
| `truth/specs/` | 入库 | 各卡型锁定后的几何/字体/排版 JSON 规格真值 |
| `truth/fonts/` | 忽略（本地） | 从客户端 bundle 抽出的真值字体（`BelweNumbers`、`BlizzardGlobal`、`GLEI00M_t_Outline` 等 10 个 TTF） |
| `runtime-dump/` | 入库 | SoloStone BepInEx 运行时探针插件（`RenderDump.cs`、`dump_card.ps1`、`geom2px.py`） |
| `docs/` | 入库 | 架构方案（`docs/v2-plan.md`）、**6 卡型卡名弯曲曲线与 3D 网格说明（`docs/card-name-curve.md`）**及归一化 C++ 网格表（`docs/reference/hs_name_meshes.hpp`） |
| `vendor/CardmonyOS/` | 忽略（本地） | MIT 上游素材与参考对照源（浅克隆：`git clone --depth 1 https://github.com/Wolceorght/CardmonyOS.git vendor/CardmonyOS`） |
| `hs-client/` | 忽略（本地） | 客户端离线 bundle 副本（唯一几何/网格/字体真值源） |
| `runtime_dump/` | 忽略（本地） | 运行时探针输出的截图与 dump 数据 |
| `mse-source/`、`build_mse_static/`、`build_env/`、`MSE2018/`、`mse_test/` | 忽略（本地） | 阶段二 MSE 对接所需的本地源码、静态构建环境与探针集 |

---

## 快速检查与生成

```bash
# 1. 验证客户端说明文字排版引擎（8/8 客户端 dump 回归）
python src/renderer/uber_layout.py --check

# 2. 生成 6 卡型 + 配件参考图（M2 Python 客户端真值渲染器）
python src/renderer/card_renderer.py
python src/renderer/render_accessories_ref.py

# 3. 从 CardmonyOS + card_specs.json 一键生成全新 HearthstoneV2 MSE 模板
python src/mse_export/build_mse_template.py --out build_mse_static/data --also MSE2018/data

# 4. 使用 MSE 2.6.4 无头渲染全量测试集并与 M2 真值对照验收
python src/mse_export/verify_mse_v2.py
```

详细方案与当前里程碑见 `docs/v2-plan.md`。
