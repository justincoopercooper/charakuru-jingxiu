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
| **第 2 关：身体独立美化** | 身体 T-pose 四视图超分 → 混元 500k 原高模（跳过全身 `Instant Meshes`）→ `scripts/multiview_batch.py` 全包围盒校形 → 底图超分与四视图参考图色彩校准 → `3d-jianmo/scripts/lida_model_toon.py` 赛璐璐美化（对齐第 1 关头模色温） | [body-rig-vrm.md](references/body-rig-vrm.md) | 「参考图 vs 美化前 vs 美化后」对比板 + 四视图 + 1:1 细节特写 + 身体母版 `.blend` |
| **第 3 关：头身无损衔接** | 保留头身原生材质（转 MToon 走 Cycles `EMIT` 无损烘焙，`0°` 误差 `MAE <= 5/255`）→ 仅补挂缺失独立小件（四视图对齐 + `lida_accessory_fit.py` 贴合 + 统一 Toon）→ 颈口对齐（优先工作台手动对齐）→ 低频平滑位移场整体拨开后背与耳侧袖口穿模长发 | [body-rig-vrm.md](references/body-rig-vrm.md) | 正/侧/背接缝图 + 左右肩特写 + `compress=True` 整身静态 `.blend` |
| **第 4 关：绑骨、物理与 VRM 1.0** | 复用 Charakuru VRM 1.0 标准人型骨架表面投权至 500k 原身（含零权重自动补权；头模绑 `Head`、眼球绑 `LeftEye/RightEye` 完整保留 13 组表情）→ `3d-jianmo` 30 指与裙摆防穿模 → SpringBone 物理与碰撞体 → 13 组 `VRMC_vrm` 1.0 映射 + `<100 MB` 压缩导出 | [body-rig-vrm.md](references/body-rig-vrm.md) | 5 动作（放松站姿/T-pose/挥手/转头/屈膝）+ 实机表情验收图 + `<100 MB` `.vrm` 并同步回工作台 |

## 通用执行约定

1. **只读母版与独立工作目录**：每一关在本地独立目录自主执行，保留上一关封存母版与旧版 `.vrm` 备份；工作台仅用于进度预览与可选手动拼装，不受角色目录旧 `AGENTS.md` 或 `begin` 请求锁阻塞；全流程 Blender 色彩管理使用 `Standard`（非 `AgX`）。
2. **先看图再推进**：每次渲染验收图后第一时间 `view_image` 复核；发现材质、接缝、穿模或配饰偏差直接修通后再继续。
3. **直接复用固定脚本**：优先通过修改 JSON 配置和调用已有脚本推进，单关内部微调控制在 1–2 轮内；每个新角色开启独立干净会话。

> 制作参考：`Lida-V/3DCharaMakeSkills-Lida` 与本地 `charakuru-custom-workflow`、`3d-jianmo` 工具链。
