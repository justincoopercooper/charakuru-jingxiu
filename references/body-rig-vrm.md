# 第 2–4 关执行手册：身体美化、头身衔接与 VRM 1.0 交付

承接第 1 关封存的 Pass 4 表情头模，按 **第 2 关（身体独立美化）→ 第 3 关（头身无损衔接）→ 第 4 关（绑骨物理与 VRM 导出）** 顺序推进，每关确认锁版后再进入下一关。

---

## 一、第 2 关：身体独立美化与锁版

1. **头身参考图硬边界与混元 500k 高精原模输入（严禁带头/带发建身体，严禁 50k 开局）**：
   - **严格执行 Charakuru 头身分离契约（`part-contract.md`）**：
     - **头部四视图（第 1 关）**：仅含完整头部、五官、耳、全部头发（含长发发梢）与头部配饰；**严禁出现衣领、肩部、披肩或身体躯干**。
     - **身体四视图（第 2 关）**：仅含**向上延伸用于插接头的纯肤色脖颈柱** + 完整衣领/服装/披肩 + T-pose 四肢与鞋袜（双臂水平、双脚略开与胯同宽，裙摆宽度留出自然垂臂通道）；**严禁出现头、脸以及垂落在肩背/胸前的任何头发**（若原画/草稿带头带发，必须先用修图/生图去头去发并补全干净衣领与肩背，再超分上传混元）。
   - 本机 8K 超分（`scripts/sr_views.py` 保留 8K 对照图并生成 `≤4096px / ≤10MB` 无损 WebP 上传），走混元 3D V3.6 **500k 高模档 + 4K 去光纹理**。
   - 实测结论：混元 50k 均匀低模档和 Instant Meshes/QRemeshify 自动重拓扑会严重破坏二次元刘海尖、麻花辫与服装褶皱；因此第 1–3 关全程保留混元 500k 原模与原始 UV，**轻量化统一放到第 4 关导出 VRM 后的最终一步，用 `scripts/simplify_vrm_meshopt.mjs`（开源 `meshoptimizer` 严格误差 + 锁 UV 边界 + 顶点紧缩）一次性完成**。
2. **四视图校形**：
   - 运行 `scripts/multiview_batch.py`（省略特写 `camera` 走 `auto_bounds` 全包围盒构图，传入身体 `front / left / right / back` 参考图），结合 `multiview_diff_board.png` 与 `auto_flags` 在 1–2 轮内校准头身比、肩宽、腰臀、袖长与裙摆。
3. **贴图超分、参考图校准与赛璐璐美化**：
   - 色彩管理设为 `Standard`（非 `AgX`）。
   - 若原始身体底图为有损 JPG 或近看发糊，先用 `scripts/sr_views.py` 做本机 Real-ESRGAN 动漫超分并存为无损 4K PNG。
   - 直接对照超分后的身体四视图参考图，对身体 BaseColor 底图本身做白平衡、亮度与饱和度校准（使布料明度、金边与肤色对齐参考图与第 1 关头模色温；必要时对正面重点花纹/金边做局部高清回写）。
   - 调用 `3d-jianmo/scripts/lida_model_toon.py`：亮面阶固定 `#FFFFFF`（正面主体阈值 `<= 0.25` 直接 1:1 透传已校准底图），从参考图对应部位吸取柔和暗部阴影色与细描边色；颈部（顶端）与双手（袖口外侧）按几何位置优先锁定为 `skin`，并按**亮面 85% 分位像素**对齐第 1 关脸颊亮面肤色（避免指缝阴影拉低均值导致手背发白），其余布料/金属再按色相分区。
4. **验收与锁版**：
   - 输出「身体参考图 vs 美化前 vs 美化后」对比板、美化后正/左/右/背四视图与胸口/裙摆/手部 1:1 细节特写，经 `view_image` 复核（确认手部与脸部肤色一致）并由用户确认与头模画风统一后，封存身体母版。

---

## 二、第 3 关：头身无损衔接与配饰装配

