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
| **第 3 关：头身无损衔接** | `scripts/gate3_join_fit.py` + **`scripts/gate3_long_hair_drape.py`**（长发角色**必须**在绑骨前先做带 3D 头/下巴/脖颈 `0.0 mm` 保护区与肩前鬓角保留的背部表层垂坠；短发自动跳过）→ 参考图实测比例 + 立体配饰贴合（领结贴领、发结飘带贴后发外脊 `15 mm`、零悬空） | [body-rig-vrm.md](references/body-rig-vrm.md) | 正/侧/背接缝图 + 下巴/左右侧鬓角/蝴蝶结特写 + `compress=True` 整身静态 `.blend` |
| **第 4 关：绑骨、物理与 VRM 1.0** | 复用 Charakuru VRM 1.0 标准人型骨架投权 → `scripts/graft_donor_hands.py` 嫁接精雕手 → **长发与 8 列裙摆双线性 2×2（恒 ≤4 骨）无撕裂权重** → 深置大半径躯干背墙胶囊 + 平滑 8 列裙摆过渡驱动桥 + 解剖腿/膝碰撞体 + 纯原生 VRM 1.0 丝滑物理（长发/飘带删 `center`）→ Cycles `EMIT` 烘焙 MToon → `scripts/simplify_vrm_meshopt.mjs` + `scripts/add_face_cards_vrm.py` + `scripts/patch_vrm_physics_and_mtoon.py` → **零几何损失精致三渲二资产升级（`scripts/bake_face_sdf_blender.py` + `scripts/bake_anime_npr_vrm.py` + 通用自适应渲染器 `assets/vrm-anime-npr.mjs`）** → **交付前必跑 `scripts/audit_vrm_full_gates.mjs` 6 门禁全自动审计 + 强制特写/全身浏览器实拍** | [body-rig-vrm.md](references/body-rig-vrm.md) | **6 门禁全绿报告** + 脸/下巴/纯正侧蝴蝶结/背侧发饰特写 + 走路/打招呼深蹲/转圈/下蹲全身实拍 + **`25–48 MB` 满血精致三渲二 `.vrm`** 并同步回工作台 |

## 通用执行约定与自动化质检红线

1. **只读母版与独立工作目录**：每一关在本地独立目录自主执行，保留上一关封存母版与旧版 `.vrm` 备份；全流程 Blender 色彩管理使用 `Standard`（非 `AgX`）。
2. **先自动质检、再实拍特写、最后才交付用户（禁止把人工当测试员）**：
   - 第 4 关任何 VRM 导出后，**必须**先运行 `node scripts/audit_vrm_full_gates.mjs <final.vrm>` 跑完 6 道全自动门禁（开放网格法线翻转、配饰悬空距离、4×4 零静息穿插与碰撞体/驱动桥连续性、9 动作真实蒙皮 4 射线穿模、头发与裙摆边拉伸撕裂、深蹲膝盖净空与转圈/走路物理灵动度）；**任一红灯直接自动修通，严禁带伤交付**。
   - 6 门禁全绿后，浏览器实拍验收**必须同时覆盖特写与全身**（缺一不可）：① 脸部+下巴+领结 3/4 特写；② 左右纯正侧面特写（查鬓角弧度与前后蝴蝶结悬空/穿发）；③ 背面 3/4 发饰特写；④ `走路` / `VRMA_02 (打招呼深蹲正面+侧前 & 挥手)` / `VRMA_05 (转圈中段)` / `VRMA_07 (下蹲)` 全身实拍。
