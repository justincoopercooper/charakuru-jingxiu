# 四视图批处理与自主闭环指南（头部 + 身体通用）

本指南对应固定脚本 `scripts/multiview_batch.py`（兼 `pass1_shape.py`）与 `scripts/pass2_face_reproject.py`。两者均可在 Blender 4.5 / 5.3+ 后台直接运行（零外部 Python 依赖，仅用 Blender + NumPy），自动兼容 `BLENDER_EEVEE` / `BLENDER_EEVEE_NEXT`。

## 一、Pass 1：四视图同框提取与形体校准（`multiview_batch.py`）

**同时适用于头部与全身/身体建模，覆盖全部提供参考图的视角（`front / left / right / back`，以及可选 `left38 / right38`）。** 一次 Blender 启动完成：多视角渲染（`0° / 90° / -90° / 180°` + `±38°` + 正面灰模）+ 参考图自动前景裁切配准 + 三排同框差值板（`multiview_board.png`）+ **逐视角红热力图质检板（`multiview_diff_board.png`：每行含红/绿状态条 + 参考图 + 对应模型渲染 + 像素误差红热力图）** + 量化报告（`multiview_report.json`，含逐视角 `silhouette_iou / fg_rgb_mae / fg_high_diff_pct` 与 `auto_flags` 自动告警）。

> **重要构图提示**：传入全身/长发参考四视图做轮廓与全视角热力图对比时，**不要传入只拍大头特写的 `camera`（可省略 `camera` 走 `auto_bounds` 全包围盒构图）**，确保渲染构图与参考四视图范围一致，避免比例失配。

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

- **解剖分区 1:1 剪影质检（1–2 轮达 90%+ 还原的关键）**：整头/整身全局轮廓容易被大面积长发或衣摆稀释局部误差（如侧脸鼻尖偏尖 `2–3 mm`、下巴弧度偏差或发际线偏移）。头部 Pass 1 除全局四视图差值板外，按双瞳/头框自动裁切并核对 **侧脸五官剪影 1:1 叠图（额头 → 鼻梁 → 鼻尖 → 人中 → 唇 → 下巴）** 与 **正面脸型下颌 1:1 叠图**；哪段剪影偏移 `> 2 mm`，直接将局部平滑偏移写入 `Face_Shape` 并在 1–2 轮内复验达标，不限具体部位、全角色通用。
- **身体四视图核对**：把 `target_meshes` 改为身体及配饰网格名、省略 `camera`（自动按包围盒等比构图），把 `references` 指向全身四视图，即可一次出全身四视图差值板，快速揪出头身比、腰臀宽、袖长、领口与背面裙褶偏差。
- **形体位移写入**：如需调整轮廓或侧貌深度，可结合 `lida_matchref.py` / `neutral_landmarks.py` 生成有限的 `N×3` 本地坐标位移 `.npy`，通过 `"shape_deltas": [{"name": "Face_Shape", "delta_npy": "face_delta.npy", "value": 1.0}]` 一次性写入（最多 `Face_Shape` 与 `Feature_Fit` 两个键）。
- **清理膨胀**：设置 `"consolidate_keys": true` 会把历史堆叠的 >2 个形态键精确合并为一个干净的 `Face_Shape`；`"purge_unused_images": true` 会清掉未被引用的旧轮次 8K 备份图。

## 二、Pass 2：高清五官贴图回写与 1:1 眼眉验收（`pass2_face_reproject.py`）

当四视图轮廓与纵深通过、但眼睛/眉毛/睫毛/嘴唇因混元重画发软或出现 UV 裂纹时，直接进入 Pass 2 做高清贴图回写（无需继续拉动顶点）：

```powershell
& 'E:\steam\steamapps\common\Blender\blender.exe' -b --factory-startup --python-exit-code 1 -P scripts/pass2_face_reproject.py -- work/pass2.json
```

JSON 示例（**无需手工预制 `.npy` 掩码**，脚本自动从正面正交相机做 BVH 射线遮挡检测 + 瞳面深度保护）：