1. **头身材质保留与 MToon 无损桥接**：
   - 拼接阶段完整保留第 1 关 Pass 4 头模与第 2 关身体的原生材质节点。
   - 后续转为单贴图 MToon 供 VRM 导出时，使用 **Cycles `EMIT` 无损烘焙**将当前渲染外观原样印到单张贴图再接入 MToon，并自动校验转换前后 `0°` 正面像素误差 `MAE <= 5/255`。
2. **小物件精准比例与 Blender 离线布料实体建模**：
   - 先核查头模与身体已自带的发饰、蝴蝶结与发夹，仅补建缺失或侧面发瘪的独立小件（如领结、蝴蝶结、发夹、胸针、飘带等）。
   - 先从角色官方设定图/四视图精确测量每个小件相对头宽的真实比例（必要时将多件小饰品合绘为 1 张白底四视图参考合图），再用独立离线 Python 脚本通过 `blender -b` 后台批量生成（避免交互式 MCP 慢速试探）：布艺类蝴蝶结/领结采用**结口 Pin + 外沿柔韧支撑 + Blender 原生 `Cloth + Pressure` 布料模拟**自动生成自然褶皱与立体拱形厚度，定格后加 `Solidify` 并按第 2 关标准统一 Toon 着色与细描边，复核正/背/侧/45° 特写确认比例与立体度。
3. **颈口对齐与静态长发平滑防穿模**：
   - 删身体旧头前先测旧头包围盒（宽高深、下巴 Z、颈心 XY，限定在头颈 X 区间内避免伤及 T-pose 双手）。
   - 优先由用户在 Charakuru 工作台手动对齐头身位置，或按头颅上 38% 对齐颈心 XY，使下巴与嘴唇完整露出衣领上方。
   - **静态长发防穿模（跨角色通用，必须在第 3 关绑骨前完成 — `scripts/gate3_long_hair_drape.py`）**：
     - Charakuru 原流程默认面向短发/齐肩发；对长发+披肩/泡泡袖角色，头模直接拼接会导致中下段长发天生嵌进躯干/腋下最深达 `12 cm`，第 4 关物理无法无畸形“掏出”。
     - 调用 `drape_hair_behind_body_gate3(head_ob, body_ob, v_is_face, rig_ob=rig)`：自动识别短发跳过；自动基于人形 `head`/`neck` 骨与 `Face8K` KDTree 锁定 **3D 头-下巴-脖颈 `0.0 mm` 零位移保护区**（防止共用 `mat 0` 的下巴底面被拉变形）；自动保留耳前/肩前短鬓角自然垂落（不往后硬拽成三角尖角）；将背后与下段长发沿身体真实外表面高度场 `Y_back(x, z)` 在 ~13.5 cm 缓坡上平滑垂坠到表面外侧，并同步写入 `Basis` 与所有 Shape Keys。
   - **配饰贴合硬门禁**：所有独立蝴蝶结/领结/发夹装配后，必须在正侧面特写实测贴合间隙——领结紧贴衣领表面（间隙 `< 5 mm` 且自动采样背后衣领骨权重），脑后发结飘带贴合后发**最外发脊**外侧 `12–15 mm`（同时同步调整 `BowTail_L/R` 骨骼，杜绝悬空 5 cm 或蹭进发丝）。
4. **验收与锁版**：
   - 必须同时输出 **整身正/左/背/右四视角统一光照渲染图**（核验头身肤色、赛璐璐阴影、外描边粗细与站姿垂直轴线完全统一）以及 **正/侧/背颈肩接缝与配饰特写**，经独立视觉核验全部 PASS（画风统一、零埋领、零双层头发、零穿模）后，主文件用 `compress=True` 压缩保存，交付整身静态 `.blend` 确认锁版。

---

## 三、第 4 关：开源绑骨、物理与 `<100 MB` VRM 1.0 交付

