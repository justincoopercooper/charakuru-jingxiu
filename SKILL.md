---
name: charakuru-jingxiu
description: Charakuru 精修全流程技能（原 charakuru-jianmo）：把 Charakuru 工作台与 3d-jianmo 的 Blender 精修结合起来，按四关独立锁版协议（第 1 关头部全流程 → 第 2 关身体独立美化 → 第 3 关头身无损衔接 → 第 4 关绑骨物理与 VRM 1.0 交付）高效打造高还原二次元 VRM。
---

# Charakuru × 3D 建模精修（四关独立锁版闭环版）

本技能融合 **`3d-jianmo`（8K 超分四视图 / 混元 500k 高模 / 全视角精修 / 赛璐璐 Toon 美化）** 与 **`Charakuru`（工作台 / 51 骨绑骨 / 物理 / VRM 1.0 协议）**，以已实测跑通的最新成功流程为唯一标准，彻底清除历史旧路线与矛盾条款。

## 零、四关独立锁版总协议（一关一验收，禁止越关盲跑）

只要用户提出新建或精修某个角色，**必须严格按以下 4 大独立关卡推进，每一关由用户确认过关并封存母版后，才允许进入下一关**：

| 关卡 | 核心任务（复用成熟管线，不手搓） | 过关硬门禁（用户点头才进下一关） | 预计耗时 |
| :--- | :--- | :--- | :--- |
| **第 1 关：头部全流程** | 原设四视图 + 超分 → 混元 500k → Pass 1–2 中性精修锁版 → Pass 3 无刘海 8K 开窗 → Pass 4 VRoid 切向滑移 + 3D 唇腔表情 + `<100 MB` 无损瘦身 | 全 6 视角（`0°/±38°/+60°/±90°`）表情板验收通过、`reset_err_mm = 0.0` → **封存头模** | Pass 1–2 约 15–25 分钟；Pass 3+4 约 2.5 分钟 |
| **第 2 关：身体独立美化** | 身体 T-pose 四视图 + 超分 → 混元 500k 原高模（**禁全件 Instant Meshes**）→ `multiview_batch.py` 四视图校形 → `lida_model_toon.py` 逐部位赛璐璐配色与细描边（**色温/画风严格对齐第 1 关头模**） | 身体四视图实渲由用户确认“和头模在同一个二次元维度、精致度达标” → **封存身体** | ~15–20 分钟 |
| **第 3 关：头身无损衔接** | 头部自定义节点材质走 Cycles `EMIT` 无损烘焙桥接（**严禁拆节点/改色，转前后 `0°` 像素差 `MAE <= 5/255`**）→ 配饰去重（严禁重复叠放头模已自带发饰）→ 颈口对齐（下巴清晰露出领口上方） | AI 当场 `view_image` 自检 + 交付干净 `.blend` 与正/侧/背接缝图由用户确认（支持用户进 Blender 手动微调）→ **封存整身静态母版** | ~5–10 分钟 |
| **第 4 关：绑骨、物理与 VRM 1.0 交付** | 复用开源 Charakuru 51 骨底座 + 500k 表面投权与零权重自动修复 + Lida-V 30 指握拳/裙摆防穿模 + SpringBone + 稀疏/压缩导出 `<100 MB` VRM 1.0（满足工作台 128 MB 限制） | 放松站姿（双臂垂于裙外）/ T-pose / 挥手 / 转头 / 屈膝 + 工作台实机拉表情过关 → **交付并同步工作台** | ~15–25 分钟 |

- **母版与副本严格分离**：每一关在独立工作目录操作，绝不覆盖上一关封存母版或已通过的正式 `.vrm`。
- **高效执行与防盲跑铁律**：
  1. **严禁**启动 `skill-creator` 或规则审查子代理，也**严禁**对同一个 `.blend` 派多个子代理互相通信内耗；
  2. **严禁**反复重读已读技能、新建 `r3/r4/r5/r6/r7` 碎目录或逐轮重写基础脚本；
  3. **每次渲染出验收图后必须第一时间 `view_image` 肉眼核对**：只要出现材质变色、头发断层、埋领、穿模黑条或悬空配饰，**立刻硬停修通**，严禁带着明显视觉硬伤继续往下绑骨或导出 VRM；
  4. **每个新角色必开全新干净会话**，不拖上百 MB 老上下文。

---

## 一、第 1 关：头部全流程（已实测验证的唯一标准路线）

### 1.1 源头高清四视图与混元 500k 高模
- **头部四视图（正/左/右/背）**：带完整头发与真实二次元五官（裁紧头肩提高瞳距占比，保留清晰块面刘海，减少 1px 极细孤立杂毛），经本机 Real-ESRGAN 动漫超分（`scripts/sr_views.py`），并留存 1 张 4K/8K 高清正脸图供 Pass 2/3 使用。
- **混元 3D V3.6 高模直出**：多视图 + `500k` + 开启纹理生成 + `8K PNG`（**严禁点低模拓扑**）；Blender 色彩管理固定 `Standard`（**禁用 `AgX`**）。

