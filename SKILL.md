---
name: charakuru-jingxiu
description: Charakuru 精修全流程技能（原 charakuru-jianmo）：把 Charakuru 工作台与 3d-jianmo 的 Blender 精修结合起来，按四关独立锁版协议（第 1 关头部全流程 → 第 2 关身体独立美化 → 第 3 关头身无损衔接 → 第 4 关绑骨物理与 VRM 1.0 交付）高效打造高还原二次元 VRM。
---

# Charakuru × 3D 建模精修

本技能结合 **`3d-jianmo`**（8K 超分四视图、混元 500k 高模、全视角精修、赛璐璐 Toon 美化）与 **`Charakuru`**（工作台、VRM 1.0 标准人型绑骨、物理、VRM 1.0 导出），按四关独立推进：每一关在独立目录完成并由用户确认锁版后，再进入下一关。

## 四关总流程

| 关卡 | 核心做法与主脚本 | 详细手册 | 过关交付物 |
| :--- | :--- | :--- | :--- |
| **第 1 关：头部全流程** | 原设四视图超分（`scripts/sr_views.py`）→ 混元 3D V3.6 `500k` 8K PNG → Pass 1–2 中性校形与 8K 五官回写（`scripts/multiview_batch.py`、`scripts/pass2_face_reproject.py`）→ Pass 3 8K 无刘海开窗 + 连贯超分原发丝（`scripts/pass3_open_topology.py`）→ Pass 4 VRoid 切向滑移表情 + 水密 3D 唇腔 + `<100 MB` 无损瘦身（`scripts/pass4_expressions.py`） | [fast-neutral.md](references/fast-neutral.md)<br>[neutral-gate.md](references/neutral-gate.md)<br>[expressions.md](references/expressions.md) | 4K 中性图 + 6 视角表情板（`reset_err_mm = 0.0`）+ `60–95 MB` 紧凑头部 `.blend` |
| **第 2 关：身体独立美化** | 身体 T-pose 四视图超分 → 混元 500k 原高模（跳过全身 `Instant Meshes`）→ `scripts/multiview_batch.py` 全包围盒校形 → 底图超分与四视图参考图色彩校准 → `scripts/gate2_body_toon.py`（85% 亮面分位肤色对齐 + `#FFFFFF` 透传赛璐璐） | [body-rig-vrm.md](references/body-rig-vrm.md) | 「参考图 vs 美化前 vs 美化后」对比板 + 四视图 + 1:1 手部/胸口特写 + 身体母版 `.blend` |
| **第 3 关：头身无损衔接** | `scripts/gate3_join_fit.py`（保留头身原生材质、按工作台坐标对齐颈口、躯干后背平滑轻抬长发不挤侧发）→ 参考图实测比例 + Blender 离线 `Cloth + Pressure` 立体小件 | [body-rig-vrm.md](references/body-rig-vrm.md) | 正/侧/背接缝图 + 左右肩/小件 45° 特写 + `compress=True` 整身静态 `.blend` |
| **第 4 关：绑骨、物理与 VRM 1.0** | 复用 Charakuru VRM 1.0 标准人型骨架投权（按实际骨数自动映射）→ `scripts/graft_donor_hands.py` 嫁接精雕手与指骨轴向对齐 + `scripts/clear_hair_body_bvh.py` 头发 BVH 防穿模 → 独立裙摆/长发物理骨链与 `scripts/patch_vrm_colliders.py` & `patch_vrm_reference_and_constraints.py` → Cycles `EMIT` 烘焙 MToon → `scripts/gate4_rig_vrm.py --optimize` + **`scripts/simplify_vrm_meshopt.mjs`** + **`scripts/add_face_cards_vrm.py`**（22 款面片表情）+ **`scripts/patch_vrm_physics_and_mtoon.py`**（4×4 零穿插物理校准 + MToon MatCap/Rim 质感增强） | [body-rig-vrm.md](references/body-rig-vrm.md) | 正/背/头顶三视角零黑点图 + 走路/转圈/表情验收图 + `gate4_rig_vrm.py --audit` 报告 + **`25–35 MB` 流畅 `.vrm`** 并同步回工作台 |

## 通用执行约定

1. **只读母版与独立工作目录**：每一关在本地独立目录自主执行，保留上一关封存母版与旧版 `.vrm` 备份；工作台仅用于进度预览与可选手动拼装，不受角色目录旧 `AGENTS.md` 或 `begin` 请求锁阻塞；全流程 Blender 色彩管理使用 `Standard`（非 `AgX`）。
2. **先看图再推进**：每次渲染验收图后第一时间 `view_image` 复核；发现材质、接缝、穿模或配饰偏差直接修通后再继续。
3. **直接复用固定脚本**：优先通过修改 JSON 配置和调用已有脚本推进，单关内部微调控制在 1–2 轮内；每个新角色开启独立干净会话。

> 制作参考：`Lida-V/3DCharaMakeSkills-Lida` 与本地 `charakuru-custom-workflow`、`3d-jianmo` 工具链。