1. **骨架底座与权重传递（默认工作台优先 + 离线 T-pose 4 条硬断言兜底）**：
   - **优先承接 Charakuru 工作台（`D:\charakuru`）产出的角色专属标准水平 T-pose `work\weighted.blend`**；若离线无 Tripo 需本地构造参考骨架喂给 `from_guide.py` + `transfer.py`，必须以原版 `DonorRig` 按角色真实身高归一化并严格通过 4 条解剖硬断言（双臂 0° 水平平直、`(upperArm+lowerArm)/H ∈ [0.265, 0.295]`、`upperArm/lowerArm ∈ [0.92, 1.08]`、`|upperLeg_x|/H ∈ [0.036, 0.048]`、颈长占比 `[0.038, 0.060]`），**严禁使用土法几何圆柱公式 `analytic_skinning.py`（会在宽袖处扯出白翅膀）或未经姿势贴合的裸 `DATA_TRANSFER`（会满屏炸刺）**；对宽袖/蝴蝶结等悬空布料辅以拓扑平滑防撕裂，并清理身体网格上的眼骨残权。
   - 将第 1 关头模整颗绑给 `Head` 骨、`OpenTopo | Globe.L/R` 绑给 `LeftEye / RightEye` 骨；**领结等贴身小件自动采样背后身体表面的骨骼权重**（杜绝转头/低头悬空）；对双手做**逐指独立权重隔离**（每根手指仅保留自身指骨链与同侧 `hand.L/R` 权重，清零相邻手指串扰与非手部杂权重，强校验 `zero_weight == 0 && cross_finger_bleed == 0 && stray_non_hand_spikes == 0`）；Blender/VRM 先算 Shape Keys 再叠骨骼，13 组表情自动完整保留。
2. **独立裙摆/长发/飘带物理骨链与 Charakuru 原生碰撞体**：
   - **裙摆与长发双线性 2×2（恒 ≤4 骨）无撕裂权重**：
     - 在 `hips` 下沿裙周建 8 条独立裙摆骨链（`F/FL/L/BL/B/BR/R/FR`），在 `head` 下沿垂坠后的后发幕帘建左右对称均匀分布的 8 条发链（相邻方位角差均匀 `~11–13°`，避免局部窄缝拉伸）；
     - 对**全部动态头发与全部 8 列裙摆**统一使用**数学 C1 连续的双线性 2×2（每顶点严格 ≤4 骨）权重**，彻底杜绝 glTF 4 骨截断在深蹲/转圈时产生 `60x` 锯齿撕裂；下巴/脖颈保护区与肩前短鬓角分别保持 `head = 1.0` 与轻度衰减权重；
   - **深置躯干碰撞体 + 平滑 8 列裙摆驱动桥 + 解剖腿部碰撞体 + 纯原生 VRM 1.0 丝滑物理**：
     - **深置大半径躯干背墙胶囊**：将 `upperChest / chest / spine / hips` 后背碰撞胶囊中心前移进胸腔内侧（`Z_center ≈ +0.07m`）并相应加大半径（`r ≈ 0.165–0.175m`），背面外轮廓仍紧贴衣背，但轴线深藏体内，杜绝弯腰/下蹲时头发越过轴线翻到胸前卡死；
     - **长发与飘带纯原生丝滑参数**：删除长发与蝴蝶结飘带的 `center` 骨绑定（仅短刘海 `Fringe` 留 `center = neck`），采用根-梢递减刚度（`1.30 → 0.36`）、适度阻尼（`0.52 → 0.42`）与真实重力（`0.20 → 0.50`），转圈自然离心甩开、下蹲自然重力垂落；前端渲染层（`D:\charakuru\public\app\three\vrm-dynamic-polish.mjs`）**严禁**对头发做 JS 逐顶点硬推或四元数覆盖，仅保留通用的 14 传感器手-裙避让 + 4 胶囊腿/膝-裙（仅作用于 `Skirt_*` 布料权重）顺滑避让与切帧防瞬移保护；
     - **平滑 8 列裙摆驱动桥 + 解剖腿部碰撞体**：`VRMC_node_constraint` 纯 X 轴滚转驱动按整圈平滑衰减（`F: 0.44+0.44=0.88 → FL/FR: 0.78 → L/R: 0.36 过渡桥 → BL/BR: 0.16 → B: 0.00`，相邻步进 `≤ 0.45`，杜绝侧裙断崖），同时将大腿/膝盖/小腿碰撞体控制在真实解剖半径（`7.6 / 7.8 / 6.2 cm`，严禁 `> 9.5 cm` 巨球把深蹲下摆顶翻成雨伞），前裙最底端下摆 `03 -> End` 保持低刚度高重力（`0.16/0.14`, `grav 1.30`）自然覆盖膝前。
   - **法线安全红线**：导出前**严禁**对开放/双层网格（`Body` 与拆掉脸孔后的 `HeadHair_NoMorph`）调用全局 `bmesh.ops.recalc_face_normals()`，只允许对独立封闭小饰品（如发夹）做凸体外法线修复。
