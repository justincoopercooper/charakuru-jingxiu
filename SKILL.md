---
name: charakuru-jingxiu
description: Charakuru 精修全流程技能（原 charakuru-jianmo）：把 Charakuru 工作台与 3d-jianmo 的 Blender 精修结合起来，按四关独立锁版协议（第 1 关头部全流程 → 第 2 关身体独立美化 → 第 3 关头身无损衔接 → 第 4 关绑骨物理与 VRM 1.0 交付）高效打造高还原二次元 VRM。
---

# Charakuru × 3D 建模精修

结合 **`3d-jianmo`**（8K 超分四视图、混元 500k 高模、全视角精修、赛璐璐 Toon 美化）与 **`Charakuru`**（工作台、VRM 1.0 绑骨与物理导出），按四关独立推进；每关在独立目录完成并通过硬门禁与实拍复核后锁版进入下一关。

**工作台同步规则**：每个新角色必须通过 `POST http://127.0.0.1:8766/api/characters` 创建独立 8 位 ID 目录（禁手搓或复用其他角色目录）；终版 VRM 通过 `D:\charakuru\public\review-vrm.mjs` 的 `registerReviewVRM()` 注册并确认 `readProject()` 零报错。全程 Blender 色彩管理使用 `Standard`（非 `AgX`）。

**开工先读 [部件契约](references/part-contract.md)**：以随技能打包的上游契约及其来源锚点为准，先确认部件归属、分件输入与四视图构图。头与身体独立出图、生成、精修和验收，到第 3 关才衔接；整身图不替代任一分件输入。第 1、2 关共用同一套[参考色板](references/palette.md)，不合并各自的底图与精修副本。

