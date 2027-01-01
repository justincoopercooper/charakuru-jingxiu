# 中性头部的局部返修

在该角色的头部工作目录运行。`$S` 指向当前技能的 `scripts` 绝对路径。用普通 Python 执行诊断，轮廓对比需要 NumPy 和 Pillow。只有复拍才需要 Blender。每个角色使用独立的 `head-repairs.sqlite3`，切换候选或会话时沿用同一文件。也可在子命令前指定 `--db <路径>`。

## 接手和选择目标

按版本先后列出同一角色、同一条修订线的 `views.json`。接手时保留最新可用副本和已核实的改进，跳过重复的出图、找目录和全量渲染。没有四向记录时，`plan` 不带文件也能查已登记尝试。

```powershell
python -X utf8 "$S/repair_controller.py" plan v1/views.json v2/views.json
python -X utf8 "$S/defect_tracker.py" v1/views.json v2/views.json
```

通常只运行第一条。先核实 `pending` 中哪些试验仍在进行，接回中断的试验，避免重复开工。再看 `next_check`、`latest.regressed` 和 `checks`。确认是模型回归还是审查口径改变。后续快速查看可在第一条末尾加 `--brief`，直接取推荐项、原始备注和禁用路线。需要逐项备注和连续失败版数时再用第二条。缺记录或证据不足归 `unverified`，遮挡和缺证据都不计修复成功。复用原始图，不复制验收结论。

1. 先处理确认的回归。把同一原因导致的多项症状一起检查，分开记录不同原因。按本角色的固定相机和真实瞳距确定测量区。复用几何工具时从当前网格提取区域和连接关系，勿搬用别的角色的坐标、颜色、面号或 UV 岛号。
2. 侧脸按独立锚点对齐后比较鼻唇和后颌轮廓，必要时用 `head_fidelity.py`。眼眉先临时隐藏前发、切换描边，分别量可见虹膜宽度、睫毛断口或发束压眼面积。长发先看共同轮廓，再看背面与两侧斜后方的内层留白、卷向和遮挡。
3. 选择直接反映缺陷的量。例如虹膜宽度偏差用同尺度下的宽度绝对误差。眼睛倾角、整头轮廓和网格无翻转均不能证明虹膜宽度已修好。未确认尺度时使用等比配准后的像素差，避免声称毫米精度。

## 局部待确认时继续推进

本地可逆排查直接在副本进行。若某处依赖缺失的参考、用户的设计选择或尚未确认的写入边界，保留最佳副本，暂挂相关检查项并写清解除条件。用最接近的四向检查项记录补充机位问题，原因中注明实际机位。用户要求暂停或限定范围时遵从用户。

```powershell
python -X utf8 "$S/repair_controller.py" defer right.brow --reason "右斜眉缘和仰视共面，待确认重建依据"
python -X utf8 "$S/repair_controller.py" plan v1/views.json v2/views.json
```

在同一轮按 `next_check` 继续。它优先选空闲区域的回归，再选未尝试或较早尝试的失败项。`other_areas` 提供备选。没有四向记录时先用现有图片补查独立部位。只做当前任务范围内的工作，先核实顶点、UV、材质和遮挡关系确实独立。同区只排查共享层（`check_shared_layers_only`），路线耗尽只查源层（`inspect_source_only`）。已经查过且没有新证据时，记录具体阻塞并切换，不循环重复查图。无需因一个局部待定而停止其他可做的事。

取得依据后用 `python "$S/repair_controller.py" resume right.brow` 解除暂挂，再接回原试验。`defer` 阻止该项的新 `begin`，不清除原试验、分数或次数。`finish` 可补记已经发生的结果。汇总仍需用户决定的问题，说明受影响部位、可选方案和证据。没有独立工作可做时再等待。`deferred`、`pending` 未清或仍有可见缺陷时保持未通过。计划只提供检查建议，不能代替写区验证或锁版确认。

## 区分参考冲突

首次得到四向图、参考变化或外轮廓长期不收敛时，读取现有 `multiview_batch.py` 作业 JSON。需包含四向 `references` 及各自 `out_dir` 下的 `model_<方向>.png`。可省略 `--baseline` 和 `--board`。比较基线时保证两版采用相同参考、姿态和取景。

```powershell
python "$S/reference_consensus.py" v2/four-job.json --baseline v1/four-job.json --cache .head-masks --board v2/conflicts.png
```

同一角色沿用 `.head-masks`。首次计算后按图像内容、参数和处理版本复用二值剪影，`cache.hits` 和 `cache.misses` 给出复用数和重算数。仅查数值时省略 `--board`，不覆盖旧图。只读检查可省略 `--cache`。