3. **Cycles `EMIT` 无损烘焙 MToon、单 UV 合并、13 组表情映射与稀疏压缩导出**：
   - 头模头发/身体走 Cycles `EMIT` 烘焙到 4K MToon，头模正脸/眼眶/唇部保留原生 `Front8K` 贴图，**导出 VRM 前将 `Face8K` 材质面片的 `Front8K` UV 坐标写入主 UV 层（`TEXCOORD_0`）并删除多余 UV 层**，确保 glTF 导出后正脸 UV 100% 精准；
   - **单一渲染管道与 3D 舞台反射锚点（严禁多层叠滤镜）**：
     - 全角色以第 1 关 `Face8K` 真实肤色为唯一肤色基准；第 4 关导出前运行 `scripts/bake_toon_emit_4k.py --uv-masks <uv_tris.json>`：烘焙时自动隔离目标网格防互相烤黑，自动回填共用材质（如 `Face_Morph` 下巴底缘/额角）上的未烘焙纯黑像素，并用精确 UV 遮罩 1:1 对齐颈/手/下巴肤色至 `Face8K`（彻底弃用脆弱 `R-B` 阈值及多层整图改色滤镜）；
     - 全流程所有主材质的 MToon 参数、头发天使环 MatCap、边缘光与描边**唯一由 `scripts/apply_pro_anime_mtoon.py` 出口定版**（`emissiveFactor=[0,0,0]`、3D 舞台低反射锚点 `base 0.80–0.84` 防荧光发飘、清脆细描边 `0.00072–0.00090` + `mix 0.46–0.50`）。
   - **单层净颈、刚性 `head=1.0` 收口与比例前置校准**：
     - 头身装配后（及绑骨后进烘焙前）运行 `scripts/clean_head_body_seam.py --in <in.blend> --out <out.blend> --export-uv-masks <uv_tris.json>`：
       1. 按连通分量精准删除头模残留的**孤立衣领/金边碎片**与**纯 `head` 权重双层颈筒**（绝不触碰 `Hair_Back / FrontLock` 头发骨顶点）；
       2. 剥离 `Body` 颈柱上的 `shoulder / upper_arm` 残权，重建平滑 `upperChest → neck → head` 渐变；
       3. 若 `Body` 颈顶为凹凸折口或存在 `>30°` 锐折边，**禁在折口上硬挤出延展环**，改为直接替换为 `40×12` 平滑封闭顶椭圆程序化颈柱（保留完整衣领边缘）；否则从 `Body` 颈顶开放边环垂直挤出 2 圈 **100% 锁死 `head=1.0` 权重**的内延封口进颅底（**严禁把 `neck` 权重顶点拉进下巴**；刚性 `head=1.0` 与下巴零相对位移，抬头不露缝、低头不穿模）；
       4. 输出精确 `uv_tris.json` 供 `bake_toon_emit_4k.py --uv-masks` 使用。
     - 第 3 关锁版前即运行 `scripts/audit_and_calibrate_proportions.py --enforce` 校准头身比、腿长比与腰身（不拖到绑骨后硬改），缩放头部时仅对身体颈柱做平滑径向联动缩放，绝不强拉 `neck` 权重顶点 Z 高度。
   - 映射 13 组 `VRMC_vrm` 1.0 Expressions（`override_blink / override_mouth` 互斥），清零非脸部发丝的形变漂移；
   - 导出 VRM 1.0 后运行 `python scripts/gate4_rig_vrm.py --optimize in.vrm out_compact.vrm --sync-char-dir <角色目录>`，自动转为 glTF 稀疏 morph targets、剔除 MToon 无需的法线 morph、压缩不透明大图并按 `path` 去重同步回工作台。
