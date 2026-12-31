# 第 2–4 关执行手册：身体美化、头身衔接与 VRM 1.0 交付

承接第 1 关封存的 Pass 4 表情头模，按 **第 2 关（身体独立美化）→ 第 3 关（头身无损衔接）→ 第 4 关（绑骨物理与 VRM 导出）** 顺序推进，每关确认锁版后再进入下一关。

---

## 一、第 2 关：身体独立美化与锁版

1. **按头身分离契约收料，再进混元 500k**：
   - 上传前按 [Charakuru 头身分离契约](part-contract.md) 核验独立身体四视图。整身原画只作设计、比例和遮挡线索，不直接作建模或贴图输入；整身对齐图只在第 3 关用来复核尺度。发现头、发、左右方向或姿势不合规，先退回参考图，不等建模后切除。
   - 原画遮挡的领口、肩背先找同角色设定、侧背图等证据再补全。证据不足的部分标注为推定；当推定会改动重要设计，确认后才进入超分/生成。不可用生成补图反过来证明原设。裙装参考同时留出自然垂臂通道。
   - 本机 8K 超分（`scripts/sr_views.py` 保留 8K 对照图并生成 `≤4096px / ≤10MB` 无损 WebP 上传），走混元 3D V3.6 **500k 高模档 + 4K 去光纹理**。
   - 实测结论：混元 50k 均匀低模档和 Instant Meshes/QRemeshify 自动重拓扑会严重破坏二次元刘海尖、麻花辫与服装褶皱；因此第 1–3 关全程保留混元 500k 原模与原始 UV，**轻量化统一放到第 4 关导出 VRM 后的最终一步，用 `scripts/simplify_vrm_meshopt.mjs`（开源 `meshoptimizer` 严格误差 + 锁 UV 边界 + 顶点紧缩）一次性完成**。
2. **四视图校形**：
   - 运行 `scripts/multiview_batch.py`（省略特写 `camera` 走 `auto_bounds`，只传身体 `front / left / right / back`），结合 `multiview_diff_board.png` 与 `auto_flags` 在 1–2 轮内校准肩宽、腰臀、袖长、裙摆等身体局部；头身比在第 3 关对齐后校验。
3. **继承第 1 关色板，再分别校准底色与着色**：
   - 色彩管理设为 `Standard`（非 `AgX`）。
   - 以同角色已确认的角色色板为正本。在光照可比较的官设或已确认参考中，为每类材质取多个干净平坦的中间调样块，避开高光、投影、妆面、描边和抗锯齿边。记录图源、采样区域、代表值及范围、`sRGB` 或 `linear` 和可信度；不同照明的值不平均。只有偏色参考时标注估计，存在影响角色识别的分歧先确认，不借其他角色 RGB，也不以亮面 `P85` 为肤色目标。
   - 裸颈和手沿用第 1 关干净脸颊底色锚点；保留角色自己的布、金边和内衬之间的明度/色相关系。按已确认的面和 UV 局部校准 BaseColor，不做整图白平衡、亮度或饱和度覆盖。先看固定中性光下的底色，再分别校准 Toon 暗部与描边；超分只在证实有效像素不足时选用，不作为色彩或材质证据。
   - 如用 `scripts/gate2_body_toon.py` 生成预览，传入已校准的 `calibrated_basecolor`，设 `polish_texture: false`，不传自动肤色增益参数 `target_cheek_srgb` / `hand_lit_srgb`。脚本按位置猜裸皮的面槽只作候选；锁版前必须按设计、实际面及 UV 核验或纠正。禁止把颜色阈值（黄/高饱和）当作金属/丝绸身份。
4. **验收与锁版**：
   - 输出「身体参考图 vs 美化前 vs 美化后」对比板、美化后正/左/右/背四视图与胸口/裙摆/手部 1:1 细节特写，经 `view_image` 复核（确认手部与脸部肤色一致）并由用户确认与头模画风统一后，封存身体母版。

---

## 二、第 3 关：头身无损衔接与配饰装配