### 1.2 Pass 1–2：全视角中性精修与锁版（详见 [fast-neutral.md](references/fast-neutral.md)）
- **Pass 1（`scripts/multiview_batch.py` / `scripts/pass1_shape.py`）**：单次 Blender 启动渲染 `0°/±90°/180°/±38°` 与正面灰模，输出 `multiview_board.png`、`multiview_diff_board.png`、`head_profile_diff_board.png` 与 `multiview_report.json`（含 `auto_flags`）。全视角对等还原，形体调整合并为最多 2 个身份键（`Face_Shape` + `Feature_Fit`）。
- **Pass 2（`scripts/pass2_face_reproject.py`）**：内置前向 BVH 射线掩码 + `neutral_texels.lookup` 独占纹素 8K 回写 + `fill_mask_holes_hops=2` 补洞 + `uv_seam_inpaint_px=1`，一次输出 `eye_1to1_compare.png`、`face_zones_1to1.png`、`oblique_1to1_qa.png` 与 `pass2-report.json`（`reproject_front_bangs` 默认关闭防刘海错位串色）。
- **自检与锁版**：AI 必查 `auto_flags` 与全部 4 张验收图（最多内部迭代 3 轮）；若 `±38°` 斜视暴露混元物理厚睫毛“屋檐”或几何竖痕，不空转死脸贴图，直接锁版中性母版（见 [neutral-gate.md](references/neutral-gate.md)）交由 Pass 3 挖除重构。每次局部修改跑 `scripts/regression_guard.py`（3 秒校验外部顶点位移 `<= 0.5 mm`）。

### 1.3 Pass 3：1.5 分钟 8K 无刘海开窗 + 连贯超分头发（`scripts/pass3_open_topology.py`）
- **严禁用 OpenCV 颜色阈值硬抠刘海，也严禁用代码手画假睫毛/圆拱眼皮！**（黑/棕/金/粉/银任意发色全通用）：
  1. **无刘海纯净 4K 脸图（~35 秒）**：用 `gpt-image-playground` / `codex-image2` 对 `face_8k_raw.png` 做 1 次定点去刘海编辑（`--stage prompt`），再跑 `--stage align` 双目亚像素 `ECC` 对齐 + 脸颊肤色增益对齐（上脸用无刘海纯净图，下脸鼻嘴 100% 保留原画 8K）；
  2. **99.4% 保真流形开窗 + 保留整头连贯发丝贴图（~40 秒）**：保留 99.4% 原头模且外部顶点 `0.0 mm` 零漂移；`Basis` 与 `Face_Shape` 同步增量压平眉/双眼皮凸脊（`<= 4.5 mm`）；焊死同心四边面 `Orbit.R/L` 眼圈与闭合嘴缝；内嵌 `1.35 mm` 极坐标 8K 光滑眼球（排描边）+ `Linear` 睫毛尖透明片；脸皮区域赋予 `Front8K | Seamless InnerFace`，**前/侧发默认保留整颗头从头顶到刘海发梢 100% 连贯的超分原发丝贴图（`slot 0`）+ 尖端细描边降权，禁止默认把局部刘海替换成无发丝纯色块（`use_procedural_front_hair` 默认关闭，彻底根除刘海横向矩形拼接断层）**。

### 1.4 Pass 4：~1 分钟一键 VRoid 切向滑移表情 + 水密唇腔 + `<100 MB` 无损瘦身（`scripts/pass4_expressions.py`）
- **唯一锁定主力表情脚本**：`python scripts/pass4_expressions.py --config <pass3_job.json> --prefix pass4_v1 --boards`（详见 [expressions.md](references/expressions.md)）。
- 核心特性：① **VRoid 浅弧微凹眼球内收 `2.85 mm`** + 眼眶暗封边 + 沿眼眶弦面**纯切向滑移**（根除 `±60°/±90°` 侧视露洞、前凸屋檐与半闭穿模）；② **焊接 UV 缝统一形变** + 自动收细睫毛上沿闭眼线 + `LashCollar` 闭眼后收 `-0.14 mm`；③ **3 环水密内卷 3D 唇厚边 + 无缝深腔口腔 + 独立 3D 弧形上牙/舌头** + 下颌铰链微落；④ **默认开启无损 `<100 MB` 自动瘦身封箱**（合并 `Face_Shape` 进 `Basis`，仅保留 13 组干净 VRM 1.0 表情键 `blink / blinkLeft / blinkRight / happy_soft / happy_closed / sad / angry / surprised / aa / ih / ou / ee / oh`，清理死节点与隐藏旧备份，100% 保留 `Front8K` 原分辨率，成品自然控制在 `60–95 MB`）；⑤ 自动校验 `reset_err_mm = 0.000000` 并输出全 6 视角验收板。
- **第 1 关封存**：用户确认 Pass 4 6 视角表情板后，封存该紧凑 `.blend` 为只读头部母版。

