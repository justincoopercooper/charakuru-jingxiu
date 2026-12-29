# 第 2–4 关执行手册：身体美化、头身衔接与 VRM 1.0 交付

承接第 1 关封存的 Pass 4 表情头模，按 **第 2 关（身体独立美化）→ 第 3 关（头身无损衔接）→ 第 4 关（绑骨物理与 VRM 导出）** 顺序推进，每关确认锁版后再进入下一关。

---

## 一、第 2 关：身体独立美化与锁版

1. **混元 500k 高精原模输入（严禁 50k 开局，严禁 Instant Meshes / QRemeshify 重拓扑）**：
   - 准备身体 T-pose 四视图（双臂水平、双脚略开与胯同宽，**裙摆宽度留出自然垂臂通道**）+ 本机 8K 超分（`scripts/sr_views.py` 保留 8K 对照图并生成 `≤4096px / ≤10MB` 无损 WebP 上传），走混元 3D V3.6 **500k 高模档 + 4K 去光纹理**。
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
   - **静态长发防穿模（跨角色通用）**：仅取躯干后背碰撞壳（`|X| <= 0.155 × 身高` 且 `Y > 头心`，自动排除 T-pose 水平手臂），检测真正穿入后背/披肩的发区，用低频平滑位移场沿 `+Y` 做最小必要幅度轻抬（头顶、耳根及耳侧发区衰减至 `0`，同步更新 `Basis` 且保持 13 组 Shape Keys 不变）；保持耳侧垂发原本的前后舒展层次，手臂与耳侧发的避让交由第 4 关自然站姿与 SpringBone 碰撞球处理。
4. **验收与锁版**：
   - 渲染正/侧/背头身接缝图与左右肩特写并 `view_image` 复核（确认画风统一、零埋领、配饰贴合、后背与侧面袖口长发均顺滑无穿模），主文件用 `compress=True` 压缩保存，交付整身静态 `.blend`（支持用户手动微调）确认锁版。

---

## 三、第 4 关：开源绑骨、物理与 `<100 MB` VRM 1.0 交付

1. **骨架底座与权重传递**：
   - 以 Charakuru 工作台（`D:\charakuru`）的 VRM 1.0 标准人型骨架（双臂纯 X 轴水平 T-pose，按底座实际骨数自动映射全部存在的人型骨，含 `upperChest`、`toes` 与大拇指 `Metacarpal/Proximal/Distal`）为底座，通过表面最近邻投射将权重传递到 500k 原身，并清理身体网格上的眼骨残权；若个别小骨（如手指/拇指）出现 `0` 权重，直接在 Blender 内按骨段半径局部距离分配权重并归一化复验。
   - 将第 1 关头模整颗绑给 `Head` 骨、`OpenTopo | Globe.L/R` 绑给 `LeftEye / RightEye` 骨；**领结等贴身小件自动采样背后身体表面的骨骼权重**（杜绝转头/低头悬空）；对双手做**逐指独立权重隔离**（每根手指仅保留自身指骨链与同侧 `hand.L/R` 权重，清零相邻手指串扰与非手部杂权重，强校验 `zero_weight == 0 && cross_finger_bleed == 0 && stray_non_hand_spikes == 0`）；Blender/VRM 先算 Shape Keys 再叠骨骼，13 组表情自动完整保留。
2. **独立裙摆/长发/飘带物理骨链与 Charakuru 原生碰撞体**：
   - **裙摆去大腿撕裂**：在 `hips` 下沿裙周建 8 条独立裙摆骨链（每条 3 节），将裙摆外层顶点权重平滑移出 `upper_leg.L/R`、分配给 `hips + 裙骨链`（大腿/丝袜保持原生腿骨权重），彻底消除屈膝时裙摆撕裂；
   - **长发与飘带连续权重**：在 `head` 下建后发/侧发及大蝴蝶结飘带骨链，对全部动态发区使用**统一连续 3D 高斯权重场**（零硬切界，杜绝摆动拉丝），脸/眼/口/刘海保持 `head` 100% 刚性；
   - **复用 Charakuru 原生脚本**：先添躯干/肩臂碰撞体（`HairBackColliders` 与 `HairSideColliders` 独立分组），再依次调用 `D:\charakuru\scripts\spring-setup.py` 与 `D:\charakuru\scripts\apply-skirt-colliders.py`；长裙角色额外在 `Skirt/legs` 补齐 `lower_leg.L/R` 小腿胶囊与侧裙 `ArmSkirtColliders` 前臂/手部碰撞体，防止大动作屈膝小腿/脚尖穿裙与摆臂穿裙。