1. **头身材质保留与 MToon 无损桥接**：
   - 拼接阶段完整保留第 1 关 Pass 4 头模与第 2 关身体的原生材质节点。
   - 第 4 关用 Cycles `EMIT` 烘焙接入 MToon。固定中性光、姿态和相机校验转换前后 `0°` 正面对比，目标 `MAE <= 5/255`；全图均值不能豁免局部串色，且需核对领口/裸颈及头发/眉睫保护区。
2. **小物件精准比例与 Blender 离线布料实体建模**：
   - 先核查头模与身体已自带的发饰、蝴蝶结与发夹，仅补建缺失或侧面发瘪的独立小件（如领结、蝴蝶结、发夹、胸针、飘带等）。
   - 先从角色官方设定图/四视图精确测量每个小件相对头宽的真实比例（必要时将多件小饰品合绘为 1 张白底四视图参考合图），再用独立离线 Python 脚本通过 `blender -b` 后台批量生成（避免交互式 MCP 慢速试探）：布艺类蝴蝶结/领结采用**结口 Pin + 外沿柔韧支撑 + Blender 原生 `Cloth + Pressure` 布料模拟**自动生成自然褶皱与立体拱形厚度，定格后加 `Solidify` 并按第 2 关标准统一 Toon 着色与细描边，复核正/背/侧/45° 特写确认比例与立体度。
3. **颈口对齐与静态长发平滑防穿模**：
   - 新建身体不得带头或带发。仅迁移已有带头身体时，在副本测旧头包围盒（宽高深、下巴 Z、颈心 XY，限定在头颈 X 区间内避免伤及 T-pose 双手），留下迁移记录，再移除旧头；不能用旧资产例外绕过新角色收料。
   - 优先由用户在 Charakuru 工作台手动对齐头身位置，或按头颅上 38% 对齐颈心 XY，使下巴与嘴唇完整露出衣领上方。
   - **静态长发防穿模（跨角色通用，必须在第 3 关绑骨前完成 — `scripts/gate3_long_hair_drape.py`）**：
     - Charakuru 原流程默认面向短发/齐肩发；对长发+披肩/泡泡袖角色，头模直接拼接会导致中下段长发天生嵌进躯干/腋下最深达 `12 cm`，第 4 关物理无法无畸形“掏出”。
     - 调用 `drape_hair_behind_body_gate3(head_ob, body_ob, v_is_face, rig_ob=rig)`：自动识别短发跳过；自动基于人形 `head`/`neck` 骨与 `Face8K` KDTree 锁定 **3D 头-下巴-脖颈 `0.0 mm` 零位移保护区**（防止共用 `mat 0` 的下巴底面被拉变形）；自动保留耳前/肩前短鬓角自然垂落（不往后硬拽成三角尖角）；将背后与下段长发沿身体真实外表面高度场 `Y_back(x, z)` 在 ~13.5 cm 缓坡上平滑垂坠到表面外侧，并同步写入 `Basis` 与所有 Shape Keys。
   - **配饰贴合硬门禁**：所有独立蝴蝶结/领结/发夹装配后，必须在正侧面特写实测贴合间隙——领结紧贴衣领表面（间隙 `< 5 mm` 且自动采样背后衣领骨权重），脑后发结飘带贴合后发**最外发脊**外侧 `12–15 mm`（同时同步调整 `BowTail_L/R` 骨骼，杜绝悬空 5 cm 或蹭进发丝）。
