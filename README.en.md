# mangakit

[![CI](https://github.com/rimesekai/mangakit/actions/workflows/ci.yml/badge.svg)](https://github.com/rimesekai/mangakit/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](pyproject.toml)

[简体中文](README.md) | **English**

> **Lossless comic cleaning, OpenType vertical typesetting, and pixel-level QC toolkit — built for Agent-Native manga localization.**

`mangakit` is a declarative manga & 4-koma comic localization toolkit battle-tested across **113 full-color 4-koma pages**. Every cleaning region, translated line, typography role, and coordinate is stored as plain JSON so original artwork stays 100% read-only and any revision re-renders losslessly in under a second. It also ships with a ready-to-use Agent Skill (`SKILL.md`) for Claude Code / Antigravity / Cursor and a pixel-level visual audit suite.

---

## Real-World Showcase (Before / After)

### 1. Standard 4-Koma Page: Dual-Font Vertical Typesetting & Edge-Preserving Cleaning

![mangakit Before / After Showcase](docs/assets/showcase_before_after.jpg)

> Single-page showcase featuring: **Serif narration + Rounded dialogue layering** · **Automatic 2-digit TCY (`15`)** · **Native vertical `<ruby>` furigana** · **Auto-rotated vertical ellipsis (`……`)** · **Lossless colored-border cleaning** · **Preserved in-art colored SFX with side note**.

### 2. Local AI Feathered Blending: Floating Text over Hair & Eyes (Episode 10, Panel 3)

![mangakit AI Feathered Blend Showcase](docs/assets/showcase_010_ai_blend.jpg)

> For floating Japanese text drawn directly over gradient hair and eye line art, **`mangakit blend --feather 17`** pastes **only** the AI-inpainted text rectangles back onto the original image with Gaussian feathering — keeping **character faces, eyes, and hair lines 100% original pixels**, followed by soft-shadowed white OpenType vertical typesetting.

### 3. Character Sheet: AI Gradient Cleanup & Horizontal Typography Hierarchy

![mangakit Character Sheet Before / After Showcase](docs/assets/showcase_haru_profile.jpg)

> For a borderless character profile card over a dark purple gradient staircase, AI feathered blending removes the original text cleanly while **horizontal typography roles (`profile_title` / `profile_label` / `profile_value`)** preserve the yellow-and-white visual hierarchy.
>
> *Original single-page and excerpt artwork © KAMITSUBAKI STUDIO / KAF's Comics, shown at reduced web resolution strictly for non-commercial technical demonstration. No full comic archives or raw page sets are included in this repository.*

---

## Key Features

- **Zero-Guesswork Bubble Detection (`detect` / `scaffold`)**: Detects speech bubbles and narration boxes, outputs `100px` coordinate debug grids (`*.grid.jpg`), and scaffolds portable relative-path `pages/<id>.json` configs.
- **Lossless Edge-Preserving Cleaning (`clean`)**:
  - `bubble_ink`: Uses an expanded (`+24px`) enclosed bright-region interior gate so curved/cloud colored borders stay untouched; handles deep navy/violet ink (`chroma 40–115`) inside the bubble core, colored handwriting (`ink_min_chroma`), hand-drawn doodle protection (`protect_rects`), and automatic `white` vs. `inpaint` selection.
  - `solid_fill`: Median-samples the outer ring for clean uniform-color profile cards and info boxes.
- **Feathered Local AI Blending (`blend`)**: For complex patterned backgrounds or floating text over art, paste **ONLY** the text rectangles from an AI-inpainted image back onto the lossless original with `17px` Gaussian feathering — keeping character faces and line art **100% original pixels**.
- **Publication-Grade OpenType Vertical Typesetting (`render`)**: Renders transparent text overlays via local headless Chrome/Edge/Chromium CDP and composites them losslessly with PIL:
  - Native `writing-mode: vertical-rl` with OpenType `vert`/`vrt2`;
  - Automatic per-glyph 90° rotation for `…` and `—` (without breaking native vertical `～`);
  - Automatic TCY (`text-combine-upright`) for `!?` / `?!` / `!!` and standalone 2-digit numbers;
  - Lightweight inline rich markup: `<tcy>`, `<ruby>base<rt>note</rt></ruby>`, `<b>`, `<shout>`, `<big>`, `<small>`;
  - Built-in box overflow auto-fitting (`autofit`) with console diagnostics.
- **Pixel-Level QC & Audit Suite (`qc` / `crop` / `sheet` / `audit`)**:
  - `qc`: Static checks for bounds, stale PNGs, leftover `TODO`s, sideways halfwidth punctuation in vertical text, font-size guidelines, and customizable tone red-flag lists.
  - `sheet`: Per-page triple contact sheets (`original | cleaned | export`) for every text box.
  - `crop`: Multi-region 2×–3× zoomed triple crops for close inspection.
  - `audit`: Three battle-tested pixel audits — **white-fill border damage (`--fill`)**, **dual-signal bubble centering & border collision (`--align`)**, and **vivid colored original ink fidelity (`--color`)**.
- **Agent-Native Skill & Field Guide**: Includes [`skills/mangakit/SKILL.md`](skills/mangakit/SKILL.md) and bilingual Field Guides ([English `docs/FIELD_GUIDE.en.md`](docs/FIELD_GUIDE.en.md) | [中文 `docs/FIELD_GUIDE.md`](docs/FIELD_GUIDE.md)).

---

## Quick Start

### 1. Install

Requires Python `>= 3.10` and a local Chromium-based browser (Google Chrome, Microsoft Edge, or Chromium).

```bash
git clone https://github.com/rimesekai/mangakit.git
cd mangakit

pip install -e .
# or
uv pip install -e .
```

### 2. Download Free Open-Source Fonts (Optional, SIL OFL 1.1)

Large font binaries are excluded from Git. Fetch the recommended **SIL OFL 1.1** CJK fonts (Resource Han Rounded CN, Noto Serif SC Variable, Yozai Regular) with the zero-dependency downloader:

```bash
python scripts/download_fonts.py --list
python scripts/download_fonts.py --dir fonts
```

> Even without downloading custom fonts, `mangakit` works out of the box by falling back gracefully to system CJK fonts.

### 3. Run the Zero-Copyright Synthetic Demo

```bash
python examples/generate_demo.py
```

Inspect generated outputs in `examples/out/` (gitignored): synthetic raw 4-koma PNG, `100px` detection grid, cleaned intermediate, final translated PNG, and triple QC contact sheet.

---

## CLI Reference

| Command | Purpose | Example |
| --- | --- | --- |
| `mangakit detect` | Detect bubbles and output `100px` grid images | `mangakit detect --out-dir detect raw/*.jpg` |
| `mangakit scaffold` | Generate starter page JSON from `.detect.json` | `mangakit scaffold detect/001.detect.json --out pages/001.json` |
| `mangakit build` | Clean + Chrome CDP vertical render + composite | `mangakit build --out-dir exports --cleaned-dir cleaned pages/` |
| `mangakit blend` | Feather-blend AI text regions onto original | `mangakit blend --orig raw/010.jpg --ai ai.png --regions "120,760,210,160" --out merged.png` |
| `mangakit qc` | Static checks over page configs & outputs | `mangakit qc --min-level WARN --cleaned-dir cleaned --out-dir exports pages/` |
| `mangakit sheet` | Per-page triple contact sheets | `mangakit sheet --cleaned-dir cleaned --out-dir exports --sheet-dir qc pages/` |
| `mangakit crop` | Zoomed multi-region triple crops | `mangakit crop --cleaned-dir cleaned --out-dir exports --ids 001 --regions "656,554,86,148" --scale 3 --out qc/zoom.png pages/` |
| `mangakit audit` | Border damage, centering & colored ink audits | `mangakit audit --all --cleaned-dir cleaned --out-dir exports --sheet-dir qc pages/` |

Set `MANGAKIT_CHROME` to override browser discovery and `MANGAKIT_FONTS_DIR` (or `--fonts-dir`) to specify a custom fonts directory.

---

## Install the Agent Skill

Copy [`skills/mangakit/`](skills/mangakit/) into your AI coding agent's skills folder:

- **Antigravity**: `~/.gemini/config/skills/mangakit/` (global) or `<project>/.agents/skills/mangakit/`
- **Claude Code**: `~/.claude/skills/mangakit/` or `<project>/.claude/skills/mangakit/`

---

## Sister Project, Documentation & License

- **Sister Project (Agent-Native Localization Suite)**: [**`rimesekai/fansubkit`**](https://github.com/rimesekai/fansubkit) — End-to-end VTuber & Japanese radio fansub toolkit (expressive multi-font dual-stroke ASS engine, 3-tier free ASR, cross-platform burn & 2x2 QA, and multimodal checks).
- **Field Guide (Pitfalls & Parameter Tuning)**: [English `docs/FIELD_GUIDE.en.md`](docs/FIELD_GUIDE.en.md) | [简体中文 `docs/FIELD_GUIDE.md`](docs/FIELD_GUIDE.md)
- **License**: Licensed under the [MIT License](LICENSE).
- **Copyright Notice**: Aside from a few downscaled Before/After demonstration images in the README (original artwork © KAMITSUBAKI STUDIO / KAF's Comics, used strictly for non-commercial technical showcase), this repository contains **no comic page sets or translated archives**; the runnable demo (`examples/generate_demo.py`) is 100% procedurally synthesized. Always respect copyright holders' policies and avoid committing copyrighted comic pages or archives to public repositories (`.gitignore` excludes `raw/`, `cleaned/`, `exports/`, `*.zip`, `*.cbz` by default).