3. **Cycles `EMIT` 无损烘焙 MToon、单 UV 合并、13 组表情映射与稀疏压缩导出**：
   - 头模头发/身体走 Cycles `EMIT` 烘焙到 4K MToon，头模正脸/眼眶/唇部保留原生 `Front8K` 贴图，**导出 VRM 前将 `Face8K` 材质面片的 `Front8K` UV 坐标写入主 UV 层（`TEXCOORD_0`）并删除多余 UV 层**，确保 glTF 导出后正脸 UV 100% 精准；
   - MToon 材质按 Charakuru Three.js 场景光照（`Hemisphere 2.2 + Directional 2.2`）将亮面 `baseColorFactor` 标定至 `0.74`、`shadeColorFactor` 设为柔焦阴影（`0.76–0.86 × 0.74`）、`emissiveFactor` 归零、`outlineWidthMode = "none"`；
   - 映射 13 组 `VRMC_vrm` 1.0 Expressions（`override_blink / override_mouth` 互斥），清零非脸部发丝的形变漂移；
   - 导出 VRM 1.0 后运行 `python scripts/gate4_rig_vrm.py --optimize in.vrm out_compact.vrm --sync-char-dir <角色目录>`，自动转为 glTF 稀疏 morph targets、剔除 MToon 无需的法线 morph、压缩不透明大图并按 `path` 去重同步回工作台。
4. **实机物理与工作台 Three.js 终检交付**：
   - 导出前确保所有物理骨链的静态初始节点与绑定碰撞体保持正间隙（`dist >= radius + hitRadius + 0.006 m`，零初始穿插），阻尼 `dragForce = 0.72–0.78`、刚度根部高末端渐降，防止急蹲/急跳时 Verlet 物理 180° 翻转坍缩；
   - **手部拓扑前置门禁（开源成熟做法）**：第 2 关身体入关前即检测指缝粘连（`fused_shaft_tris > 20`）；若 AI 生成的手是并指三角汤，不事后硬切，直接在腕部截断**嫁接干净的开源/CC0 二次元张指手模**（`Bridge Edge Loops` 缝合手腕并按 85 分位对齐肤色），从根源保证握拳/兰花指不变形；
   - 运行统一 5 层自纠察门禁 `python scripts/gate4_rig_vrm.py --audit <out_compact.vrm> --vrma-dir <vrma_dir>`（13 秒自动检查渲染/Mipmap、手部拓扑与权重、碰撞体静态零穿插、13 表情线性、`audit_vrma_physics.mjs` 全动作 60 Hz 物理及 `KneeClip` / `HandInSkirt` 真实空间穿透）；
   - **终版无损轻量化与三视角零黑点门禁（`scripts/simplify_vrm_meshopt.mjs`）**：对导出通过的 VRM 运行 `node scripts/simplify_vrm_meshopt.mjs <in.vrm> <out_fast.vrm>`，在不经过 Blender 重导的前提下直接按 glTF 二进制完成：① 剥离大面积头发的 0 表情 Morph 负载（降 27×）；② 锁死正脸 `Face8K` + 13 组表情 + 前额刘海/麻花辫 + 双手；③ 对身体/后发/配饰执行开源 `meshoptimizer` 属性感知 + `LockBorder` 锁 UV 边界减面（**严格误差上限：身体 `0.0015`、头发 `0.0020`**，杜绝反面描边外壳扎出黑三角）+ 顶点缓冲紧缩（总面数降 ~3.7×、VRM 体积缩至 **`25–30 MB`**）；④ 完整保留头发/身体/配饰的青灰原画 MToon 彩色描边（仅关 `Face8K` 内脸描边防仰视额头/眉骨碎线）。随后在 Charakuru 实时 Three.js 视口**必截正面全身 + 背面长发 + 头顶俯视三视角**自检零黑三角、零花斑后再交付用户。
   - **Charakuru 2.0 全套 22 款贴合面片表情注入（可选，`scripts/add_face_cards_vrm.py`）**：运行 `python scripts/add_face_cards_vrm.py <in.vrm> <out.vrm> --sync-char-dir <char_dir>`，基于角色实际 3D `Face8K / Globe.L/R / HeadHair / LipOuter` 表面紧贴投射（`0.9–1.6 mm` 零悬浮），为 8 款替换眼自动在 `Globe.L/R + LashCollar.L/R` 添加真实收眼 Morph，为 4 款图形嘴与替换眼自动采样唇/颊肤色做 C2 柔羽融合，并将 `青脸` 投射至刘海后方额头皮肤，零损注入全部 22 款 `EA_card_*` 自定义表情（仅增加 ~1.7 MB，关闭时缩藏颅内）。
   - **终版物理零穿插校准与 MToon 质感增强（`scripts/patch_vrm_physics_and_mtoon.py`）**：运行 `python scripts/patch_vrm_physics_and_mtoon.py <in.vrm> <out.vrm> [--sync-char-dir <char_dir>]`，按真实 4×4 四元数世界矩阵审计并确保全部物理链静息态 `rest_penetrations = 0`（侧发碰撞组保持头/颈/胸 + 前臂/手部，手部与前臂裙摆碰撞半径收紧至 `4.2–4.4 cm` 防止摆手撞凹外套，后发/侧发/飘带分别锚定 `upperChest` / `head` 参考骨并配渐变刚度阻尼）；同时可选注入原生 VRM 1.0 MToon 流动天使环头发 MatCap、金属饰品 MatCap 与柔和边缘 Rim 光（网页及各 VRM 软件通用，且保持 `Face8K` 纯净匹配 22 面片）。若需进一步交互式拖拽微调胶囊碰撞体，可直接导入开源 **Unity + UniVRM 1.0 (`com.vrmc.vrm`)** 在 Play Mode 中实时调参并重新导出 VRM 1.0。