4. **实机物理与工作台 Three.js 终检交付**：
   - 导出前确保所有物理骨链的静态初始节点与绑定碰撞体保持正间隙（`dist >= radius + hitRadius + 0.006 m`，零初始穿插），阻尼 `dragForce = 0.72–0.78`、刚度根部高末端渐降，防止急蹲/急跳时 Verlet 物理 180° 翻转坍缩；
   - **手部拓扑、站立姿态、单一渲染管道与 WebGL 60 FPS 硬门禁**：
     - **精雕 5 指手 + 无损袖口 UV 重涂 + 11 cm 前臂内芯**：执行 `scripts/graft_donor_hands.py`，保留 `DonorBody_1` 原生五指权重与 `DonorRig` 指骨 Roll，对袖口内壁误涂肤色的衣服面**仅做无损 UV 重涂（不删面留破洞锯齿）**，向小臂深处挤出 11 cm 光滑前臂内芯（100% `lower_arm` 权重）并强制断言 `sleeve_overlap >= 6.0 cm`，交付前核验 `rest / walk / VRMA_03` 手腕与袖口 1:1 特写；
     - **站立姿态校准**：导出 VRM 前运行 `scripts/fix_standing_posture.py` 拉直 `spine / chest / upperChest` 前后弯折并校准脚踝高度；
     - **单一渲染管道**：`bake_toon_emit_4k.py`（自然 4K Cycles AO+Toon，仅对齐身体皮肤至 `Face8K`）→ `bake_anime_npr_vrm.py --sdf <face_sdf_dual_16bit.png>` → `apply_pro_anime_mtoon.py --palette auto`（唯一 MToon 出口）；
     - **WebGL 60 FPS 面数红线**：运行 `scripts/simplify_vrm_meshopt.mjs`（锁脸 0 减面），强校验 `total_tris <= 350,000`；
     - **工作台官方同步**：新建角色调 `POST /api/characters`、注册 VRM 调 `D:\charakuru\public\review-vrm.mjs` 的 `registerReviewVRM()` 且通过 `readProject()` 零报错验证。
   - **全自动 8 门禁统一质检（交付前必跑，零豁免 — `scripts/audit_vrm_full_gates.mjs`）**：
     - 对最终 `.vrm` 运行 `node scripts/audit_vrm_full_gates.mjs <final.vrm>`（零硬编码、跨角色通用），自动检测 8 大类缺陷并在任一阻塞门禁失败时直接退出报错：
       1. **Gate 1（静息法线与配饰贴合）**：校验裙摆外法线朝向（`>= 60%` 朝外）、下巴底面法线朝向（`>= 60%` 朝下）、以及蝴蝶结/发饰与表面间隙（`p10 <= 18 mm, p90 <= 45 mm`）；
       2. **Gate 2（4×4 零穿插、腿部碰撞体与裙摆驱动连续性）**：校验 `RestPenetrations == 0`、腿/膝碰撞半径 `<= 9.5 cm`、8 列裙摆驱动相邻步进 `<= 0.50`；
       3. **Gate 3（9 动作真实蒙皮 4 射线头发-身体穿模）**：覆盖 `REST`、`walk`、`VRMA_01..07`；
       4. **Gate 4（头发 & 裙摆双边拉伸撕裂门禁）**：同时监控头发 `p99.9`（`<= 9.0x`）与全身 `>4x` 撕裂边数；
       5. **Gate 5（深蹲膝盖-裙摆覆罩门禁）**：校验 `VRMA_02` 深蹲前裙下摆相对膝盖垂落与前伸净空；
       6. **Gate 6（物理灵动度与自然度门禁）**：校验转圈离心甩开（`spinFlare >= +3.0 cm`）与走路摆角（`walkSwing >= 2.5°`）；
       7. **Gate 7（共用材质未烘焙黑像素 & 脸颈色差 — `audit_vrm_textures.py`，硬 FAIL 零软放行）**：拦截纯黑未烘焙像素（`> 1.5%`）及脸颊 vs 脖子肤色失配（`ΔRGB > 14.0`）；
       8. **Gate 8（颈部肩骨残权 & 双层颈筒残留 — `audit_vrm_textures.py`，硬 FAIL 零软放行）**：拦截 `BodySkin` 颈柱肩/臂残权（`> 2.0%`）及 `HeadHair` 下缘纯 `head` 权重双层颈筒重叠（`> 120` 顶点）。
   - **强制 X 光拆层 + 颈颌/手腕特写 + 全身浏览器实拍门禁（8 门禁全绿后执行）**：
     - 严禁只拍远景全身！必须依次运行：
       - `node scripts/qa_neck_xray.mjs <final.vrm> <qa_dir>` — 自动输出 `xray_neck.png`（抬头 22° 四格拆层：`ALL / Body / HeadHair+Face / Face`）、`neck_motion_qa.png`（8 视角颈颌极端角度近景）与 `hands_cuff_qa.png`（`Rest / Walk / VRMA_03` 手腕袖口近景）；
       - `node scripts/capture_charakuru_stage.mjs <final.vrm> <qa_dir> --verify-expressions` — 30 视角全身与动作/表情舞台实拍（`0` 控制台/WebGL 报错）。
     - 全部肉眼核验干净后再同步工作台并通知用户验收。
   - **终版无损轻量化与三视角零黑点门禁（`scripts/simplify_vrm_meshopt.mjs`）**：对导出通过的 VRM 运行 `node scripts/simplify_vrm_meshopt.mjs <in.vrm> <out_fast.vrm>`，在不经过 Blender 重导的前提下直接按 glTF 二进制完成：① 剥离大面积头发的 0 表情 Morph 负载（降 27×）；② 锁死正脸 `Face8K` + 13 组表情 + 前额刘海/麻花辫 + 双手；③ 对身体/后发/配饰执行开源 `meshoptimizer` 属性感知 + `LockBorder` 锁 UV 边界减面（**严格误差上限：身体 `0.0015`、头发 `0.0020`**，杜绝反面描边外壳扎出黑三角）+ 顶点缓冲紧缩（总面数降 ~3.7×、VRM 体积缩至 **`25–45 MB`**）；④ 完整保留头发/身体/配饰的青灰原画 MToon 彩色描边（仅关 `Face8K` 内脸描边防仰视额头/眉骨碎线）。随后在 Charakuru 实时 Three.js 视口**必截正面全身 + 背面长发 + 头顶俯视三视角**自检零黑三角、零花斑后再交付用户。
   - **Charakuru 2.0 全套 22 款贴合面片表情注入（可选，`scripts/add_face_cards_vrm.py`）**：运行 `python scripts/add_face_cards_vrm.py <in.vrm> <out.vrm> --sync-char-dir <char_dir>`，基于角色实际 3D `Face8K / Globe.L/R / HeadHair / LipOuter` 表面紧贴投射（`0.9–1.6 mm` 零悬浮），为 8 款替换眼自动在 `Globe.L/R + LashCollar.L/R` 添加真实收眼 Morph，为 4 款图形嘴与替换眼自动采样唇/颊肤色做 C2 柔羽融合，并将 `青脸` 投射至刘海后方额头皮肤，零损注入全部 22 款 `EA_card_*` 自定义表情（仅增加 ~1.7 MB，关闭时缩藏颅内）。
   - **终版物理零穿插与 MToon 质感说明**：旧版混合脚本 `patch_vrm_physics_and_mtoon.py` / `patch_vrm_reference_and_constraints.py` 已归档至 `scripts/legacy/`。当前主干统一由 `apply_pro_anime_mtoon.py`（唯一 MToon/天使环/描边出口）与 `bake_anime_npr_vrm.py`（SDF 与 NPR 遮罩嵌入）完成；若需交互式拖拽微调胶囊碰撞体，可直接导入开源 **Unity + UniVRM 1.0 (`com.vrmc.vrm`)** 在 Play Mode 中实时调参并重新导出 VRM 1.0。
   - **零几何损失精致三渲二资产升级与跨设备自适应渲染（`scripts/bake_face_sdf_blender.py` + `scripts/bake_anime_npr_vrm.py` + `assets/vrm-anime-npr.mjs`）**：
     1. **无条纹 16-bit 面部 SDF 烘焙**：调用 `blender -b --python scripts/bake_face_sdf_blender.py -- --vrm <Final.vrm> --out-dir <sdf_out> --baker-repo <Anime-Face-SDF-Baker>`，自动锁定脸部主 UV 层并过滤 UV 拉伸缝三角形（`span > 0.12`），输出零条纹的 16-bit 双通道（`R=右光 / G=左光 / B=脸部遮罩`）与通用灰度 Face SDF 贴图（支持同时导入 Blender / Unity / Unreal / Three.js）。
     2. **零损失资产内嵌与无损缓冲区压缩**：运行 `python scripts/bake_anime_npr_vrm.py --in <Final.vrm> --out <Final-NPR.vrm> --sdf <face_sdf_dual_16bit.png> --verify`，自动发现任意角色的脸/发/身/眼材质，**0 改动任何几何顶点位置（`0.000000 mm`）与 4K/8K 原图分辨率**：
        - 嵌入 3 张跨角色通用数据图到 glTF `extras`：`AnimeFaceSDF_Dual`、`AnimeBodyNPR_Mask`（`R=金边金属 / G=布料折痕内线 / B=高饱和丝绸`）、`AnimeHairStrand_Mask`（`R=发丝高光脊 / G=发丝暗槽 / B=高光起伏`）；
        - 对脸部做 65% 球面二次元法线平滑、无损提纯纯白眼白与虹膜通透度（可选微调嘴线与樱花下唇晕染），校准 MToon 彩色极细描边（`outlineLightingMixFactor = 0.78–0.80`、`0.00050–0.00060`，彻底消除白衣与银发上的杂乱黑线）与清透色相暗部；
        - 自动垃圾回收替换贴图后的孤儿 `bufferViews` 并执行 `--verify` 逐项核验。
     3. **通用 Three.js 自适应精致三渲二渲染管线（`assets/vrm-anime-npr.mjs`）**：
        - 在 `stage.mjs` 开启 `powerPreference: 'high-performance'` 并调用 `installAnimeNPR(gltf, vrm, stage)`，支持任意嵌入或不嵌入 SDF/遮罩的 VRM 1.0；
        - 采用高调清透正光（默认 `14°`、`58/42` 主补光比，彻底杜绝半黑半白斑驳）+ 解剖眼骨自校准 360° Face SDF + 暖樱花次表面散射 + 腮红 + 1/3 分辨率实时刘海阴影 + `GreaterDepth` 穿透眉睫 + 真实发丝天使环与发槽 + 金边金属/丝绸分层 + 零额外 Pass 菲涅耳边缘光（砍掉高耗时全身深度重绘）；
        - 兼顾满血画质与全设备流畅：高画质保留原生 `devicePixelRatio` + `4× MSAA` + `1/4` 分辨率两遍柔光 + **FXAA 轮廓护边与边缘保护 CAS 锐化**（绝不把斜边/金边/蕾丝锐化成锯齿）；检测到纯 CPU 软渲染（WARP/SwiftShader）或运行时帧率 `< 22 FPS` 时自动无缝切换单 Pass 流畅直出模式，同时在底部悬浮控制条提供一键开关、柔光、灰底与光向预览。