4. **验收与锁版**：
   - 在最终 UV 上核验裸颈/手/下巴写区与领口白布、金边、内衬、真眉睫和头发等保护区；同材质槽不等于同类表面。按[已审遮罩](palette.md#已审遮罩)从原始候选另建 `reviewed.json`，保存遮罩预览与差分；重叠或扩边冲突先隔离写区，再重跑受影响部分。
   - 必须同时输出 **整身正/左/背/右四视角统一光照渲染图**（核验头身肤色、赛璐璐阴影、外描边粗细与站姿垂直轴线完全统一）以及 **正/侧/背颈肩接缝与配饰特写**，经独立视觉核验全部 PASS（画风统一、零埋领、零双层头发、零穿模）后，主文件用 `compress=True` 压缩保存，交付整身静态 `.blend` 确认锁版。

---

## 三、第 4 关：开源绑骨、物理与 VRM 1.0 交付

1. **骨架底座与权重传递（默认工作台优先 + 离线 T-pose 4 条硬断言兜底）**：
   - **优先承接 Charakuru 工作台（`D:\charakuru`）产出的角色专属标准水平 T-pose `work\weighted.blend`**；若离线无 Tripo 需本地构造参考骨架喂给 `from_guide.py` + `transfer.py`，必须以原版 `DonorRig` 按角色真实身高归一化并严格通过 4 条解剖硬断言（双臂 0° 水平平直、`(upperArm+lowerArm)/H ∈ [0.265, 0.295]`、`upperArm/lowerArm ∈ [0.92, 1.08]`、`|upperLeg_x|/H ∈ [0.036, 0.048]`、颈长占比 `[0.038, 0.060]`），**严禁使用土法几何圆柱公式 `analytic_skinning.py`（会在宽袖处扯出白翅膀）或未经姿势贴合的裸 `DATA_TRANSFER`（会满屏炸刺）**；对宽袖/蝴蝶结等悬空布料辅以拓扑平滑防撕裂，并清理身体网格上的眼骨残权。
   - 将第 1 关头模整颗绑给 `Head` 骨、`OpenTopo | Globe.L/R` 绑给 `LeftEye / RightEye` 骨；**领结等贴身小件自动采样背后身体表面的骨骼权重**（杜绝转头/低头悬空）；对双手做**逐指独立权重隔离**（每根手指仅保留自身指骨链与同侧 `hand.L/R` 权重，清零相邻手指串扰与非手部杂权重，强校验 `zero_weight == 0 && cross_finger_bleed == 0 && stray_non_hand_spikes == 0`）；Blender/VRM 先算 Shape Keys 再叠骨骼，13 组表情自动完整保留。
2. **独立裙摆/长发/飘带物理骨链与 Charakuru 原生碰撞体**：
   - **裙摆与长发双线性 2×2（恒 ≤4 骨）权重**：
     - 有物理裙摆时，在 `hips` 下沿裙周建 8 条独立裙摆骨链（`F/FL/L/BL/B/BR/R/FR`）；有垂坠长发时，在 `head` 下按后发形状建发链（8 条链、相邻方位角差 `~11–13°` 可作初值）。无裙或短发在记录中说明不适用，不为满足模板补假链；真实存在的物件不得跳检。
     - 对**动态头发与 8 列裙摆**使用**双线性 2×2（每顶点严格 ≤4 骨）权重**，避免 glTF 四骨截断带来的拉伸；下巴/脖颈保护区与肩前短鬓角分别保持 `head = 1.0` 与轻度衰减权重，动态无撕裂须用实测证明。
   - **深置躯干碰撞体 + 平滑 8 列裙摆驱动桥 + 解剖腿部碰撞体 + 纯原生 VRM 1.0 丝滑物理**：
     - **深置大半径躯干背墙胶囊**：将 `upperChest / chest / spine / hips` 后背碰撞胶囊中心前移进胸腔内侧（`Z_center ≈ +0.07m`）并相应加大半径（`r ≈ 0.165–0.175m`），背面外轮廓仍紧贴衣背，但轴线深藏体内，杜绝弯腰/下蹲时头发越过轴线翻到胸前卡死；
     - **长发与飘带纯原生丝滑参数**：删除长发与蝴蝶结飘带的 `center` 骨绑定（仅短刘海 `Fringe` 留 `center = neck`），采用根-梢递减刚度（`1.30 → 0.36`）、适度阻尼（`0.52 → 0.42`）与真实重力（`0.20 → 0.50`），转圈自然离心甩开、下蹲自然重力垂落；前端渲染层（`D:\charakuru\public\app\three\vrm-dynamic-polish.mjs`）**严禁**对头发做 JS 逐顶点硬推或四元数覆盖，仅保留通用的 14 传感器手-裙避让 + 4 胶囊腿/膝-裙（仅作用于 `Skirt_*` 布料权重）顺滑避让与切帧防瞬移保护；
     - **平滑 8 列裙摆驱动桥 + 解剖腿部碰撞体**：`VRMC_node_constraint` 纯 X 轴滚转驱动按整圈平滑衰减（`F: 0.44+0.44=0.88 → FL/FR: 0.78 → L/R: 0.36 过渡桥 → BL/BR: 0.16 → B: 0.00`，相邻步进 `≤ 0.45`，杜绝侧裙断崖），同时将大腿/膝盖/小腿碰撞体控制在真实解剖半径（`7.6 / 7.8 / 6.2 cm`，严禁 `> 9.5 cm` 巨球把深蹲下摆顶翻成雨伞），前裙最底端下摆 `03 -> End` 保持低刚度高重力（`0.16/0.14`, `grav 1.30`）自然覆盖膝前。
   - **法线安全红线**：导出前**严禁**对开放/双层网格（`Body` 与拆掉脸孔后的 `HeadHair_NoMorph`）调用全局 `bmesh.ops.recalc_face_normals()`，只允许对独立封闭小饰品（如发夹）做凸体外法线修复。
3. **Cycles `EMIT` 烘焙、主 UV 合并、表情映射与候选导出**：
   - 头发/身体走 Cycles `EMIT` 烘焙至 4K，正脸/眼眶/唇部保留第 1 关锁定的底图。导出前将 `Face8K` 面片的 `Front8K` UV 写入 `TEXCOORD_0` 并确认多余 UV 层未被使用后再删。`Face8K` / `Front8K` 是材质或 UV 命名，不证明嵌入图分辨率；把源图和成品尺寸/位深分别记入报告。
   - **单一渲染管道与 3D 舞台反射锚点（严禁多层叠滤镜）**：
     - 在候选副本用 `scripts/bake_toon_emit_4k.py --uv-masks <reviewed.json>` 隔离目标并回填烘焙遗漏。使用第 1 关确认的脸颊底色锚点，填补和对肤分别核对保护区差分。若误入领口或眉睫等保护区，退回源阶段修正，不得接受该烘焙结果或叠第二次整图改色。
     - 主材质 MToon、MatCap、边缘光与描边由 `scripts/apply_pro_anime_mtoon.py` 唯一调参定版。`--palette auto` 是暖/冷渲染预设初值，不是角色色板；`base 0.80–0.84`、描边等参数是低反射风格的候选，不替代同光实拍确认，不套到所有角色。
   - **单层净颈、刚性 `head=1.0` 收口与比例前置校准**：
     - 头身装配后（及绑骨后进烘焙前）运行 `scripts/clean_head_body_seam.py --in <in.blend> --out <out.blend> --export-uv-masks <uv_tris.json>`：
       1. 按连通分量精准删除头模残留的**孤立衣领/金边碎片**与**纯 `head` 权重双层颈筒**（绝不触碰 `Hair_Back / FrontLock` 头发骨顶点）；
       2. 剥离 `Body` 颈柱上的 `shoulder / upper_arm` 残权，重建平滑 `upperChest → neck → head` 渐变；
       3. 若 `Body` 颈顶为凹凸折口或存在 `>30°` 锐折边，**禁在折口上硬挤出延展环**，改为直接替换为 `40×12` 平滑封闭顶椭圆程序化颈柱（保留完整衣领边缘）；否则从 `Body` 颈顶开放边环垂直挤出 2 圈 **100% 锁死 `head=1.0` 权重**的内延封口进颅底（**严禁把 `neck` 权重顶点拉进下巴**；刚性 `head=1.0` 与下巴零相对位移，抬头不露缝、低头不穿模）；
       4. 输出候选 `uv_tris.json`，网格或 UV 改动后重新生成并审核，不能直接送入烘焙器。
     - 第 3 关锁版前即运行 `scripts/audit_and_calibrate_proportions.py --enforce` 校准头身比、腿长比与腰身（不拖到绑骨后硬改），缩放头部时仅对身体颈柱做平滑径向联动缩放，绝不强拉 `neck` 权重顶点 Z 高度。
   - 映射 13 组 `VRMC_vrm` 1.0 Expressions（`override_blink / override_mouth` 互斥），清零非脸部发丝的形变漂移；
   - 导出后如需 `python scripts/gate4_rig_vrm.py --optimize in.vrm out_compact.vrm` 做稀疏 morph / 压缩，只写本地候选。优化、贴合面片和材质生成都不得提前写入工作台；脚本的 `--sync-char-dir` 不走正式流程。
4. **实机物理与工作台 Three.js 终检交付**：
   - 导出前确保所有物理骨链的静态初始节点与绑定碰撞体保持正间隙（`dist >= radius + hitRadius + 0.006 m`，零初始穿插）。阻尼和根梢刚度沿用本关前述初值并按实拍调整，不另用通用常数覆盖已验证发链；重点检查急蹲/急跳时是否翻转坍缩。
   - **手部拓扑、站立姿态、单一渲染管道与 WebGL 60 FPS 硬门禁**：
     - **精雕 5 指手 + 无损袖口 UV 重涂 + 11 cm 前臂内芯**：执行 `scripts/graft_donor_hands.py`，保留 `DonorBody_1` 原生五指权重与 `DonorRig` 指骨 Roll，对袖口内壁误涂肤色的衣服面**仅做无损 UV 重涂（不删面留破洞锯齿）**，向小臂深处挤出 11 cm 光滑前臂内芯（100% `lower_arm` 权重）并强制断言 `sleeve_overlap >= 6.0 cm`，交付前核验 `rest / walk / VRMA_03` 手腕与袖口 1:1 特写；
     - **站立姿态校准**：导出 VRM 前运行 `scripts/fix_standing_posture.py` 拉直 `spine / chest / upperChest` 前后弯折并校准脚踝高度；
     - **终审前完成全部文件转换**：烘焙并导出 → 本地优化/可选表情面片 → `bake_anime_npr_vrm.py --pack-only --sdf <face_sdf_dual_16bit.png> --verify` → `apply_pro_anime_mtoon.py` → `scripts/simplify_vrm_meshopt.mjs`（锁脸不减面，`total_tris <= 350,000`）。60 FPS 是实机性能目标，不能只看面数宣称达到。
   - **全自动 8 门禁统一质检（交付前必跑，零豁免 — `scripts/audit_vrm_full_gates.mjs`）**：
     - 对最终 `.vrm` 运行 `node scripts/audit_vrm_full_gates.mjs <final.vrm>`，要求全部 8 类均有有效证据且 `0 error / 0 warning`。本脚本的裙摆检查目前针对 8 列裙装；无裙角色不补假链，也不拿快检冒充覆盖，应按实际部件校准正式检查。记录待注册文件的 SHA-256；后续字节变化必须从八门禁重新验，退出码 0 不替代检查输出与覆盖：
       1. **Gate 1（静息法线与配饰贴合）**：校验裙摆外法线朝向（`>= 60%` 朝外）、下巴底面法线朝向（`>= 60%` 朝下）、以及蝴蝶结/发饰与表面间隙（`p10 <= 18 mm, p90 <= 45 mm`）；
       2. **Gate 2（4×4 零穿插、腿部碰撞体与裙摆驱动连续性）**：校验 `RestPenetrations == 0`、腿/膝碰撞半径 `<= 9.5 cm`、8 列裙摆驱动相邻步进 `<= 0.50`；
       3. **Gate 3（9 项真实蒙皮头发-身体穿模采样）**：覆盖 `REST`、`walk`、`VRMA_01..07`。以 60 Hz 跑完整动作，按间隔取几何采样并报告峰值帧；`HairClip` 不是逐帧证明，`0` 不豁免可见穿模，`n/a` 不等于 `0`；
       4. **Gate 4（头发 & 裙摆双边拉伸撕裂门禁）**：同时监控头发 `p99.9`（`<= 9.0x`）与全身 `>4x` 撕裂边数；
       5. **Gate 5（深蹲膝裙接触）**：对 `VRMA_02`（含深屈膝）和 `VRMA_07` 逐帧记录最大屈膝帧、前裙链末端相对膝盖的高度和前后偏移。高度只用来找到要看的帧，短裙高于膝盖不等于相交。缺动作、缺链末端或无效数据仍阻断；两侧膝裙实际相交、下摆翻卷或撕裂由实拍拦下，不把骨点代理当作裙面证据；
       6. **Gate 6（物理灵动度与自然度门禁）**：校验转圈离心甩开（`spinFlare >= +3.0 cm`）与走路摆角（`walkSwing >= 2.5°`）；
       7. **Gate 7（共用材质未烘焙黑像素 & 脸颈色差 — `audit_vrm_textures.py`，硬 FAIL 零软放行）**：拦截纯黑未烘焙像素（`> 1.5%`）及脸颊 vs 脖子肤色失配（`ΔRGB > 14.0`）。如果同材质中的旧领圈、布料或金边混入颈部采样，保留原报告并阻断放行；按实际裸皮三角与 UV 分离样本并保留领口保护区证据，修正采样或着色根因后重跑八门禁。裸皮独立样本通过不能豁免原门禁失败；不调阈值或把领口染成肤色来通过；
       8. **Gate 8（颈部肩骨残权 & 双层颈筒残留 — `audit_vrm_textures.py`，硬 FAIL 零软放行）**：拦截 `BodySkin` 颈柱肩/臂残权（`> 2.0%`）及 `HeadHair` 下缘纯 `head` 权重双层颈筒重叠（`> 120` 顶点）。
   - **强制 X 光拆层 + 颈颌/手腕特写 + 全身浏览器实拍门禁（8 门禁全绿后执行）**：
     - 严禁只拍远景全身！必须依次运行：
       - `node scripts/qa_neck_xray.mjs <final.vrm> <qa_dir>` — 自动输出 `xray_neck.png`（抬头 22° 四格拆层：`ALL / Body / HeadHair+Face / Face`）、`neck_motion_qa.png`（8 视角颈颌极端角度近景）与 `hands_cuff_qa.png`（`Rest / Walk / VRMA_03` 手腕袖口近景）；
       - `node scripts/capture_charakuru_stage.mjs <final.vrm> <qa_dir> --verify-expressions` — 全身、动作与表情舞台实拍（典型约 30 张，`0` 控制台/WebGL 报错）。
     - 优先复用同一候选已有的正面全身、背面长发、头顶图与问题帧，只补缺项。肉眼检查黑点、反面描边碎三角、花斑，以及走路、转圈、深蹲/下蹲中的发袖和膝裙穿插；旧问题帧和屈膝峰值在正式候选上都要看。明确标记受检动作与帧，自动脚本通过不能豁免可见缺陷。
     - 用 [第 1 关中性锁版](neutral-gate.md) 的固定视角检查同一候选的底色直出、拆层与舞台 NPR；验证中性、眨眼和候选实际提供的眉部动作启动及复位。若底图、UV 或脸/发几何回归，退回最早出错的源阶段修正并重导，不能在第 4 关临时补画。若只在 NPR 出现，才查遮罩、投影、眉睫穿透与合成；不靠加亮、模糊或升 PBR 遮蔽源缺陷。
   - **正式交付顺序**：八门禁全绿 → X 光 → 舞台/表情实拍 → 肉眼确认 → `D:\charakuru\public\review-vrm.mjs` 的 `registerReviewVRM()` 注册已验 SHA-256 的文件，并核对 `readProject()` 与角色 ID。新建角色通过 `POST /api/characters` 取得 ID；不得用旧角色目录接收新角色。重新打包后验 `testzip()` 与成员清单/哈希；`25–50 MB` 是单个 VRM 的典型优化目标，不是项目 ZIP 上限，ZIP 按项目要求（例如 `≤200 MB`）。证据不足只出预览，不覆盖正式资产。
   - **轻量化与面片表情参考（均先于终审）**：`scripts/simplify_vrm_meshopt.mjs` 锁正脸、表情、前额刘海/辫与双手；其余支持属性感知及 `LockBorder` 减面（误差上限：身体 `0.0015`、后发 `0.0020`）。可选运行 `python scripts/add_face_cards_vrm.py <in.vrm> <out.vrm>`，按角色表面投射至 `Face8K / Globe.L/R / HeadHair / LipOuter`，验证替换眼与图形嘴的贴合、隐藏和复位，不把面片通过当作中性眉眼通过。
   - **物理排障工具**：可用 **Unity + UniVRM 1.0 (`com.vrmc.vrm`)** 在 Play Mode 中调试胶囊并重导候选；禁止调用 `scripts/legacy/` 内的混合覆盖脚本。
   - **零几何损失精致三渲二资产升级与跨设备自适应渲染（`scripts/bake_face_sdf_blender.py` + `scripts/bake_anime_npr_vrm.py` + `assets/vrm-anime-npr.mjs`）**：
     1. **面部 SDF 源图烘焙**：调用 `blender -b --python scripts/bake_face_sdf_blender.py -- --vrm <in.vrm> --out-dir <sdf_out> --baker-repo <Anime-Face-SDF-Baker>`，锁定脸部主 UV 层并过滤 UV 拉伸缝三角形（`span > 0.12`），检查 16-bit 双通道源图（`R=右光 / G=左光 / B=脸部遮罩`）及通用灰度 Face SDF 无条纹。
     2. **只打包 NPR 数据，不改已通过的模型**：运行 `python scripts/bake_anime_npr_vrm.py --in <in.vrm> --out <out.vrm> --pack-only --sdf <face_sdf_dual_16bit.png> --verify`。打包 `AnimeFaceSDF_Dual` 和可识别的 `AnimeHairStrand_Mask`；运行后核验实际嵌入分辨率和位深。`AnimeBodyNPR_Mask` 只用 `--body-mask <confirmed.png>` 提供人工已核验、与正式图集 UV 一致的语义遮罩（`R=金色金属高光 / G=布料折痕内线 / B=丝绸高光`）。现有红通道会加暖金反射，不适合所有金属；效果未确认的区域/通道保持关闭。无语义证据则不提供遮罩、不启用这层身体增强。旧版按 HSV 推断的遮罩至多用于定位候选，不得直接入包。`--pack-only` 不改原图、材质绑定、MToon、脸部法线或眼唇像素；未带此开关的兼容路径会改底图、法线和 MToon，禁止用于锁版链路。
     3. **通用 Three.js 自适应精致三渲二渲染管线（`assets/vrm-anime-npr.mjs`）**：
        - 在 `stage.mjs` 开启 `powerPreference: 'high-performance'` 并调用 `installAnimeNPR(gltf, vrm, stage)`，支持任意嵌入或不嵌入 SDF/遮罩的 VRM 1.0；
        - 采用高调清透正光（默认 `14°`、`58/42` 主补光比，彻底杜绝半黑半白斑驳）+ 解剖眼骨自校准 360° Face SDF + 暖樱花次表面散射 + 腮红 + 1/3 分辨率实时刘海阴影 + `GreaterDepth` 穿透眉睫 + 真实发丝天使环与发槽 + 金边金属/丝绸分层 + 零额外 Pass 菲涅耳边缘光（砍掉高耗时全身深度重绘）；
        - 兼顾满血画质与全设备流畅：高画质保留原生 `devicePixelRatio` + `4× MSAA` + `1/4` 分辨率两遍柔光 + **FXAA 轮廓护边与边缘保护 CAS 锐化**（绝不把斜边/金边/蕾丝锐化成锯齿）；检测到纯 CPU 软渲染（WARP/SwiftShader）或运行时帧率 `< 22 FPS` 时自动无缝切换单 Pass 流畅直出模式，同时在底部悬浮控制条提供一键开关、柔光、灰底与光向预览。

### 局部迭代与发布边界

- **先定位，再改一项**：静息已相交，先查源几何、裙内衬归属和腿骨串权；只在动作中相交，再对照碰撞覆盖、弹簧骨与裙驱动。回到最早出错的一层，别用增大胶囊、改动作姿势或多层着色去遮住源问题。同一动作帧、机位和光照对照，未改善就停止扫参数。
- **发裙局部快检**：用 `node scripts/audit_vrm_full_gates.mjs <draft.vrm> --quick=02,07` 定位，或用 `--quick=02:142` 截到问题窗口；前后用同一窗口比较。用 `node scripts/capture_charakuru_stage.mjs <draft.vrm> <dir> --focus=02:35,106` 重播到问题帧，看肩后和膝裙特写。帧号是示例，不套到其他角色；接受改动前补看走路、转圈中是否僵住或引入新穿插。`motion-preview.*` 只供诊断。
- **只改颜色、贴图或 UV**：在固定中性光下对照问题部位及其相邻保护区，不在每一稿重跑动作或全套表情。若牵涉眉睫/刘海遮挡，增加该表情的启动和复位；若改骨或网格，按受影响区域补相关动作。
- **只在准备发布时跑全链**：确认局部对照值得保留，再对待注册文件跑八门禁、X 光、带表情舞台和人工复核。快检不能放行，不为凑图数重复采集，也不新增一轮平行审计。

## 四、可选权重排障与规范
0. **图生 3D 后一键嫁接精雕二次元手 + 手臂中轴自动居中（`scripts/graft_donor_hands.py`）**：
   - 图生 3D（混元/Tripo）生成的粘连或畸形手掌**无需手动雕刻、也无需单独出图**。在完成基础 CharaKit 绑骨后直接运行 `graft_donor_hands.py`：先将 `upper_arm -> lower_arm -> hand` 骨链自动居中到实际衣袖网格中心线（杜绝走路/摆臂手肘错位与袖口下沿偏心），再从 Charakuru 内置供体库 `D:\charakuru\assets\donor\weighted-body.blend`（`DonorBody_1`，2,088 顶点精雕二次元手 + 32 根指骨原生权重）按单手纯正交刚体 + 等比缩放直接写入身体 bmesh，并同步将 30 根目标指骨 1:1 对齐到供体指节（杜绝拇指/指节错位扭曲），自动采样手腕肤色 UV 并校验手部世界包围盒（`dist_to_wrist < 0.14m`）。
1. **静息态 BVH 长发防穿模外推（`scripts/clear_hair_body_bvh.py`）**：
   - 导出 VRM 前运行 `clear_hair_body_bvh.py`，自动按骨架 `hips -> neck` 高度建立身体/披肩/上衣精确 `BVHTree`，将所有穿入衣物表面的长发顶点沿身体外法线迭代外推至 `10 mm` 空气间隙，并对位移场做 4 轮保外推拉普拉斯平滑，使长发在正面、侧面、背面与走路动态下均顺滑贴合衣物外侧且无折痕。
2. **子骨对齐碰撞体（`scripts/patch_vrm_colliders.py`）**：自动读取 `upper_leg/lower_leg/upper_arm/lower_arm` 子骨局部 `translation` 生成精确沿骨胶囊，按全四元数世界矩阵执行零静息穿插校准（`rest_overlaps = 0`），并拆分 `HairBackColliders` / `HairSideColliders` / `SkirtFrontColliders` / `SkirtBackSideColliders` / `ArmSkirtColliders`。
3. **不篡改动作原姿，从建模源头控制宽裙留白**：
   - 严禁在播放器中强行外展/篡改角色手臂动画姿态。第 2 关控制裙摆宽度与自然垂臂留白，第 4 关用八门禁和命中动作的浏览器实拍检查。裙圈滚转只按第 4 关的平滑驱动与动态证据验证，不再引用旧版固定参数或脚本。
   - **宽裙水密体排查**：按实际裙底与腿面语义，分离误被腿骨驱动的内衬至 `Skirt_* / hips`，保护真腿与丝袜权重。`Z > 0.58m`、距大腿轴 `> 0.082m` 只可作旧资产定位线索，不直接决定写区。侧裙可用低刚度 SpringBone 与 `center = hips`，长发与飘带不要套用裙摆中心。
4. **官方上游开源基准仓库（排障优先对照规范而非盲猜）**：
   - 协议与约束标准：`https://github.com/vrm-c/vrm-specification`（`VRMC_vrm` / `VRMC_springBone` / `VRMC_node_constraint` / `VRMC_materials_mtoon`）
   - Blender 导出内核：`https://github.com/saturday06/VRM-Addon-for-Blender`
   - 网页渲染与物理运行时：`https://github.com/pixiv/three-vrm`
   - 约束与物理参考实现：`https://github.com/vrm-c/UniVRM`
   - 面部 16-bit SDF 自动烘焙：`https://github.com/Timeless0720/Anime-Face-SDF-Baker`
   - Three.js 二次元三渲二参考：`https://github.com/ZaneAtega/Three-js-Anime-Shader`、`https://github.com/lilxyzw/lilToon`
