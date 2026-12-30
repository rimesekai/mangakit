# mangakit

[![CI](https://github.com/rimesekai/mangakit/actions/workflows/ci.yml/badge.svg)](https://github.com/rimesekai/mangakit/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](pyproject.toml)

**简体中文** | [English](README.en.md)

> **Lossless comic cleaning, OpenType vertical typesetting, and pixel-level QC toolkit — built for Agent-Native manga localization.**
>
> 无损护边去字 · 无头 Chrome OpenType 日式竖排渲染 · AI 局部羽化融合 · 像素级质检审计套件（附标准 Agent Skill）

`mangakit` 是一套经过 **113 页全彩四格漫画** 完整汉化实战打磨的声明式漫画嵌字工具链。所有去字区域、译文、字体角色与坐标全部沉淀为纯文本 JSON 配置，原图只读零修改，改字秒级无损重渲；同时内置面向 AI Agent（Claude Code / Antigravity / Cursor 等）的标准 `SKILL.md` 与全套像素级视觉审计命令。

---

## 实拍效果对比（Before / After）

### 1. 基础四格漫画：双字体竖排与护边去字

![mangakit Before / After Showcase](docs/assets/showcase_before_after.jpg)

> 单页实测涵盖：**宋体旁白 + 圆体对白双字体分层** · **两位数 `15` 自动纵中横（TCY）** · **原生竖排 `<ruby>` 旁注** · **竖排省略号 `……` 旋转** · **彩色边框无损护边去字** · **画内彩底特效字保留原画 + 侧边译注**。

### 2. AI 局部羽化融合：浮空字压发梢与眼眸（第 10 话第 3 格）

![mangakit AI Feathered Blend Showcase](docs/assets/showcase_010_ai_blend.jpg)

> 面对直接压在粉发渐变与眼睛边缘的悬浮日文，仅将 AI 去字结果的文字矩形通过 **`mangakit blend --feather 17`** 局部高斯羽化贴回原图，**人物面部、瞳孔与发丝线条保持 100% 原始像素**，再以柔和深紫投影叠排白色竖排译文。

### 3. 人设设定卡：AI 渐变底去字与横排分层排版

![mangakit Character Sheet Before / After Showcase](docs/assets/showcase_haru_profile.jpg)

> 针对无气泡框、暗紫渐变楼梯底的人设设定卡，结合 AI 局部羽化去字与 **横排多角色字体（`profile_title` / `profile_label` / `profile_value`）** 精确对齐复原原版黄白信息层级。
>
> *展示用单页与局部裁切原作版权归属 © KAMITSUBAKI STUDIO /《花譜漫画》，仅作非营利开源排版引擎技术演示，本仓库不含任何完整原图集或成品合集。*

---

## 核心特性

- **零盲猜气泡探测（`detect` / `scaffold`）**：自动识别全彩/黑白漫画中的白气泡与旁白框，输出带 `100px` 坐标网格的调试图（`*.grid.jpg`），并一键生成标准 `pages/<id>.json` 骨架。
- **护边无损去字引擎（`clean`）**：
  - `bubble_ink`：外扩 `24px` 封闭亮区门控，自动贴合云朵/椭圆彩色边框零损伤；内置深藏青/深紫墨迹核心区豁免、鲜艳装饰保护、`ink_min_chroma` 彩色手写体擦除、`protect_rects` 局部手绘保护、自动 `white` / `inpaint` 切换。
  - `solid_fill`：自动采样框外中位色，适合纯色底设定卡/说明框。
- **AI 局部羽化融合（`blend`）**：遇到极复杂花底/浮空字时，只把 AI 去字结果的文字矩形经 `17px` 高斯羽化贴回原图，**100% 保留人物面部与线条原始像素**。
- **出版级 OpenType 竖排渲染（`render`）**：基于本机无头 Chrome/Edge CDP 渲染透明文字层再 PIL Alpha 无损合成，原生支持：
  - `writing-mode: vertical-rl` + OpenType `vert`/`vrt2`；
  - `…` / `—` 自动逐字 90° 旋转（且不误转 `～`）；
  - `!?` / `?!` / `!!` 与两位数自动纵中横（TCY）；
  - `<ruby>主字<rt>旁注</rt></ruby>`、`<shout>`、`<big>`、`<small>` 轻量行内富文本；
  - 文本框自动防溢出缩字（`autofit`）及溢出日志提示。
- **实战像素级质检与审计套件（`qc` / `crop` / `sheet` / `audit`）**：
  - `qc`：静态检查越界、过期 PNG、`TODO` 遗漏、竖排半角符号横倒、字号区间、可选口吻红线词；
  - `sheet`：按页生成「原图 | 去字图 | 成品」逐气泡三联对照联系表；
  - `crop`：任意多区域 2×–3× 放大三联裁切；
  - `audit`：一键运行三大深度审计——**白块削边损伤审计（`--fill`）**、**双信号气泡居中与撞边审计（`--align`）**、**原画彩字保真审计（`--color`）**，自动输出图文报告。
- **Agent-Native Skill 开箱即用**：附带 [`skills/mangakit/SKILL.md`](skills/mangakit/SKILL.md) 与完整实战调参文档 [`docs/FIELD_GUIDE.md`](docs/FIELD_GUIDE.md)。

---

## 工作流一览

```text
原图 (只读)
  │
  ├─► mangakit detect    ──► 100px 坐标网格 (*.grid.jpg) + 气泡坐标 (*.detect.json)
  ├─► mangakit scaffold  ──► 初始配置骨架 (pages/001.json)
  │     └─ (复杂花底按需) AI 去字 ──► mangakit blend --feather 17 ──► 无损局部融合底图
  ├─► 填写译文/坐标/参数 ──► pages/001.json
  ├─► mangakit build     ──► 去字中间图 (cleaned/) + 无损成品 PNG (exports/)
  └─► mangakit qc / sheet / audit --all / crop ──► 零损伤、零偏心、零漏彩字验收
```

---

## 快速开始

### 1. 安装

需要 Python `>= 3.10` 以及本机已安装任意 Chromium 系浏览器（Google Chrome / Microsoft Edge / Chromium）。

```bash
git clone https://github.com/rimesekai/mangakit.git
cd mangakit

# 推荐使用 uv 或 pip 以可编辑模式安装
pip install -e .
# 或
uv pip install -e .
```

### 2. 下载推荐免费商用字体（可选，SIL OFL 1.1）

仓库不包含几十 MB 的二进制字体文件；运行自带的零依赖下载脚本即可一键拉取全部推荐字体（资源圆体 CN + Noto Serif SC 可变宋体 + 悠哉手写体，全部为 **SIL OFL 1.1** 免费商用授权）：

```bash
# 查看字体清单与授权
python scripts/download_fonts.py --list

# 下载到 ./fonts 目录（国内可加 --mirror https://ghfast.top/）
python scripts/download_fonts.py --dir fonts
```

> 即使暂不下载字体，`mangakit` 也会自动优雅回退到系统自带中文字体（苹方 / 微软雅黑 / Noto Sans CJK 等），可直接运行 Demo。

### 3. 运行零版权风险的合成示例 Demo

仓库自带全程序合成的原创 4 格漫画测试生成器（不含任何第三方版权图片），一条命令即可体验从探测、渲染到三联表与深度审计的完整闭环：

```bash
python examples/generate_demo.py
```

生成的示例文件位于 `examples/out/`（已被 `.gitignore` 忽略），包含：
- `demo_raw.png`（程序合成的原画四格图，含白泡、彩边泡、深蓝墨迹、粉底泡、手绘彩字）
- `detect/demo_raw.grid.jpg`（100px 坐标网格与气泡标注）
- `cleaned/demo_page.cleaned.png`（无损去字中间图）
- `exports/demo_page_zh.png`（中文竖排无损成品 PNG）
- `qc/sheet_demo_page_1.png`（逐气泡「原图 | 去字图 | 成品」三联验收图）

---

## CLI 命令速查

| 命令 | 作用 | 示例 |
| --- | --- | --- |
| `mangakit detect` | 探测气泡并生成 100px 坐标网格图 | `mangakit detect --out-dir detect raw/*.jpg` |
| `mangakit scaffold` | 从 `.detect.json` 生成页配置骨架 | `mangakit scaffold detect/001.detect.json --out pages/001.json` |
| `mangakit build` | 无损去字 + Chrome 竖排渲染 + Alpha 合成 | `mangakit build --out-dir exports --cleaned-dir cleaned pages/` |
| `mangakit blend` | 将 AI 去字结果按矩形区域羽化贴回原图 | `mangakit blend --orig raw/010.jpg --ai ai.png --regions "120,760,210,160" --out merged.png` |
| `mangakit qc` | 静态规则质检（越界/残影/标点/字号/口吻） | `mangakit qc --min-level WARN --cleaned-dir cleaned --out-dir exports pages/` |
| `mangakit sheet` | 生成每页逐气泡三联对照表 | `mangakit sheet --cleaned-dir cleaned --out-dir exports --sheet-dir qc pages/` |
| `mangakit crop` | 指定坐标高倍三联放大裁切 | `mangakit crop --cleaned-dir cleaned --out-dir exports --ids 001 --regions "656,554,86,148" --scale 3 --out qc/zoom.png pages/` |
| `mangakit audit` | 白块损伤 / 像素居中 / 原画彩字深度审计 | `mangakit audit --all --cleaned-dir cleaned --out-dir exports --sheet-dir qc pages/` |

> 提示：在类 Unix Shell / Git Bash 中，`--ids` 支持多参数，请将位置参数 `pages/` 放在 `--ids` 之前或最后独立传入；也支持 `1-10` 闭区间写法。自定义浏览器路径可设环境变量 `MANGAKIT_CHROME`，自定义字体目录可设 `MANGAKIT_FONTS_DIR` 或传入 `--fonts-dir`。

---

## 安装 Agent Skill（Claude Code / Antigravity / Cursor）

将 [`skills/mangakit/`](skills/mangakit/) 复制到你所用 AI Coding Agent 的技能目录即可直接激活完整漫画汉化工作流：

- **Antigravity**：复制到 `~/.gemini/config/skills/mangakit/`（全局）或 `<project>/.agents/skills/mangakit/`（项目级）
- **Claude Code**：复制到 `~/.claude/skills/mangakit/` 或 `<project>/.claude/skills/mangakit/`

---

## 目录结构

```text
mangakit/
├── src/mangakit/
│   ├── detect.py          # 气泡探测 + 100px 网格 + JSON 骨架生成
│   ├── clean.py           # 护边无损去字引擎 + AI 局部高斯羽化融合
│   ├── render.py          # 跨平台无头 Chrome CDP OpenType 竖排渲染与合成
│   ├── qc.py              # 静态质检 + 多区放大裁剪 + 逐气泡三联表
│   ├── audit.py           # 白块损伤 / 像素居中与撞边 / 原画彩字三大审计
│   └── cli.py             # 统一命令行入口
├── scripts/
│   └── download_fonts.py  # 零依赖 SIL OFL 1.1 免费商用字体下载器
├── skills/mangakit/
│   └── SKILL.md           # 标准 Agent Skill 规范
├── docs/
│   ├── FIELD_GUIDE.md     # 实战避坑与调参指南（中文）
│   ├── FIELD_GUIDE.en.md  # Field Guide: pitfalls & parameter tuning (English)
│   └── assets/            # README 对比展示图
├── examples/
│   ├── generate_demo.py   # 零版权合成四格测试生成器 & 端到端演示
│   └── sample_page.json   # 标准页配置 Schema 参考
├── tests/
│   └── test_smoke.py      # 全链路自动化冒烟测试
├── pyproject.toml
├── .gitignore
└── LICENSE                # MIT
```

---

## 姊妹项目与版权说明

- **姊妹项目（Agent-Native 本地化套件）**：[**`rimesekai/fansubkit`**](https://github.com/rimesekai/fansubkit) — 端到端 VTuber 与日语电台熟肉工具链（资源圆体 + 7 种情绪字体双层描边柔影 ASS 引擎、免费三档 ASR、跨平台压制验收与多模态 QA）。
- **实战避坑与调参指南**：[中文版 `docs/FIELD_GUIDE.md`](docs/FIELD_GUIDE.md) | [English `docs/FIELD_GUIDE.en.md`](docs/FIELD_GUIDE.en.md)
- **开源协议**：本项目代码与文档采用 [MIT License](LICENSE)。
- **版权声明**：除 README 中少量缩放展示用的 Before/After 效果对比图（原作 © KAMITSUBAKI STUDIO /《花譜漫画》，仅作非营利技术演示）外，本仓库**不包含任何完整漫画原图、批量成品或译文合集**；可运行示例 `examples/generate_demo.py` 完全由代码即时合成。请在遵守原作品版权政策前提下使用本工具，勿将受版权保护的原图集或成片批量提交至公开仓库（`.gitignore` 已默认屏蔽 `raw/`、`cleaned/`、`exports/`、`*.zip`、`*.cbz` 等目录与归档）。