## 五、VRM 1.0 精雕手部嫁接、零穿模与原画级 MToon 通用流水线
0. **图生 3D 后一键嫁接精雕二次元手 + 手臂中轴自动居中（`scripts/graft_donor_hands.py`）**：
   - 图生 3D（混元/Tripo）生成的粘连或畸形手掌**无需手动雕刻、也无需单独出图**。在完成基础 CharaKit 绑骨后直接运行 `graft_donor_hands.py`：先将 `upper_arm -> lower_arm -> hand` 骨链自动居中到实际衣袖网格中心线（杜绝走路/摆臂手肘错位与袖口下沿偏心），再从 Charakuru 内置供体库 `D:\charakuru\assets\donor\weighted-body.blend`（`DonorBody_1`，2,088 顶点精雕二次元手 + 32 根指骨原生权重）按单手纯正交刚体 + 等比缩放直接写入身体 bmesh，并同步将 30 根目标指骨 1:1 对齐到供体指节（杜绝拇指/指节错位扭曲），自动采样手腕肤色 UV 并校验手部世界包围盒（`dist_to_wrist < 0.14m`）。
1. **静息态 BVH 长发防穿模外推（`scripts/clear_hair_body_bvh.py`）**：
   - 导出 VRM 前运行 `clear_hair_body_bvh.py`，自动按骨架 `hips -> neck` 高度建立身体/披肩/上衣精确 `BVHTree`，将所有穿入衣物表面的长发顶点沿身体外法线迭代外推至 `10 mm` 空气间隙，并对位移场做 4 轮保外推拉普拉斯平滑，使长发在正面、侧面、背面与走路动态下均顺滑贴合衣物外侧且无折痕。
