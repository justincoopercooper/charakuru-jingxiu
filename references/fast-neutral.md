# 四视图批处理与自主闭环指南（头部 + 身体通用）

本指南对应固定脚本 `scripts/multiview_batch.py`（兼 `pass1_shape.py`）与 `scripts/pass2_face_reproject.py`。两者均可在 Blender 4.5 / 5.3+ 后台直接运行（零外部 Python 依赖，仅用 Blender + NumPy），自动兼容 `BLENDER_EEVEE` / `BLENDER_EEVEE_NEXT`。先读[部件契约](part-contract.md)：Pass 1 工具可分别用于头部和身体的独立输入，Pass 2 仅处理头部，不对拼合整模重投。

## 一、Pass 1：四视图同框提取与形体校准（`multiview_batch.py`）

**覆盖当前分件提供的四视图参考（`front / left / right / back`，有 `left38 / right38` 参考一并比对）。** 一次 Blender 启动完成：多视角渲染（`0° / 90° / -90° / 180°` + `±38°` + 正面灰模）+ 参考图自动前景裁切配准 + 三排同框差值板（`multiview_board.png`）+ **逐视角红热力图质检板（`multiview_diff_board.png`：每行含红/绿状态条 + 参考图 + 对应模型渲染 + 像素误差红热力图）** + 量化报告（`multiview_report.json`，含逐视角 `silhouette_iou / fg_rgb_mae / fg_high_diff_pct` 与 `auto_flags` 自动告警）。斜视参考可选，但 Pass 3 后实际拍摄的正面、左右 `38°`、低角度眼眉均为[中性门禁](neutral-gate.md)必查。

> **重要构图提示**：传入独立身体或含完整长发的头部分件参考四视图时，**不要传入只拍大头特写的 `camera`（可省略 `camera` 走 `auto_bounds` 全包围盒构图）**，确保渲染构图与当前分件的参考四视图范围一致，避免比例失配。

```powershell
& 'E:\steam\steamapps\common\Blender\blender.exe' -b --factory-startup --python-exit-code 1 -P scripts/multiview_batch.py -- work/pass1.json
```

JSON 示例（路径相对 JSON 所在目录解析，也可填绝对路径）：

```json
{
  "blend": "outputs/Char-Raw.blend",
  "out_dir": "work/pass1",
  "out_blend": "work/pass1/Char-Pass1.blend",
  "head": "Head_Mesh",
  "target_meshes": ["Head_Mesh", "Ribbon_L", "Ribbon_R"],
  "camera": "Portrait",
  "render_size": 2048,
  "samples": 16,
  "include_oblique": true,
  "clay_front": true,
  "consolidate_keys": true,
  "purge_unused_images": true,
  "references": {
    "front": "refs/front.png",
    "left": "refs/left.png",
    "right": "refs/right.png",
    "back": "refs/back.png"
  }
}
```

- **头部四向分区检查**。Pass 1 先按[逐向核对表](neutral-gate.md)查看整头和可见五官。另裁正面下颌、左右侧的眉眼至颏部 1:1 图，保留耳发交界。侧面同时看内部虹膜、眼睑与外剪影，避免长发占满画面掩盖五官偏差。自动裁框若截断鼻尖、发尾或取到发丝，按实拍重裁。对齐时固定等比尺度，记录基准点，不横向拉伸。只有投影、姿态和尺度可比时才量毫米偏差，超过 `2 mm` 先核实归属。确认结构偏差后在副本局部修形，复核受影响角度、相邻角度与保护区。Pass 3 后对最终候选重新验收。
- **身体四视图核对**：把 `target_meshes` 改为独立身体及其所属配饰网格名、省略 `camera`（自动按包围盒等比构图），把 `references` 指向无头身体四视图，即可比较身体比例、腰臀宽、袖长、领口与背面裙褶。整身头身比留到头身衔接后复核。
- **形体位移写入**：如需调整轮廓或侧貌深度，可结合 `lida_matchref.py` / `neutral_landmarks.py` 生成有限的 `N×3` 本地坐标位移 `.npy`，通过 `"shape_deltas": [{"name": "Face_Shape", "delta_npy": "face_delta.npy", "value": 1.0}]` 一次性写入（最多 `Face_Shape` 与 `Feature_Fit` 两个键）。
- **清理膨胀**：设置 `"consolidate_keys": true` 会把历史堆叠的 >2 个形态键精确合并为一个干净的 `Face_Shape`；`"purge_unused_images": true` 会清掉未被引用的旧轮次 8K 备份图。

## 二、Pass 2：高清五官贴图回写与 1:1 眼眉验收（`pass2_face_reproject.py`）

当四视图轮廓与纵深通过，且确认眼睛/眉毛/睫毛/嘴唇发软或裂纹属于本阶段的投影、图集或 UV 问题时，进入 Pass 2 做五官局部高清回写。先保留干净原版和当前候选，具体拆层方法见下文：