## 五、VRM 1.0 精雕手部嫁接、零穿模与原画级 MToon 通用流水线
0. **图生 3D 后一键嫁接精雕二次元手 + 手臂中轴自动居中（`scripts/graft_donor_hands.py`）**：
   - 图生 3D（混元/Tripo）生成的粘连或畸形手掌**无需手动雕刻、也无需单独出图**。在完成基础 CharaKit 绑骨后直接运行 `graft_donor_hands.py`：先将 `upper_arm -> lower_arm -> hand` 骨链自动居中到实际衣袖网格中心线（杜绝走路/摆臂手肘错位与袖口下沿偏心），再从 Charakuru 内置供体库 `D:\charakuru\assets\donor\weighted-body.blend`（`DonorBody_1`，2,088 顶点精雕二次元手 + 32 根指骨原生权重）按单手纯正交刚体 + 等比缩放直接写入身体 bmesh，并同步将 30 根目标指骨 1:1 对齐到供体指节（杜绝拇指/指节错位扭曲），自动采样手腕肤色 UV 并校验手部世界包围盒（`dist_to_wrist < 0.14m`）。
1. **静息态 BVH 长发防穿模外推（`scripts/clear_hair_body_bvh.py`）**：
   - 导出 VRM 前运行 `clear_hair_body_bvh.py`，自动按骨架 `hips -> neck` 高度建立身体/披肩/上衣精确 `BVHTree`，将所有穿入衣物表面的长发顶点沿身体外法线迭代外推至 `10 mm` 空气间隙，并对位移场做 4 轮保外推拉普拉斯平滑，使长发在正面、侧面、背面与走路动态下均顺滑贴合衣物外侧且无折痕。
2. **子骨对齐碰撞体（`scripts/patch_vrm_colliders.py`）**：自动读取 `upper_leg/lower_leg/upper_arm/lower_arm` 子骨局部 `translation` 生成精确沿骨胶囊，按全四元数世界矩阵执行零静息穿插校准（`rest_overlaps = 0`），并拆分 `HairBackColliders` / `HairSideColliders` / `SkirtFrontColliders` / `SkirtBackSideColliders` / `ArmSkirtColliders`。
3. **360° 纯 X 轴裙圈驱动 + 原画级 MToon（`scripts/patch_vrm_reference_and_constraints.py`）**：
   - 在 `hips` 单位坐标系下挂接 VRM 1.0 原生 `VRMC_node_constraint`（`rollAxis: "X"`），按整圈余弦衰减驱动裙根（`前 1.02 → 前侧 0.90 → 左右侧 0.50 → 后侧 0.16 → 后 0.0`），上中段覆于大腿与膝盖上方、最底端荷叶边保持 SpringBone 摆动，解决深蹲膝盖穿出且无侧边拉扯。
   - 针对明亮舞台光校准 MToon：启用分材质极细彩色描边（脸 `0.0010`、发 `0.0013`、衣 `0.0011`，眼口睫关闭），拉出冷调二分阴影与通透肤色。
4. **不篡改动作原姿，从建模源头控制宽裙留白**：
   - 严禁在播放器中强行外展/篡改角色手臂动画姿态（会导致走路/摆臂僵硬不自然）。后续新角色在 **第 2 关建模阶段** 控制裙摆宽度与自然垂臂留白协调，第 4 关通过 `audit_vrma_physics.mjs` 检测 `KneeClip` 与 `HandInSkirt`。
   - **袖口与裙底水密体通用规则**：嫁接 `DonorBody_1` 手部时，袖口内侧手腕顶点必须锁 `100% lower_arm` 并径向微收 `0.76x`（杜绝弯腕时手腕顶穿袖口）；混元/Tripo 宽裙水密体须将 `Z > 0.58m` 且距大腿骨轴 `> 0.082m` 的裙底内衬权重剥离回 `Skirt_* / hips`（保留膝盖以下真腿丝袜权重），且侧裙 `Skirt_L_01/R_01` 保持全段低刚度 SpringBone（`0.42 -> 0.28`）并挂 `center = hips`、`Hair` 挂 `center = upperChest`，让手部靠近时侧裙自然让位、切动作不炸发。
5. **官方上游开源基准仓库（排障优先对照规范而非盲猜）**：
   - 协议与约束标准：`https://github.com/vrm-c/vrm-specification`（`VRMC_vrm` / `VRMC_springBone` / `VRMC_node_constraint` / `VRMC_materials_mtoon`）
   - Blender 导出内核：`https://github.com/saturday06/VRM-Addon-for-Blender`
   - 网页渲染与物理运行时：`https://github.com/pixiv/three-vrm`
   - 约束与物理参考实现：`https://github.com/vrm-c/UniVRM`
