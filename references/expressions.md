# Pass 3 & Pass 4：局部开窗、3D 表情与 `<100 MB` 头部封箱

顺序：头部造型与底图已校正 → 在中性工作副本执行 Pass 3 → 按[中性门禁](neutral-gate.md)实拍并锁定 Neutral → 仅在独立 `motion/` 副本执行 Pass 4，保留中性母版只读。

## 一、Pass 3：8K 无刘海开窗 + 连贯超分原发丝（`scripts/pass3_open_topology.py`）

1. **生成无刘海纯净 4K 脸图（~35 秒）**：
   - 使用 `gpt-image-playground` / `codex-image2` 对正脸 8K 裁图做 1 次定点去刘海编辑（`--stage prompt`），再跑 `--stage align` 双目亚像素 `ECC` 对齐与脸颊肤色增益对齐，生成零接缝 4K `Front8K_InnerFace.png`（上脸用无刘海纯净图，下脸鼻嘴保留原画 8K）。
2. **99.4% 保真流形开窗 + 保留整头连贯发丝（~40 秒）**：
   - 保留 99.4% 原高模网格与外部顶点 `0.0 mm` 零漂移（`regression_guard.py` 校验），`Basis` 与 `Face_Shape` 同步增量压平混元眉/双眼皮凸脊（`<= 4.5 mm`）。
   - 按原画杏眼轮廓开窗并焊死同心四边面眼圈 `Orbit.R/L` 与闭合嘴缝 `Lips`，内嵌极坐标补全 8K 光滑眼球 `Globe.R/L`（排描边）与 `Linear` 插值 8K 睫毛套 `LashCollar.R/L`。
   - 通过纯 3D 网格二面角 + 阶梯深度洪泛（`classify_face_vs_hair_by_diff_and_depth`）自动分离脸皮与立体刘海：脸皮赋予 `Front8K | Seamless InnerFace`，**前/侧发默认保留整颗头从头顶到刘海发梢连贯的超分原发丝贴图（`slot 0`，`use_procedural_front_hair = False`）并配合发尖细描边降权**。

## 二、Pass 4：VRoid 切向滑移表情 + 水密 3D 唇腔 + 无损瘦身（`scripts/pass4_expressions.py`）

1. **VRoid 浅弧眼球内收 + 纯切向滑移**：
   - 将 `Globe.R/L` 柔和内收至眼眶弦面后方 `2.85 mm`（保留 `2.40 mm` 柔和弧度），为 `Orbit.R/L` 焊上 92 顶内折暗封边；眼睑沿眼眶弦面纯切向滑移，确保正视与 `±60° / ±90°` 侧视全程贴合无穿模、无露洞。
2. **焊接 UV 缝统一形变 + 纤细二次元闭眼线**：
   - 按 3D 唯一坐标焊接分裂 UV 顶点后再形变；自动从 `Front8K_InnerFace.png` 识别睫毛上沿 `y_lash_top` 与双眼皮线 `y_crease`，闭眼/笑眼时上睫毛自然收细至 ~30–32% 纤细笔触、舒缓闭眼弧、`LashCollar` 后收 `-0.14 mm`，纯肤色区做 C2 五次平滑拉伸。
3. **水密 3D 内卷唇腔 + 独立上牙与舌头**：
   - 从 52 顶 `Lips` 边界向内挤出 3 环唇色内卷厚边（~3.45 mm）并无缝缝合 6 环深腔口腔与后盖（`boundary_edges = 0`），内藏独立 3D 弧形上牙 `OpenTopo | UpperTeeth` 与舌头 `OpenTopo | Tongue`，配合下颌铰链微落。
4. **一键命令行与默认 `<100 MB` 无损封箱**：
   ```powershell
   # 构建 Pass 4 紧凑 .blend（60–95 MB）+ 0% 归位校验 + 全 6 视角与 15 表情验收板
   python scripts/pass4_expressions.py --config <pass3_job.json> --prefix pass4_v1 --boards
   # 仅构建并校验归位（约 6 秒）
   python scripts/pass4_expressions.py --config <pass3_job.json> --no-render
   ```
   - 默认合并 `Face_Shape` 进 `Basis`，输出 13 组干净 VRM 1.0 表情键（`blink / blinkLeft / blinkRight / happy_soft / happy_closed / sad / angry / surprised / aa / ih / ou / ee / oh`），自动清理死节点与旧备份并保留 `Front8K` 原分辨率，同时校验 `reset_err_mm < 0.001 mm`（实测 `0.000000 mm`）。

## 三、全 6 视角验收标准

使用递增版本号 `--prefix pass4_vN`，`view_image` 高分核验自动生成的 2 张验收板：
1. **`<prefix>_multiview_board.png`（5 表情 × 6 视角：`0° / +38° / -38° / +60° / +90° / -90°`）**：`Neutral` 与锁版 Pass 3 一致且牙舌隐藏；`Blink 50% / 100%` 与 `happy_closed` 全视角贴合、线条纤细舒缓；`Open Mouth aa` 全视角可见水密内卷唇边、白上牙与粉舌头。
2. **`<prefix>_front_sheet.png`（正视 15 项表情）**：核对 `blink 25/50/75/100%`、`happy_soft / happy_closed / sad / angry / surprised`、`aa / ih / ou / ee / oh` 全部清晰自然且不扯动 3D 立体刘海。
