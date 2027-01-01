# charakuru-jingxiu

**Charakuru 精修全流程技能**（原 `charakuru-jianmo`）：融合 **3d-jianmo**（8K 超分四视图、混元 500k 高模、全视角精修、赛璐璐 Toon 美化）与 **Charakuru**（工作台、VRM 1.0 标准人型绑骨、物理、VRM 1.0 导出），按四关独立锁版推进。

## 四关流水线（跨角色通用）

1. **第 1 关：头部全流程**（`references/fast-neutral.md`、`references/expressions.md`）
   - **Pass 1–2（中性精修）**：`scripts/multiview_batch.py` + `scripts/pass2_face_reproject.py` + `scripts/regression_guard.py`（四视图校形、8K 五官回写与 1:1 热力图质检）。
   - **Pass 3（8K 无刘海开窗 + 连贯超分原发丝）**：`scripts/pass3_open_topology.py`（AI 4K 无刘海纯净正脸 + 双目亚像素 `ECC` 对齐 + 99.4% 保真流形开窗 + 保留整头连贯 `slot 0` 超分原发丝贴图）。
   - **[中性头模验收](references/neutral-gate.md)**。用 `scripts/check_head_views.py` 核对四向证据。正面、左右各 90°、背面分别验收造型与可见五官，另查左右 38° 和仰视。用户确认后锁定中性母版。
   - **Pass 4（VRoid 切向滑移表情 + 水密 3D 唇腔 + `<100 MB` 无损瘦身）**：`scripts/pass4_expressions.py`（浅弧眼球内收 `2.85 mm` + 切向滑移 + 水密 3D 唇腔/牙/舌 + 默认无损瘦身至 `60–95 MB` + 13 组 VRM 1.0 表情键 + `reset_err_mm = 0.0`）。
2. **第 2 关：身体独立美化与锁版**（`references/body-rig-vrm.md`）
   - 保留混元 500k 原高模与原贴图，通过 `multiview_batch.py` 全包围盒校形、底图超分与四视图参考图色彩校准、`lida_model_toon.py` 赛璐璐美化对齐头模画风与色温。
3. **第 3 关：头身无损衔接与配饰装配**（`references/body-rig-vrm.md`）
   - 保留头身原生材质（转 MToon 走 Cycles `EMIT` 无损烘焙，`0°` 误差 `MAE <= 5/255`），仅补挂缺失独立小件（四视图对齐 + `lida_accessory_fit.py` 贴合），优先工作台手动对齐颈口，并以低频平滑位移场整体拨开后背与耳侧袖口穿模长发，`compress=True` 保存锁版。
4. **第 4 关：开源绑骨、物理与 `<100 MB` VRM 1.0 交付**（`references/body-rig-vrm.md`）
   - 复用 Charakuru VRM 1.0 标准人型骨架表面投权至 500k 原身（含零权重自动补权；13 组表情原样保留），配合 `3d-jianmo` 30 指与裙摆防穿模、SpringBone 物理、13 组 `VRMC_vrm` 1.0 映射与 `<100 MB` 压缩导出，5 动作与实机表情验收后同步回工作台。

## 目录结构

- [SKILL.md](./SKILL.md)：主技能入口与四关总流程
- `agents/openai.yaml`：Codex 技能元数据
- `references/`：`fast-neutral.md`、`neutral-gate.md`、`expressions.md`、`body-rig-vrm.md`
- `scripts/`：全四关跨角色通用确定性 Python 脚本（`multiview_batch.py` 含 1:1 侧脸剪影叠图、`pass2/3/4`、`gate2_body_toon.py`、`gate3_join_fit.py`、`gate4_rig_vrm.py`、超分与回归守卫）