```powershell
& 'E:\steam\steamapps\common\Blender\blender.exe' -b --factory-startup --python-exit-code 1 -P scripts/pass2_face_reproject.py -- work/pass2.json
```

JSON 示例（**无需手工预制 `.npy` 掩码**，脚本自动从正面正交相机做 BVH 射线遮挡检测 + 瞳面深度保护）：

```json
{
  "blend": "outputs/Char-R7-4K.blend",
  "out_dir": "work/pass2",
  "out_blend": "work/pass2/Char-Pass2-Candidate.blend",
  "head": "Head_Mesh",
  "camera": "Portrait",
  "target_image": "R6 | Lash return",
  "reference_image": "refs/front_8k_sr.png",
  "reference_eyes": [[2450, 2980], [3690, 2980]],
  "model_eyes": [[1550, 2390], [2530, 2390]],
  "front_hair_guard_mm": 12.0,
  "max_normal_angle_deg": 72.0,
  "ray_step_px": 2,
  "feather_texels": 4,
  "reproject_strength": 1.0,
  "render_size": 4096,
  "samples": 24,
  "render_profiles": true,
  "consolidate_keys": true,
  "purge_unused_images": true,
  "eye_board": "eye_1to1_compare.png"
}
```

### 关键调参（通过 JSON 调整）
- `front_hair_guard_mm`（默认 `12.0`）：相对瞳孔中心深度的前向保护阈值（毫米）。浮在眼眉前方的刘海更靠近相机，会自动被剔除；若刘海贴脸极近仍有极少数发丝被命中，适当调小（如 `6.0`–`8.0`）；若眉骨/眼窝较深导致局部漏投，适当调大（如 `16.0`）。
- `feature_boxes`（可选）：默认按双瞳距离自动框选左眼+左眉、右眼+右眉、嘴部 3 个区域；既支持简单 `[x0,y0,x1,y1]`，也支持**分框字典格式**独立控深与角度（例如眉毛区用更严的 `front_hair_guard_mm: 5.0` 防刘海串色，耳颊交界用 `front_hair_guard_mm: null, max_normal_angle_deg: 82.0` 覆盖斜向侧脸）：
  ```json
  "feature_boxes": [
    {"name": "left_eye", "box": [1220, 2220, 1890, 2630], "front_hair_guard_mm": 8.0},
    {"name": "left_brow", "box": [1180, 1980, 1860, 2230], "front_hair_guard_mm": 4.0},
    {"name": "ears_cheek_L", "box": [780, 2250, 1220, 2950], "front_hair_guard_mm": null, "max_normal_angle_deg": 82.0}
  ]
  ```
- `fill_mask_holes_hops`（默认 `2`）：对正面射线选中的五官三角面执行拓扑内孔闭合（仅填补被选中面 2~3 条边夹住的微凹沟/陡峭眼窝壁三角面，保持外边界不变），消除正面看不出但 `±38°` 斜视露出的竖直裂痕或眼窝斜壁糊边。
- `uv_seam_inpaint_px`（默认 `1`）：对本次重投影掩码内部被 3~4 邻域包围的 1px 孤立 UV 接缝裂纹自动补色，消除虹膜/眼白微裂纹。
- `auto_thin_hair_ink_fade`（默认 `false`）：仅实拍确认极薄/尖锐发尖的黑锯齿来自描边后再试。衰减薄发尖的 `ToonInkWidth` 至 `thin_hair_ink_weight`（推荐 `0.05–0.15`），保持大外轮廓，不与投影调参同时改。
- `reproject_front_bangs`（默认 `false`）：维持关闭；不要为修眉发重影而把脸或真实眉毛再投到刘海上。
- `toon_ink_thickness`（可选）：仅确认问题由描边产生时，在独立材质检查中微调 `SOLIDIFY` 厚度。
- `face_mask_npy`（可选）：仅在特殊局部需要手动指定多边形布尔数组时才传，平时留空走自动射线。

### Pass 2 vs Pass 3 职责边界与止损规则（所有角色通用）
- **8K 是输入规格，不是修复策略**：脚本默认校验目标贴图 `min(tw, th) >= 8192`，避免误用原生 4K 贴图。不要靠放大分辨率、改 PBR 或整头重画去遮盖局部重影、断层或浅斑；色板与肤色锚点见[参考色板](palette.md)。
- **Pass 2 含首轮总共最多 2 次**：接手或恢复会话也沿用已有次数。只有证据指向同一 Pass 2 投影层、且尚有次数时，才做一次有证据的局部参数修正。若证据指向形体、其他底图、UV 归属或非投影渲染层，立即回到最早引入问题的层；若是眼窝拓扑、眼球/睫毛结构或内脸与 3D 刘海分离问题，转入 **Pass 3（`pass3_open_topology.py`）**。不得为求快开第 3 次投影，也不能把源资产缺陷转交运行时处理。
- **`face_zones_1to1.png` & `oblique_1to1_qa.png`** 可帮助定位；`pass2-report.json["gate_status"]` 在 `strict_gate: true` 时五官区告警可返回退出码 `2`（`PASS2_GATE_FAILED`）。报告是线索，不证明局部没有缺陷，不能替代最终候选实拍。