```json
{
  "blend": "outputs/Char-R7-4K.blend",
  "out_dir": "work/pass2",
  "out_blend": "outputs/Char-Neutral-Final.blend",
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
- `auto_thin_hair_ink_fade`（默认 `false`，推荐精修刘海时设为 `true`）：自动检测极薄/尖锐发尖（默认相邻面夹角 `> 75°–85°`），将 `ToonInkWidth` 描边权重衰减到 `thin_hair_ink_weight`（推荐 `0.05–0.15`），大外轮廓保持 `1.0`，消除极薄刘海发尖的碎黑锯齿。
- `reproject_front_bangs`（默认 `false`）：仅在 3D 刘海发丝与 2D 原图像素级完全重合时才按需开启。
- `toon_ink_thickness`（可选）：若 4K 下刘海细尖或眼角有黑锯齿，可同轮微调描边 `SOLIDIFY` 厚度。
- `face_mask_npy`（可选）：仅在特殊局部需要手动指定多边形布尔数组时才传，平时留空走自动射线。

### 自动正面 + 斜视 1:1 质检输出与硬门禁阻断（所有角色通用）
- **前置 8K 强制拦截**：`pass2_face_reproject.py` 默认校验目标贴图 `min(tw, th) >= 8192`（防止误拿混元原生 4K 贴图回写导致眼部发糊），并默认开启 `auto_skin_color_match: true`（自动对齐脸颊肤色增益消除眼下白斑）、`ray_step_px: 1`、`fill_mask_holes_hops: 4`、`uv_seam_inpaint_px: 2`。
- **`face_zones_1to1.png`**：自动按双瞳距离切出 4 行不缩放 1:1 局部板（`left_eye_brow` / `right_eye_brow` / `ears_hairline` / `nose_mouth`），每行 3 列：**`参考图 | 3D 4K 实渲 | 像素差异红热力图`**，最左侧竖条绿=达标、红=告警。
- **`oblique_1to1_qa.png`**：自动将 3D 双瞳投影到 `±38°` 斜视相机，裁出不缩放 1:1 的左 38° + 右 38° 眼眉特写板，专抓正面隐藏但斜视暴露的虹膜竖纹、眼窝陡壁模糊与刘海背面串色。
- **`pass2-report.json["gate_status"]` 硬门禁阻断**：若 `left_eye_brow` / `right_eye_brow` / `nose_mouth` 任一区域 `flagged: true`，脚本会输出 **`PASS2_GATE_FAILED`** 并以退出码 `2` 终止（`strict_gate: true` 默认开启），严禁无视红灯或跳过查看 `face_zones_1to1.png` 直接向用户呈交锁版。

## 三、自主闭环执行节奏（单次委托内自动完成，最多 3 轮）

1. **第 1 步（提取与评估）**：跑一次 `multiview_batch.py` 拿到四视图差值板与轮廓 IoU，肉眼同时核对正/左/右/背。若轮廓与纵深已达标，直接跳入 Pass 2；否则计算形变 delta 写回并复验一次。
2. **第 2 步（五官高清回写 + 自动 4 区域质检）**：跑一次 `pass2_face_reproject.py` 拿到 `face_zones_1to1.png`、`eye_1to1_compare.png`、`pass2-report.json`（含 `auto_flags`）与 4K 正/斜/侧实渲。
3. **第 3 步（按 `auto_flags` 与热力图内部自检微调）**：AI 必须先读 `pass2-report.json["auto_flags"]` 并查看 `face_zones_1to1.png` 的红热力图与 4K `±38°`。若仍有眉毛/眼皮模糊、耳颊发际糊边、刘海串色、UV 裂纹或描边锯齿，**立即调整 JSON 参数重跑固定脚本一次**（不中途打断用户），确认 5 项视觉标准全部过关后，一次性向用户交付终版包。

## 四、8K 高清图视觉质检防卡慢规范（`prepare_visual_qa.py` + 子代理隔离）

**核心原则**：8K 无损原图始终保存在磁盘上供 `pass2_face_reproject.py`、热力图计算与 Blender 渲染全精度使用；**严禁主会话直接 `read_file` 读取 `>2 MB` 的整张 4K/8K PNG**，否则历史消息每轮重传几十 MB 图片数据会导致首包响应飙升到 80–100+ 秒。

1. **Coarse-to-Fine（由粗到细）双轨出图**：
   - 全局四视图 / 整身渲染图：通过 `scripts/prepare_visual_qa.py` 生成长边 `≤2048px`、质量 `92` 的 JPEG/WebP 全局概览图（单张约 `200–500 KB`），用于核对比例、轮廓与整体光影。
   - 8K 局部细节比对：直接复用 `pass2_face_reproject.py` 产出的 `face_zones_1to1.png` / `eye_1to1_compare.png` / `oblique_1to1_qa.png`，或用 `scripts/prepare_visual_qa.py --config qa_job.json` 从磁盘上的 8K 原图与渲染图无损裁出 **1:1 原始像素左右特写对比图**（眼/眉/口/发际线/接缝，单张约 `200–500 KB`，局部有效清晰度高于直接喂整张 8K 图）。
   ```powershell
   # 仅生成全局轻量概览图（支持普通 Python 或 Blender 内置 Python 零依赖运行）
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
2. **子代理（Subagent）独立看图验收**：
   - 凡需逐张比对渲染图、热力图与 1:1 眼眉特写时，主会话应派一个**一次性只读子代理**去 `read_file` 读取 `qa_manifest.json` 中的轻量概览图与 1:1 特写图，仅向主会话返回结构化的文字缺陷清单与 JSON 调参建议。
   - 这样图片完全停留在子代理上下文内，主会话跑数百轮也能保持秒级响应，无需因图片堆积频繁 `/compact` 或重开会话。
