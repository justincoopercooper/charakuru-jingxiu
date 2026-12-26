# charakuru-jingxiu

**Charakuru 精修全流程技能**（原 `charakuru-jianmo`）：融合 **Charakuru v2.0 工作台/绑骨/物理协议** 与 **3d-jianmo 高清四视图/混元 3D V3.6 高模精修**，面向二次元 3D 角色的高还原 VRM 1.0 端到端流水线（Blender 5.3 + NumPy 零第三方重依赖）。

## 核心流水线（跨角色通用，零写死角色坐标/发色阈值）

1. **Pass 1–2：四视图全视角中性精修与锁版**（`scripts/multiview_batch.py`、`scripts/pass2_face_reproject.py`）
   - 正/左/右/背全视角轮廓与纵深同框自动校准 + 红热力图告警 + `regression_guard.py` 外部顶点 `0.0 mm` 回归防退化锁。
2. **Pass 3：1.5 分钟 8K 无刘海开窗 + 无限锐利赛璐珞头发**（`scripts/pass3_open_topology.py`）
   - AI 4K 无刘海纯净正脸 + 双目亚像素 `ECC` 对齐；
   - 纯 3D 网格二面角 + 阶梯深度洪泛自动分离脸皮与 3D 立体刘海（发色无关）；
   - 前/侧 3D 刘海弃用混元模糊 UV，改用法线驱动 2 阶赛璐珞 MToon + `ToonInk` 配对描边槽；
   - 99.4% 保真流形开窗焊死 `Orbit.R/L` 与 `Lips`，内嵌极坐标补全 8K 光滑眼球与 `Linear` 睫毛套。
3. **Pass 4：~10 秒一键 VRoid/米哈游规范 3D 表情与无损 `< 100 MB` 瘦身**（`scripts/pass4_expressions.py`）
   - **VRoid 浅弧微凹眼球内收 `2.85 mm`** + 眼眶暗封边 + 沿眼眶曲面**纯切向滑移**，彻底根除 `±60° / ±90°` 侧视露洞、前凸屋檐与半闭穿模；
   - **焊接 UV 缝统一形变** + 自动识别睫毛上沿收细纤细闭眼线 + `LashCollar` 闭眼后收 `-0.14 mm` + C2 五次平滑眼皮拉伸；
   - **3 环水密内卷 3D 唇厚边 + 无缝深腔口腔 + 独立 3D 弧形白上牙与粉红舌头** + 下颌铰链微落；
   - **默认开启无损 `< 100 MB` 自动瘦身封箱**（剔除 `Factor=1.0` 覆盖的历史冗余贴图层、未连线死节点与隐藏旧备份网格，100% 保留 `Front8K` 脸/虹膜/睫毛原分辨率）；
   - 内置 13 组 VRM 1.0 表情键（`blink / blinkLeft / blinkRight / happy_soft / happy_closed / sad / angry / surprised / aa / ih / ou / ee / oh`）、`0.000000 mm` 归位校验与全 6 视角（`0° / ±38° / +60° / ±90°`）自动验收板。
4. **Pass 5：高模身体装配、Charakuru 绑骨物理与 VRM 1.0 交付**（`references/body-rig-vrm.md`）
   - 直留混元 500k 原始高模身体与原生 4K/8K 贴图（禁全身 `Instant Meshes`），接入 Charakuru 51 骨绑定、零权重自动修复、30 指握拳校准与 SpringBone 物理摆动骨。

## 目录结构

- **技能入口**：[SKILL.md](./SKILL.md) ｜ [agents/openai.yaml](./agents/openai.yaml)
- **参考手册**：
  - [references/fast-neutral.md](./references/fast-neutral.md) — 四视图批处理与自主闭环指南
  - [references/neutral-gate.md](./references/neutral-gate.md) — 中性锁版门禁
  - [references/expressions.md](./references/expressions.md) — Pass 3 + Pass 4 表情制作与全 6 视角验收
  - [references/body-rig-vrm.md](./references/body-rig-vrm.md) — 身体高保真装配、绑骨与 VRM 1.0 交付
- **核心脚本（`scripts/`）**：`sr_views.py`、`multiview_batch.py`、`pass1_shape.py`、`pass2_face_reproject.py`、`pass3_open_topology.py`、`pass4_expressions.py`、`regression_guard.py`、`check_reset.py`、`neutral_*.py`。

## 快速使用（Pass 3 → Pass 4）

```powershell
# Pass 3：8K 无刘海对齐 + 3D 二面角分脸/发 + 无限锐利赛璐珞刘海 + 眼口流形开窗
python scripts/pass3_open_topology.py --stage all --config <pass3_job.json>

# Pass 4：VRoid 切向滑移闭眼 + 水密 3D 内卷唇腔/上牙/舌头 + 无损 <100MB 瘦身 + 全 6 视角验收板
python scripts/pass4_expressions.py --config <pass3_job.json> --prefix pass4_v1 --boards
```

> **参考致谢**：结合了本地 `Charakuru v2.0` 工作台、`3d-jianmo` 与 `Lida-V/3DCharaMakeSkills-Lida` 实战经验。
