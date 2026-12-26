# 高质量 3D 表情制作与全视角验收指南（Pass 3 + Pass 4 实测锁定版）

> 前置条件：中性头模已完成全视角（正/左/右/背/斜视）高还原并锁版，所有开窗与表情制作均在独立的 `motion/` 副本中进行，绝不反向覆盖中性母版。

## 一、Pass 3：1.5 分钟 8K 还原局部开眼开嘴 + 无限锐利赛璐珞头发（`scripts/pass3_open_topology.py`）

1. **严禁手画假睫毛/圆拱眼皮，严禁 OpenCV 颜色阈值抠刘海**（发色无关、跨角色通用）：
   - **Step 1（35 秒）**：用 `gpt-image-playground` / `codex-image2` 对正脸 8K 裁图做 1 次定点去刘海编辑（`--stage prompt`），再跑 `--stage align` 双目亚像素 `ECC` 对齐 + 脸颊肤色增益对齐，生成零接缝 4K `Front8K_InnerFace.png`（下脸鼻嘴严格限宽保留原画 8K，防止 2D 下颌线串色）。
   - **Step 2（36 秒）**：保留 **99.4% 原高模网格与外部顶点 `0.0 mm` 零漂移**（`regression_guard.py` 3 秒门禁），仅增量压平混元 3D 眉/双眼皮凸起脊（`<= 4.5 mm`）；按原画杏眼轮廓开窗并焊死同心四边面眼圈 `Orbit.R/L` + 闭合嘴缝 `Lips`；内嵌极坐标补全 8K 光滑眼球 `Globe.R/L`（排描边）+ 锐利 `Linear` 插值 8K 睫毛套 `LashCollar.R/L`；
   - **Step 3（3D 刘海彻底告别 UV 模糊）**：纯 3D 网格二面角 + 阶梯深度洪泛（`classify_face_vs_hair_by_diff_and_depth`）自动分离脸皮与立体刘海（含眉上额头种子 + 金发饰色彩保护）；前/侧发改用自动取色的**法线驱动 2 阶赛璐璐 MToon 着色器**，且在 `FrontHair` 槽紧后方配对插入 `ToonInk`（确保 `Solidify material_offset = +1` 描边生效）。

## 二、Pass 4：6 秒一键 VRoid/米哈游规范拓扑升级与 3D 表情（`scripts/pass4_expressions.py`）

**三路并行赛马实测结论（禁止再走已证伪老路）**：
- ❌ **淘汰路线 A（原样凸眼球上硬推深度公式 / `1/0.18` 放大）**：侧视 `±60° / ±90°` 闭眼向前凸出 5–8 mm 并撕出白洞、双眼皮锯齿。
- ❌ **淘汰路线 B（直接拿 Charakuru `skin-blink-mask` 套未收凸眼球与单层唇缝）**：`Blink 100%` / `happy_closed` 紫瞳微漏、外眼角叠乱，单层唇缝张嘴有 UV 裂点与灰薄边。
- ❌ **淘汰路线 C（不收眼球凸度仅靠 `head2vrm` 球心骨旋转）**：全闭眼紫瞳穿出、下颌骨大转角导致 `+90°` 侧脸下巴下坠过猛。
- ✅ **唯一胜出并固化主力（`scripts/pass4_expressions.py` — VRoid / 米哈游规范）**：
  1. **VRoid 浅弧微凹眼球内收 + 纯切向滑移**：将 `Globe.R/L` 柔和内收至眼眶弦面后方 `2.85 mm`（保留 `2.40 mm` 柔和弧度，正视/`±38°` 与原画 100% 一致），给 `Orbit.R/L` 焊上 92 顶内折暗封边；眼睑沿真实眼眶曲面**纯切向滑移**，彻底消除 `±60° / ±90°` 侧视露洞、前凸屋檐与 `25/50/75/100%` 半闭穿模。
  2. **焊接 UV 缝统一形变 + 纤细二次元闭眼线**：将分裂 UV 顶点按 3D 唯一坐标焊接后再做平滑与形变，彻底杜绝 UV 缝撕裂与眼皮噪点；自动从 `Front8K_InnerFace.png` 识别睫毛上沿 `y_lash_top` 与双眼皮褶皱线 `y_crease`，闭眼/笑眼时上睫毛自然收细至 ~48% 纤细笔触、舒缓 `︶` 弧线与外眼角尾顺滑收拢、`LashCollar` 后收 `-0.14 mm` 避免外眼角叠厚，纯肤色区做 C2 五次平滑拉伸。
  3. **水密 3D 内卷唇腔 + 独立 3D 弧形上牙与粉红舌头**：从 52 顶 `Lips` 边界向内挤出 3 环柔和唇色内卷厚边（~3.45 mm）并无缝缝合 6 环深腔口腔与后盖（`boundary_edges = 0`），内藏独立 3D 弧形白上牙 `OpenTopo | UpperTeeth` 与粉红舌头 `OpenTopo | Tongue`，配合下颌铰链微落，正视与 `±38° / +60° / ±90°` 全部立体自然。
  4. **一键命令行调用**（构建仅 ~6 秒，含 6 视角渲染与拼板约 50 秒）：
     ```powershell
     # 构建 Pass 4 .blend + 0% 归位校验 + 全 6 视角与 15 表情验收板
     python scripts/pass4_expressions.py --config <pass3_job.json> --prefix pass4_v1 --boards
     # 仅构建并校验归位（约 6 秒）
     python scripts/pass4_expressions.py --config <pass3_job.json> --no-render
     ```
  5. **完整 VRM 1.0 键表**：同时写入原子部位键（`blink_L/R`、`happy_eye_L/R`、`brow_*`、`*_mouth`）与 VRM 1.0 单滑块便捷键（`blink`、`blinkLeft`、`blinkRight`、`happy_soft`、`happy_closed`、`sad`、`angry`、`surprised`、`aa`、`ih`、`ou`、`ee`、`oh`），并强制校验 `reset_err_mm < 0.001 mm`（实测 `0.000000 mm`）。

## 三、全 6 视角硬验收门禁（缺一不可）

每次生成必须亲自高分查看自动产出的 **2 张验收板**（强制使用递增版本号 `--prefix pass4_vN` 避开 IDE 缓存）：
1. **`<prefix>_multiview_board.png`（5 表情 × 6 视角：`0° / +38° / -38° / +60° / +90° / -90°`）**：
   - `Neutral`：与锁版 Pass 3 100% 一致，上牙与舌头 0% 不可见；
   - `Blink 50%`：全 6 视角自然半闭、零紫瞳穿模、零前凸；
   - `Blink 100%` & `happy_closed (^ ^)`：正视线条纤细舒缓、外眼角干净，`+60° / ±90°` 侧视完全贴合面部轮廓（**零露洞、零前凸屋檐**）；
   - `Open Mouth aa`：全 6 视角可见水密内卷唇边、白色上牙与珊瑚粉舌头，无下巴裂点。
2. **`<prefix>_front_sheet.png`（正视全部 15 项表情）**：核对 `blink 25/50/75/100%`、`happy_soft / happy_closed / sad / angry / surprised`、`aa / ih / ou / ee / oh` 全部清晰自然且 0% 扯动 3D 立体刘海。