3. **七条通用硬红线（跨所有角色生效）**：
   - **8K 视觉质检防上下文膨胀与子代理隔离（Coarse-to-Fine 双轨协议）**：**严禁主会话直接 `read_file` 读取 `>2 MB` 的 4K/8K 整张原图 PNG**（历史上下文堆积几十至上百 MB 大图会把每轮首包响应拖慢至 80–100+ 秒并极易引发断连卡死）。8K 无损原图始终留在磁盘供脚本与 Blender 全精度计算；视觉核验一律遵循两步：① 用 `scripts/prepare_visual_qa.py`（或 `pass2_face_reproject.py` 自动产出的 `face_zones_1to1.png` / `eye_1to1_compare.png` / `oblique_1to1_qa.png`）生成 **长边 `≤2048px` 高画质 JPEG/WebP 全局概览图（约 200–500 KB）** + **从 8K 原图与渲染图无损裁出的 1:1 原像素局部特写对比图（眼/眉/口/接缝，约 200–500 KB）**；② 视觉比对优先**委派一次性只读子代理（Subagent）独立读图**并返回结构化文字缺陷清单与调参建议，让图片留在子代理内不污染主会话历史（若主会话确需亲自看图，锁版后及时提醒执行 `/compact` 卸载历史旧图）。
   - **第 1 关 Pass 2 8K 脸部硬门禁（严禁带糊眼/杂碎/白斑呈交锁版）**：运行 `scripts/pass2_face_reproject.py` 前，目标贴图**必须先升频至 8K（`8192×8192`）**（脚本默认拦截 `< 8192`）；默认开启 `auto_skin_color_match: true`（杜绝眼框边界白斑）、`ray_step_px: 1`、`fill_mask_holes_hops: 4`、`uv_seam_inpaint_px: 2` 及正面五官区 `ToonInkWidth=0`；眼部 `feature_boxes` 需放宽 `front_hair_guard_mm` / `max_normal_angle_deg` 以完整覆盖混元陡峭眼窝壁与微凸睫毛脊。呈交中性头模锁版前，**必须同时满足**：① `pass2-report.json["gate_status"] == "PASS"`（`left_eye_brow` / `right_eye_brow` / `nose_mouth` 全绿，脚本退出码 `0`，红灯会直接 `PASS2_GATE_FAILED` 阻断）；② 肉眼放大核验 `face_zones_1to1.png` 红热力图、`eye_1to1_compare.png` 与 `oblique_1to1_qa.png` 确认无模糊、无眼周杂碎、无白斑。
   - **长发防穿模先后顺序**：长发角色必须在第 3 关（绑骨前）运行 `scripts/gate3_long_hair_drape.py` 清除静态预埋穿模，严禁指望第 4 关物理或 GPU 逐顶点硬推把天生嵌在躯干里的头发“掏出来”。
   - **严禁对开放/双层网格跑全局 `recalc_face_normals()`**：对 `Body`（开放裙摆/双层外套）或切掉脸孔后的 `HeadHair_NoMorph` 跑全局重算法线，会把近半裙摆或下巴底面翻成反面，导致 MToon 渲染出大块灰斑或下巴灰条；只允许对封闭小饰品（如发夹）定向校正外法线。
   - **严禁 `>4` 骨权重截断**：头发与 8 列裙摆均须采用严格双线性 2×2（每顶点恒 `≤4` 骨）连续权重，彻底杜绝 glTF 4 骨截断引发的 `60x` 接缝撕裂。
   - **长发物理保持纯原生 VRM 1.0**：长发与飘带去掉 `center` 锁死并配深置大半径躯干背墙胶囊（中心前移进胸腔防前倾翻折），前端 JS 仅保留通用 14 传感器手-裙避让 + 4 胶囊腿-裙顺滑避让，严禁对头发做 JS 逐顶点硬推或强制四元数覆盖。
   - **零几何损失精致三渲二资产化（跨软件通用 + 网页自适应流畅）**：在已锁版的最终 VRM 基础上，通过 `scripts/bake_face_sdf_blender.py`（剔除 UV 拉伸缝三角形 `span > 0.12` 防条纹）烘焙 16-bit 双通道面部 SDF，再跑 `scripts/bake_anime_npr_vrm.py --verify` 零顶点位移（`0.000000 mm`）嵌入 Face SDF + 自动提取的身体/发丝多通道 NPR 遮罩并回收旧贴图孤儿缓冲；网页端挂载 `assets/vrm-anime-npr.mjs`（`4× MSAA` + FXAA 轮廓护边 + 边缘保护 CAS + 零额外 Pass 菲涅耳边缘光 + 1/3 屏刘海深度 + 帧率看门狗自动分档），确保独显满血无锯齿、核显与软渲染同样流畅。
   - **单轮闭环**：发现问题优先按根因一次修全并复跑 6 门禁，再呈现给用户；每个新角色开启独立干净会话。

> 制作参考：`Lida-V/3DCharaMakeSkills-Lida` 与本地 `charakuru-custom-workflow`、`3d-jianmo` 工具链。
