# 身体高保真装配、绑骨、零权重修复与 VRM 1.0 交付指南

> 本指南把 `3d-jianmo`（Stage 3/4/5/7）与 `charakuru-custom-workflow` 的身体建模、绑骨、物理与 VRM 导出实战经验整合为**高效、无防御性空转**的统一执行手册。

## 一、身体建模与全视角还原（Anis 实测铁律：默认直留混元原高模，禁全件 Instant Meshes）

1. **高模与贴图标准（基于 `Anis_lida` 原始档案实锤结论）**：
   - 身体同样走 **8K 四视图（T-pose，双脚略开与胯同宽）+ 本机超分 → 混元 3D V3.6 500k 开启纹理**；
   - **默认直接保留混元原始高模网格与原生 4K/8K 贴图直接绑骨，严禁默认对整件身体跑 `Instant Meshes` 重拓扑+重烘焙！**
     - *实测铁证*：`Anis_lida` 中跑过 `Instant Meshes` 的 `qa/parts/body_front.png` 把十指洗成残桩、荷叶边袖口与裙摆洗成狗啃锯齿、金边断成虚线；而最终效果惊艳的 `Anis_lida_motion_2x2.png` / `anis.vrm`（总计 ~125–140 万三角面，直用原生 `4096×4096` `Image_0`）**实际抛弃了 `Instant Meshes` 身体，直接用混元原始高模 `body_raw.glb` 删旧头后绑骨**，抬手与屈膝均平滑无破面、服饰细节 100% 完整保留；
   - 仅做非破坏性预处理：在 Blender 中对原始身体仅做极小阈值 `Merge by Distance (1e-5 ~ 1e-4)`（保留原始逐面角 UV 与原生 4K/8K 贴图，**绝不重展 Smart UV 重烘焙**）；若终端平台硬性限制面数，仅允许做保 UV 接缝的轻度减面（复用原贴图），绝不用 `Instant Meshes` 洗手部与精细服饰；
   - **身体全视角自动核对**：直接复用本技能 `scripts/multiview_batch.py`（省略特写 `camera` 走全包围盒构图，传入全身 `front / left / right / back` 参考图），看 **`multiview_diff_board.png`** 与 `auto_flags`，1–2 轮内校准头身比、肩宽、腰臀、袖长与裙摆。
2. **头身拼接与防坑铁律**：
   - 删身体旧头前先测旧头包围盒（宽高深、下巴 Z、颈心 XY），**严禁放宽 X 区间误伤 T-pose 双手**；
   - 遇到融合长发头模时，不要死信 `early.mjs place`（会把发尾误当成下巴底端导致头部悬空或探颈），直接用 `align_head_to_neck.mjs`（取头颅上 38% 对齐脖子中心 XY）+ 正/侧/背拼装截图核对下巴紧贴领口、零悬空零穿插；
   - 色彩管理统一 `Standard`（禁用 `AgX`），使用 `3d-jianmo/scripts/lida_model_toon.py` 对照原画逐部位配色，严禁直接套用默认暖红褐预设把白衣染粉。

## 二、VRM 1.0 绑骨主策略：以 Charakuru 为主底座 + 3d-jianmo 专项补强

1. **主底座优先选 Charakuru 网格自适应绑骨（避免外部骨架轴向偏差）**：
   - **首选**：接入 Charakuru 工作台（`D:\charakuru`，端口 `8767`）的 `rig.mjs bones / weights` 按当前角色真实网格拟合 51 根 VRM 1.0 标准骨与严格 T-pose 轴向（可根治外部 `clean_core` 骨架传递时因肩臂静止轴向偏差导致**默认站姿手臂甩到裙子后面**的问题）；
   - 仅在完全离线且不启动工作台时，才退回本地 Clean Core 骨架传递（`D:\anime-character-studio\assets\clean_core\`），且必须强制校正 `Shoulder / UpperArm / LowerArm` 静止轴向（沿纯 X 轴水平伸直、无后倾偏转）。
2. **零权重自动兜底（彻底根治手指/拇指 0 权重停工）**：
   - 若 `rig.mjs weights` 或权重检查报某根小骨（如**左手拇指中节**等）`0 个顶点获得权重`：
     - **严禁反复重跑原命令或直接停工**；
     - 在 Blender 内单脚本自动执行局部修复：定位该骨两端局部坐标范围 → 对骨段半径内的手指网格顶点执行**局部最近骨距离权重分配 / Data Transfer 邻域平滑传播** + 归一化 → 立即复验该骨非零顶点数 > 0 且握拳无撕裂，随后继续导出。
3. **30 指、裙摆碰撞体与防穿模（借用 `3d-jianmo` 补强）**：
   - 调用 `3d-jianmo/scripts/lida_hand_rig.py` 校准 30 指握拳；
   - 调用 `lida_joint_check.py` / `lida_rig_motion.py` / `lida_penetration_check.py` / `lida_cloth_fit.py` 清理手臂与裙摆之间的串权，并为臀部/大腿/裙摆配置防穿模碰撞体。

## 三、SpringBone 物理摆动骨与 VRM 1.0 终检交付

1. **物理摆动骨**：使用 `3d-jianmo/scripts/lida_spring_build.py` 与 `lida_spring_check.py`（或 Charakuru `springGroups`）为长发、刘海、呆毛、裙摆、飘带、蝴蝶结配置 VRM 1.0 SpringBone 与防穿模碰撞体；明确核查前额刘海/鬓角是否独立成组。
2. **一次性终检交付（必查默认放松站姿，拒绝反复空转审计）**：
   - 导出最终 `character.blend` 与 `character.vrm`（绝不覆盖旧已通过正式 `.vrm`）；
   - 单脚本一次渲染 **`默认放松站姿（双臂自然下垂 65°） / T-pose / 挥手 / 转头 / 屈膝`** 动作实渲图 + **全视角穿衣 4 视图** + **核心表情驱动实测**；
   - **站姿硬标准**：默认放松站姿下，双臂必须自然垂落在身体与裙摆**外侧**、忠于原画站姿，**严禁手臂后甩插进或躲到裙子后面**；全部确认无误后一次性交付用户。