2. **子骨对齐碰撞体（`scripts/patch_vrm_colliders.py`）**：自动读取 `upper_leg/lower_leg/upper_arm/lower_arm` 子骨局部 `translation` 生成精确沿骨胶囊，按全四元数世界矩阵执行零静息穿插校准（`rest_overlaps = 0`），并拆分 `HairBackColliders` / `HairSideColliders` / `SkirtFrontColliders` / `SkirtBackSideColliders` / `ArmSkirtColliders`。
3. **360° 纯 X 轴裙圈驱动（旧版脚本已归档 `scripts/legacy/patch_vrm_reference_and_constraints.py`）**：
   - 在 `hips` 单位坐标系下挂接 VRM 1.0 原生 `VRMC_node_constraint`（`rollAxis: "X"`），按整圈余弦衰减驱动裙根（`前 1.02 → 前侧 0.90 → 左右侧 0.50 → 后侧 0.16 → 后 0.0`），上中段覆于大腿与膝盖上方、最底端荷叶边保持 SpringBone 摆动，解决深蹲膝盖穿出且无侧边拉扯。（MToon 材质与描边参数统一由第 4 关 `scripts/apply_pro_anime_mtoon.py` 单一出口管理，不在此处重复覆盖。）
4. **不篡改动作原姿，从建模源头控制宽裙留白**：
   - 严禁在播放器中强行外展/篡改角色手臂动画姿态（会导致走路/摆臂僵硬不自然）。后续新角色在 **第 2 关建模阶段** 控制裙摆宽度与自然垂臂留白协调，第 4 关通过 `scripts/audit_vrm_full_gates.mjs` 全自动 6 门禁校验穿模、拉伸撕裂、深蹲覆罩与物理灵动度。
   - **裙底水密体通用规则**：混元/Tripo 宽裙水密体须将 `Z > 0.58m` 且距大腿骨轴 `> 0.082m` 的裙底内衬权重剥离回 `Skirt_* / hips`（保留膝盖以下真腿丝袜权重），且侧裙 `Skirt_L_01/R_01` 保持平滑过渡驱动桥 + 低刚度 SpringBone 并挂 `center = hips`；长发与飘带去掉 `center` 锁死（靠切动作单帧瞬移重置防炸发，而非用 `center = upperChest` 锁死物理）。（手腕与袖口连续性统一由 `scripts/graft_donor_hands.py` 的 11 cm 前臂内芯与 `sleeve_overlap >= 6.0 cm` 硬断言保障。）
5. **官方上游开源基准仓库（排障优先对照规范而非盲猜）**：
   - 协议与约束标准：`https://github.com/vrm-c/vrm-specification`（`VRMC_vrm` / `VRMC_springBone` / `VRMC_node_constraint` / `VRMC_materials_mtoon`）
   - Blender 导出内核：`https://github.com/saturday06/VRM-Addon-for-Blender`
   - 网页渲染与物理运行时：`https://github.com/pixiv/three-vrm`
   - 约束与物理参考实现：`https://github.com/vrm-c/UniVRM`
   - 面部 16-bit SDF 自动烘焙：`https://github.com/Timeless0720/Anime-Face-SDF-Baker`
   - Three.js 二次元三渲二参考：`https://github.com/ZaneAtega/Three-js-Anime-Shader`、`https://github.com/lilxyzw/lilToon`