## 三、先拆层，后局部修复

先按[头部返修流程](head-repair.md)回读已有尝试。`multiview_batch.py` 的 `preview_views` 可只拍受影响机位。正式验收去掉该字段，使用独立目录重新拍摄同一候选。

1. **记录并复现**：参考 `auto_flags`、局部热力图和实渲，记下缺陷、角度、候选版本与历史次数。固定相机、灯光、色彩管理和中性姿态，每次只开关或改动一个层。同角度对照常规渲染与仅底色/无光照渲染，逐一隔离内脸、眉/睫、透明片和刘海，再分别对照描边与 NPR 开关。关 NPR 后减轻但仍可见，不能判定 NPR 是唯一原因，也不能断定是哪张图的问题。
2. **确认归属再修**：直接查看内脸和刘海底图及原始像素，沿问题面核对材质槽、UV 岛、采样和投影遮罩。底图已有脏像素就修所属图集的局部；底图干净而错色随采样或遮挡出现就修对应 UV、遮罩、透明排序或局部几何；仅在着色/描边/NPR 出现时，才修确认引入它的渲染层。保留真实眉线与眉区动作归属，只清误投影、重影或浅斑；不擦掉正常眉毛，不改无关“五官”或整图。修后对照同角度和相邻角度，检查遮罩外与其他层没有回归。
3. **有上限地复验**：同一路线的局部修正最多试两次；Pass 2 含首轮仍总计最多两次。若已证实是别层引入或没有安全的投影写区，不用满次数，直接切换成最早源层的一次局部结构修复（例如 Pass 3 内脸/刘海边界），复拍原角度与保护区。新做法不是第 3 次投影。只有仍缺关键证据、源资产或可确认的编辑边界才报告具体阻塞；未通过或缺图都不锁 Neutral、不进 `motion/`。本地排查无需逐步请示；Pass 3 后按[中性门禁](neutral-gate.md)一次呈交结果。

## 四、8K 高清图视觉质检流程（`prepare_visual_qa.py` + 子代理读图）

8K 无损原图保留在磁盘供 `pass2_face_reproject.py`、热力图计算与 Blender 渲染全精度使用；视觉比对采用 **Coarse-to-Fine（全局概览 + 1:1 原像素局部特写）** 并由只读子代理独立完成读图：

1. **生成轻量全局概览与 8K 1:1 局部特写**：
   - 全局图：用 `scripts/prepare_visual_qa.py` 生成长边 `≤2048px`、质量 `92` 的 JPEG/WebP 概览图，用于核对比例、轮廓与整体光影。
   - 局部细节：复用 `pass2_face_reproject.py` 产出的 `face_zones_1to1.png` / `eye_1to1_compare.png` / `oblique_1to1_qa.png`，或用 `scripts/prepare_visual_qa.py --config qa_job.json` 从 8K 原图与渲染图无损裁出 **1:1 原始像素左右对比图**（眼/眉/口/发际线/接缝）。
   ```powershell
   # 生成全局概览图（支持标准 Python 或 Blender 内置 Python 运行）
   & 'E:\steam\steamapps\common\Blender\blender.exe' -b --factory-startup --python-exit-code 1 -P scripts/prepare_visual_qa.py -- --overview work/final_front.png work/multiview_board.png --out-dir work/qa_preview

   # 同时生成全局概览 + 8K 1:1 无损局部特写对比板
   & 'E:\steam\steamapps\common\Blender\blender.exe' -b --factory-startup --python-exit-code 1 -P scripts/prepare_visual_qa.py -- --config work/qa_job.json
   ```
   `qa_job.json` 示例：
   ```json
   {
     "out_dir": "qa_preview",
     "max_edge": 2048,
     "quality": 92,
     "format": "jpg",
     "overviews": ["final_front.png", "multiview_board.png"],
     "crops": [
       {
         "name": "left_eye",
         "ref": "../00_FourViews_8K/head_front_8k.png",
         "render": "final_front.png",
         "ref_box": [0.30, 0.36, 0.48, 0.46],
         "render_box": [0.30, 0.36, 0.48, 0.46],
         "lossless_png": true
       }
     ]
   }
   ```
2. **子代理独立看图并返回文字报告**：
   - 将 `qa_manifest.json` 中的概览图与 1:1 局部特写交给一次性只读子代理完成视觉核验，仅向主会话返回结构化缺陷清单与 JSON 调参建议。