仅为比较对向投影，工具把完整前景等高居中，将背面和右侧的轮廓各翻转一次。左图看正背，右图看左右。橙色为两张参考有分歧处，红色为共同要求但模型缺少的前景，青色为模型多出的前景。`shared_error` 是两机位在参考一致区的误差像素之和，`shared_error_reduction` 为正表示减少。它衡量剪影，不能判定五官和材质。优先核实参考一致区的误差，分歧区按官设、非对称标志和投影关系选取依据，保留左右独立验收。

先目检前景遮罩。透明图使用 alpha，纯色背景用四角估计背景色，`--threshold` 控制 RGB 容差。背景复杂、触边、姿态不符时先重裁或提供透明遮罩，保留原图。精细五官改用独立锚点和 1:1 特写。

## 控制实际试修次数

`begin` 成功后再执行对应修复，使用可追溯的试验名。一次修改影响多个部位时一并列出。`finish` 记录实际对照图或测量文件的路径与哈希。下面示例中 `gap_px` 为同机位的睫毛断口长度，数值替换为本次实测。

```powershell
python "$S/repair_controller.py" begin lashes-01 occlusion left.lashes front.bangs
python "$S/repair_controller.py" finish lashes-01 v3/compare.png --error gap_px 12 4
```

- 路线可用 `geometry`、`occlusion`、`topology`、`atlas`、`pass2`、`ink`、`shading`。每个检查项同路线最多两次，`pass2` 跨全头含首轮共两次。入口拒绝次数超限和重叠未完成的试验。中断后恢复原试验并补齐证据。旧角色首次使用时按已核实的历史修法和证据补登记，不能把账本为空当作历史次数为零。无法核实剩余投影次数时先查旧作业与报告。
- `--error` 使用非负、越小越好的误差。只有实拍证据时用 `--outcome improved|unchanged|regressed|wrong-layer|unsafe`。保护区退步、层归因错误或写区不安全时用对应的后面三种结果覆盖数值改善，并换法。保留改善的候选供复核，其余回到本轮基线。停止当前修法后继续可独立处理的缺陷。涉及眉睫、眼窝和刘海边界时按[拆层与止损](fast-neutral.md#三先拆层后局部修复)切到已确定的源层。
- 只有通过控制器登记的尝试会计数。`plan` 和 `defect_tracker.py` 仅读已有记录，不执行修模或锁版。进度按修复证据和剩余阻塞项汇报。

## 局部复拍与正式验收

将 `begin` 返回的 `preview_views` 放进一次性 `multiview_batch.py` 作业，添加受保护的机位。指定新输出目录，沿用相同的 `center`、`ortho_width` 和光照。背发分束可加 `left135`、`right135`，眼眉可加 `low`（仰视 22°）。新版 `left38` 与 `left` 在相机同侧，`right38` 同理。旧批处理的斜视图按实际鼻尖方向核对，勿只凭文件名进行跨版比较。

```json
{"blend":"v3/Head.blend","out_dir":"v3/preview","render_size":1024,"samples":8,
 "preview_views":["front","left38","right38","low"]}
```

预览只输出所选图和 `preview_report.json`，不写母版。局部目标改善且保护区无回归后，再合并相容改动。长发或头饰导致默认顶部 42% 裁框失准时，在完整作业中按各方向提供 `profile_boxes`，例如 `"profile_boxes":{"left":{"reference":[0.2,0.1,0.8,0.4],"model":[0.2,0.1,0.8,0.4]}}`。每框为原图左上角起算的归一化 `[x0,y0,x1,y1]`，按该角色实际眉眼、鼻尖、耳发和下颌位置调整。

已有同机位前后图时，先用通用工具定位变化。直接复用基线的 `pivot` 作为两次作业的 `center`，固定 `ortho_width`、采样、光照和姿态。旧的 `<方向>.png` 目录无预览报告时，核实机位一致后加 `--fixed-camera`。

```powershell
python "$S/preview_diff.py" v2/preview v3/preview --views front right right38 --editable boxes.json --out v3/changes
```

`boxes.json` 示例为 `{"front":[],"right":[[300,400,480,560]],"right38":[[250,390,520,550]]}`。按当前图像指定每个机位允许变化的像素框，左上为原点，右下不含，空数组保护整张。省略 `--editable` 仅定位变化。`--threshold` 默认 12，按实拍噪声调整。`--out` 指向新目录，生成 `changes.json` 和有变化机位的修前、修后、标红三联图。省略它仅打印结果。先检查 `protected_changed_px`，再看目标变化与参考是否一致。无变化先核对可见性、阈值和生效层。像素变化不能判定修得更好，几何写区仍按需要用 `regression_guard.py` 核实。

正式候选移除 `preview_views`，按[中性门禁](neutral-gate.md)重新生成同一母版的完整 4K 四向图，另核实左右 38° 与仰视。复查通过并取得用户确认后才锁版。工作台可登记独立预览，汇报时区分预览和当前选中项。