**已锁版角色快速修复**：复用母版副本、旧失败图与归因，只改最早出错的层。局部补丁无效或无独立写区，就按[局部迭代与发布边界](references/body-rig-vrm.md#局部迭代与发布边界)切换到已定位部件的源结构修复，不重走四关，不以报告代替可执行的修复。只复拍原失败位和保护区，改善才扩检。

**中性头部初修、返修或跨会话接手**时，按[头部返修流程](references/head-repair.md)复用四向图与 `views.json`。用 `repair_controller.py plan` 查回归、待办和 `next_check`。局部缺依据时 `defer` 受影响项，在本轮继续同一关内已获授权、互不依赖的工作。恢复时 `resume`，保留历史次数。实际试修用 `begin` / `finish` 登记。优先用 `preview_diff.py` 看局部变化，用 `reference_consensus.py --cache` 复查共同轮廓。汇报预览、工作台选中版、已消除的问题和待决定项。

## 新角色开工卡

1. **先划范围，再出四视图。** 头含五官、全发和头饰，不含颈、肩和领；身体从裸颈开始，完整保留领口、衣服和四肢。整身原画只用于设计和比例核对。按同角色可信参考的干净中间调建立共享色板，不逐像素抄参考或借别的角色 RGB。
2. **先核对四向中性头模，再做表情。** Pass 3 后按[中性门禁](references/neutral-gate.md)分别核对正面、本人左侧 90°、右侧 90°、背面的造型和可见五官，另看左右 38° 与仰视。任一方向失真都要返修。四向通过并经用户确认才锁 Neutral。Pass 4 先看真实眨眼与复位，再做完整表情验收。
3. **先验装配与变形，再做终版材质。** 拼合时检查颈领语义、长发与肩背、手臂与裙的留白。首版绑权后用真 Rest 和走路/深屈膝代表帧抢先看相关部位；只看角色实际存在的风险部件。先修网格/权重，再做烘焙、NPR 和减面。
4. **只对准备发布的同一 VRM 跑全套。** 八门禁零错零警 → X 光 → 舞台动作/表情与人工复核 → 工作台注册、打包。可见穿模不发布，门禁数字不能代替实拍。普通小改只看变化区域，不加一轮审计。

## 四关唯一主干流程

| 关卡 | 唯一主脚本链路 | 详细手册 | 硬门禁与过关交付物 |
| :--- | :--- | :--- | :--- |
| **第 1 关：头部** | `sr_views.py`（仅含头+五官+完整头发+头饰，不含颈/肩/衣领）→ 混元 500k 8K → `gate1_init_head.py`（归一至 `IPD ~ 75–95 mm`、2 槽 `Head_Toon + ToonInk`）→ Pass 1 `multiview_batch.py` + 必要时 `face_rbf.py`（按原图校形，固定下颌底部与切口边界；脖颈只归身体）→ Pass 2 `pass2_face_reproject.py`（含首轮共 ≤2 次，先拆层再决定是否复跑）→ Pass 3 `pass3_open_topology.py` → `check_head_views.py` + 实拍复核与用户确认 → 锁定 Neutral → 在独立 `motion/` 副本执行 Pass 4 `pass4_expressions.py` → `audit_gate1_head.py` + `prepare_visual_qa.py` | [fast-neutral.md](references/fast-neutral.md)<br>[neutral-gate.md](references/neutral-gate.md)<br>[expressions.md](references/expressions.md) | 同一候选四向独立通过，左右斜视与仰视无回归。头部最终交付保留 9 项硬审计（`reset_err_mm = 0`）、子代理 1:1 读图、4K 中性脸型叠图、6 视角表情板 |
| **第 2 关：身体** | `sr_views.py`（无头 T-pose：纯肤色脖颈柱 + 完整衣领/服装/四肢，彻底去除头/脸/垂发）→ 混元 500k 原高模 → `multiview_batch.py`（四视图热力图 + 5 项体型比）→ 依共享参考色板和干净 `Face8K` 漫反射肤色中间调分区校色（不以 P85 为目标；`gate2_body_toon.py` 只作已校色底图的可选预览） | [body-rig-vrm.md](references/body-rig-vrm.md)<br>[palette.md](references/palette.md) | 参考 vs 美化对比板 + 四视图热力图 + 1:1 手部特写 + 已核实材质归属的身体母版 `.blend` |
| **第 3 关：头身衔接** | `gate3_join_fit.py` + `gate3_long_hair_drape.py`（长发背部垂坠，短发自动跳过）→ 立体配饰贴合（领结 `<5 mm`、后发结贴外脊）→ **`clean_head_body_seam.py`**（删头模残留金领碎片与双层颈筒 + 清 `Body` 颈柱肩骨残权 + 挤出 2 圈刚性 `head=1.0` 颈顶内封口 + 导出 `--export-uv-masks`）→ **`audit_and_calibrate_proportions.py --enforce`**（绑骨前把头身比/腿长/腰身校准到位，缩头仅联动径向缩颈） | [body-rig-vrm.md](references/body-rig-vrm.md) | 整身四视角统一光照图 + 颈颌/配饰特写 + 比例达标单层净颈 `.blend` + `uv_tris.json` |
| **第 4 关：绑骨与 VRM** | 承接工作台 `work\weighted.blend`（离线兜底通过 4 条 T-pose 解剖断言）→ `graft_donor_hands.py`（嫁接 `DonorBody_1` 5 指手 + 无损袖口 UV 重涂 + `11 cm` 前臂内芯 + `sleeve_overlap >= 6.0 cm`）→ `fix_standing_posture.py` → 双线性 2×2（恒 `≤4` 骨）发/裙权重 + 原生 VRM 1.0 物理与深置躯干胶囊 → 经语义遮罩与色板复核的 4K 烘焙 → 按需 `add_face_cards_vrm.py`（仅有表情面片需求时）→ `bake_face_sdf_blender.py` + `bake_anime_npr_vrm.py --pack-only --sdf <face_sdf.png>`（可选 `--body-mask <已人工确认的语义遮罩.png>`）→ **`apply_pro_anime_mtoon.py`**（唯一 MToon 出口）→ `simplify_vrm_meshopt.mjs`（锁脸 0 减面、`total_tris <= 350k`）→ **`audit_vrm_full_gates.mjs`**（8 门禁）→ **`qa_neck_xray.mjs`** + `capture_charakuru_stage.mjs` | [body-rig-vrm.md](references/body-rig-vrm.md) | **8 门禁全绿** + X 光 4 格 + 颈颌 8 视角 + 手腕 3 视角 + 舞台动作与表情实拍（0 错）；核验实际交付候选的 Rest、眨眼与眉区复位后，方可将 `25–50 MB` 60 FPS `.vrm` 同步工作台 |

## 六条核心底层铁律

1. **单层净颈与刚性 `head=1.0` 收口（`clean_head_body_seam.py`）**：
   - 头模残留的**孤立衣领/金边碎片**与**纯 `head` 权重双层颈筒**必须在进第 4 关前彻底删除（不触碰任何 `Hair_Back / FrontLock` 头发骨顶点）。
   - `Body` 颈柱必须剥离全部 `shoulder / upper_arm` 残权，改为平滑 `upperChest → neck → head` 渐变；**禁止把 `neck` 权重顶点强拉进下巴**，正确封口方式是从 `Body` 颈顶开放边环垂直挤出 2 圈 **100% 锁死 `head=1.0` 权重**的内延收口（与下巴零相对位移）。
2. **单一烘焙与 MToon 出口（禁多层叠滤镜）**：
   - 用干净脸颊中间调和共享色板复核颈/手/下巴。`uv_tris.json` 是候选，不直接传给烘焙器；按[已审遮罩](references/palette.md#已审遮罩)核实后使用 `bake_toon_emit_4k.py --uv-masks <reviewed.json>`。没有确认则省略该参数，只做烘焙预览，不做自动对肤，不能据此放行。
   - `python scripts/bake_anime_npr_vrm.py --in <candidate.vrm> --out <candidate-npr.vrm> --pack-only --sdf <face_sdf.png>`；仅在有人核准的语义 RGB PNG 存在时追加 `--body-mask <mask.png>`。无确认遮罩就省略该参数，不从底色推测布料或金属，也不切回会改底图的兼容模式。
   - 主材质参数、天使环 MatCap、边缘光与描边统一由 `apply_pro_anime_mtoon.py` 定版。描边 `0.00072–0.00090`、`mix 0.46–0.50` 与反射锚点 `base 0.80–0.84` 仅是低反射风格候选值，按本角色同光实拍确认，不作通用门槛。
3. **无损手腕-袖口与前置人体比例**：
   - `graft_donor_hands.py` 无损重涂袖口误画肤色 UV（不删面留破洞）+ `11 cm` 前臂内芯 + `sleeve_overlap >= 6.0 cm` 硬断言。
   - `audit_and_calibrate_proportions.py --enforce` 在第 3 关锁版前完成；离线骨架须满足：双臂水平误差 `<1.5 cm`、`(upperArm+lowerArm)/H ∈ [0.265, 0.295]`、`upperArm/lowerArm ∈ [0.92, 1.08]`、`|upperLeg_x|/H ∈ [0.036, 0.048]`、颈长占比 `[0.038, 0.060]`。
4. **法线与权重安全**：
   - 严禁对开放/双层网格（`Body`、`HeadHair_NoMorph`）跑全局 `recalc_face_normals()`。
   - 头发与 8 列裙摆均采用严格双线性 2×2（每顶点恒 `≤4` 骨）权重；长发与飘带去掉 `center` 锁死，配深置大半径躯干背墙胶囊。
5. **先 8 门禁 + X 光拆层实拍，再交付用户**：
   - 普通迭代按[改动范围快检](references/body-rig-vrm.md#局部迭代与发布边界)，不对每个试验导出跑全审。待注册候选才运行 `node scripts/audit_vrm_full_gates.mjs <final.vrm>`；同一文件哈希复用已有证据，文件改变则重新验。正式交付保留[八项门禁](references/body-rig-vrm.md#三第-4-关开源绑骨物理与-vrm-10-交付)，须 `0 error / 0 warning`，并以实际画面复核可见穿模。
   - 若旧 `Body` 颈顶存在凹凸折口/锐折边（`>30°`），禁在其上硬挤出延展环，应直接替换为平滑封闭顶椭圆程序化颈柱并保留完整衣领边缘。
   - 8 门禁通过后必跑 `node scripts/qa_neck_xray.mjs <final.vrm> <dir>`（输出 `xray_neck.png`、`neck_motion_qa.png`、`hands_cuff_qa.png`）与 `node scripts/capture_charakuru_stage.mjs <final.vrm> <dir> --verify-expressions`；全部肉眼核验干净后再同步工作台并通知用户。
   - 两个命令与人工复核均使用**将要注册的同一 VRM**。脸部只复核 Rest、实际眨眼与实际驱动眉区的已有表情各自回到 Rest：在相同机位和光照下看眉线、眼睑及刘海遮挡，确认未残留重影或位移。脚本或 face card 通过不替代画面复核；不新增表情，不拿运行时效果掩盖源资产缺陷。候选改动后重新核验再注册。
6. **视觉质检与文档卫生**：
   - 8K 质检用 `prepare_visual_qa.py` 生成长边 `≤2048px` 总览图 + 1:1 局部特写，委派一次性只读子代理读图；新角色开启独立干净会话。
   - 已弃用的旧版混合/覆盖脚本统一归档在 `scripts/legacy/`（勿与主干混用）。

> 制作参考：`Lida-V/3DCharaMakeSkills-Lida`、`charakuru-custom-workflow`、`3d-jianmo` 及 `vrm-c/vrm-specification`。
