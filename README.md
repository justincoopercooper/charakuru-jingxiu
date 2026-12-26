# charakuru-jingxiu

**Charakuru 精修全流程技能**（原 `charakuru-jianmo`）：融合 **3d-jianmo（8K 超分四视图 / 混元 500k 高模 / 全视角精修 / 赛璐璐 Toon 美化）** 与 **Charakuru（工作台 / 51 骨绑骨 / 物理 / VRM 1.0 协议）**，采用**四关独立锁版闭环结构**（一关一验收，禁止越关盲跑）。

## 四关独立锁版流水线（跨角色通用，零写死角色坐标/发色阈值）

1. **第 1 关：头部全流程（已实测验证的唯一标准路线）**
   - **Pass 1–2（中性精修锁版）**：`scripts/multiview_batch.py` + `scripts/pass2_face_reproject.py` + `scripts/regression_guard.py`（全视角轮廓/纵深校准 + 红热力图告警 + 外部顶点 `0.0 mm` 回归防退化锁）。
   - **Pass 3（1.5 分钟 8K 无刘海开窗 + 无限锐利刘海）**：`scripts/pass3_open_topology.py`（AI 4K 无刘海纯净正脸 + 双目亚像素 `ECC` 对齐 + 纯 3D 二面角/阶梯深度自动分脸与刘海 + 法线驱动 2 阶赛璐璐 MToon + `ToonInk` 配对描边 + 99.4% 保真流形开窗）。
   - **Pass 4（~1 分钟 VRoid 切向滑移表情 + 水密 3D 唇腔 + 无损 `<100 MB` 瘦身）**：`scripts/pass4_expressions.py`（浅弧眼球内收 `2.85 mm` + 眼睑纯切向滑移 + 3 环水密内卷唇腔/上牙/舌头 + 默认无损瘦身至 `60–95 MB` + 13 组干净 VRM 1.0 表情键 + `reset_err_mm = 0.0`）。
2. **第 2 关：身体独立美化与锁版**（`references/body-rig-vrm.md`）
   - 直留混元 500k 原始高模与原生 4K/8K 贴图（**严禁全件 `Instant Meshes`**）；
   - `multiview_batch.py` 四视图校形 + `lida_model_toon.py` 逐部位赛璐璐配色与细描边（色温/画风严格对齐第 1 关头模），用户确认过关后封存身体。
3. **第 3 关：头身无损衔接与配饰去重**（`references/body-rig-vrm.md`）
   - **材质无损桥接红线**：严禁拆毁 Pass 3/4 头模自定义节点或取 ColorRamp 平均值；转 MToon 前须走 Cycles `EMIT` 无损烘焙并校验 `0°` 像素差 `MAE <= 5/255`（超限自动熔断）；
   - **配饰去重**：严禁重复叠放头模已自带发饰；
   - 按头颅上 38% 对齐颈心（下巴清晰露出衣领上方），AI 当场 `view_image` 自检并交付干净 `.blend` 与接缝图由用户确认（支持 Blender 手动微调）后封存整身静态母版。
4. **第 4 关：开源绑骨、物理与 `<100 MB` VRM 1.0 交付**（`references/body-rig-vrm.md`）
   - 复用 Charakuru 51 骨底座 + 500k 表面投权与零权重自动修复 + Lida-V 30 指握拳/裙摆防穿模 + SpringBone + 13 组 `VRMC_vrm` 1.0 表情映射 + `<100 MB` 压缩导出（满足工作台 `128 MB` 上限），一次性动作与实机表情验收后同步回工作台。

## 目录结构

- [SKILL.md](./SKILL.md)：主技能入口与四关独立锁版协议
- `agents/openai.yaml`：Codex 技能元数据
- `references/`：`fast-neutral.md`、`neutral-gate.md`、`expressions.md`、`body-rig-vrm.md`
- `scripts/`：全套通用 Python 脚本（Pass 1–4 批处理、开窗、VRoid 表情+瘦身、超分与回归守卫）