---

## 二、第 2 关：身体独立美化与锁版（禁止带着混元毛坯身体直接拼头）

详见 [身体美化、头身衔接与 VRM 交付指南](references/body-rig-vrm.md) 第一节：
1. **保真高模输入**：身体 T-pose 四视图（双脚略开与胯同宽、双臂纯水平）→ 混元 3D V3.6 `500k` 开启纹理直出，**直留混元原始高模与原生 4K/8K 贴图，严禁对全身跑 `Instant Meshes`**（会洗残十指、荷叶边与金边）。
2. **身体四视图校形**：复用 `scripts/multiview_batch.py`（全包围盒构图，传入身体 `front/left/right/back` 参考图），1–2 轮内校准比例、肩宽、袖长与裙摆。
3. **身体二次元赛璐璐美化（硬门禁）**：色彩管理强制 `Standard`；调用 `3d-jianmo/scripts/lida_model_toon.py` 对照原画与第 1 关头模色温，对白衣、裙摆、金边、丝袜、皮肤**逐部位配置赛璐璐亮暗阶与精致细描边**，彻底消除混元写实灰暗塑料感，确保身体与头模处于**同一个二次元画风维度**。
4. **第 2 关封存**：输出美化后的身体正/左/右/背四视图实渲，**由用户确认身体过关并封存**后，才允许进入第 3 关。

---

## 三、第 3 关：头身无损衔接与配饰去重（先看图确认，再进绑骨）

详见 [body-rig-vrm.md](references/body-rig-vrm.md) 第二节：
1. **头部材质无损桥接红线（严禁拆节点改色！）**：
   - Pass 3/4 头模包含复杂自定义节点树，而 Charakuru `mtoon-export.py` 只认单 `Principled BSDF` + 单张 UV 贴图；
   - **严禁**删除头模原节点连线、**严禁**对 `ColorRamp` 取平均值涂成纯色块、**严禁**随机抓 `images[0]` 塞给 `Principled BSDF`；
   - 转 VRM/MToon 前必须走 **Cycles `EMIT` 无损烘焙**（把所见即所得画面原封不动印成单张贴图再接 MToon），并强制跑**转换前后 `0°` 正面像素差检测（`MAE > 5/255` 立刻脚本报错熔断）**。
2. **配饰去重铁律**：只挂载头模/身体上**确实缺失**的独立配饰；头模已自带的发饰/蝴蝶结/发夹**严禁重复叠放**，严禁手写魔数坐标让配饰悬空。
3. **头身对齐与人工把关门禁**：测旧头包围盒删旧头（禁放宽 X 误伤双手），按头颅上 38% 对齐颈心，确保**下巴与嘴唇清晰完整露出衣领上方、零埋领、零穿插**。
4. **第 3 关封存**：立刻渲染正/侧/背头身接缝图并当场 `view_image` 自检，同时交付干净的整身静态 `.blend` 给用户肉眼确认（支持用户直接在 Blender 中手动微调头身高度与配饰位置）。**用户未点头前，严禁进入第 4 关绑骨与导出 VRM。**

---

## 四、第 4 关：开源绑骨、物理与 `<100 MB` VRM 1.0 交付

详见 [body-rig-vrm.md](references/body-rig-vrm.md) 第三至四节：
1. **复用成熟开源工具链（不纯靠代码手搓）**：以 Charakuru 工作台（`D:\charakuru`，端口 `8767`）51 骨 VRM 1.0 人形骨架为主底座（双臂纯 X 轴水平 T-pose），将权重投射至 500k 原身并自动局部修复任何手指/拇指 0 权重；头模整体绑 `Head`、`OpenTopo | Globe.L/R` 绑 `LeftEye/RightEye`（13 组表情 100% 原封不动保留）；借用 `3d-jianmo` 的 30 指握拳与裙摆防穿模碰撞体补强。
2. **SpringBone + VRM 1.0 表情映射 + `<100 MB` 体积控制**：配置长发/裙摆/飘带防穿模 SpringBone，正式映射 13 组 `VRMC_vrm` 1.0 Expression（配齐 `overrideBlink / overrideMouth`），并通过稀疏 morph targets / 合理贴图压缩将最终 `.vrm` 控制在 **`< 100 MB`**（满足 Charakuru 工作台 `128 MB` 预览上限）。
3. **一次性实机验收交付**：渲染 **`默认放松站姿（双臂自然垂于裙外）/ T-pose / 挥手 / 转头 / 屈膝`** + 导出 `.vrm` 实机表情驱动图，全部 `view_image` 自检过关后交付 `.blend` / `.vrm` 并规范同步回 Charakuru 工作台。

> 制作参考：`Lida-V/3DCharaMakeSkills-Lida` 与本地 `charakuru-custom-workflow`、`3d-jianmo` 工具链。
