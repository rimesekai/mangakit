---
name: mangakit
description: >-
  Agent-Native manga and 4-koma comic localization workflow powered by `mangakit`:
  detect speech bubbles with 100px coordinate grids, perform lossless edge-preserving
  text cleaning (plus feathered AI local blending when needed), render OpenType
  vertical/horizontal Chinese typesetting via headless Chrome CDP, and verify quality
  with triple contact sheets, white-fill damage audits, pixel-level centering audits,
  and colored-ink fidelity audits. Use when translating, cleaning, typesetting, or
  QA-auditing comic/manga pages.
---

# mangakit — Agent-Native Manga Localization Skill

Use this skill whenever an AI coding agent is asked to translate, clean, typeset, or QA-audit full-color or monochrome manga / 4-koma comic pages using `mangakit`.

## Core Philosophy

1. **Never overwrite originals**: Keep source images strictly read-only. Every edit lives in declarative `pages/<id>.json` configs so any wording, font size, or coordinate tweak re-renders losslessly in under 1 second.
2. **Zero coordinate guesswork**: Always run `mangakit detect` first to generate a `100px` coordinate grid (`*.grid.jpg`) and bounding boxes (`*.detect.json`) before authoring `clean[]` and `texts[]`.
3. **Edge-preserving cleaning first, AI local feather-blending only when necessary**:
   - Standard white / tinted bubbles -> `bubble_ink` (protects colored borders and sparkles automatically).
   - **Never stack `white_fill` rectangles on top of `bubble_ink`** — it clips bubble borders and backgrounds.
   - Complex patterns / floating text over character art -> AI inpaint, then run `mangakit blend --feather 17` to paste **ONLY** the text rectangles back onto the lossless original so faces and line art remain 100% original pixels.
   - Hand-drawn SFX, colored callouts, phone screens, and signboards -> preserve original art and place a compact white-stroked translation note nearby unless full redraw is explicitly requested.
4. **Pixel-level QA is mandatory**: Static warnings are only leads. Always inspect visual triple sheets (`original | cleaned | export`) and run `mangakit audit --all` before declaring a batch done.

## Standard 5-Step Workflow

### Step 1: Detect & Scaffold
```bash
mangakit detect --out-dir detect raw/001.jpg
mangakit scaffold detect/001.detect.json --out pages/001.json --id 001 --output-name 001_zh.png
```
Inspect `detect/001.grid.jpg` visually together with the raw image to confirm all bubbles, handwritten notes, narration boxes, and SFX.

### Step 2: Author `pages/<id>.json`
Key schema fields:
- `source`: relative path from the JSON file to the original (or AI-blended) image.
- `output_name`: output PNG filename inside `--out-dir`.
- `clean[]`: list of regions (`rect: [x,y,w,h]`, `ellipse: [cx,cy,rx,ry]`, or `polygon: [[x,y],...]`).
  - Default mode: `"mode": "bubble_ink"` with enclosed bright-region interior gating (`interior_only: true`).
  - Optional tuning keys: `ink_luma`, `ink_chroma`, `protect_chroma`, `dilate_px`, `fill_mode` (`auto`|`white`|`inpaint`), `interior_only`, `interior_core_px`, `ink_dark`, `ink_max_chroma`, `ink_min_chroma`, `tinted`, `protect_rects`.
- `texts[]`: list of typeset text boxes:
  - `id`, `role`, `box: [x,y,w,h]`, `text`, `font_size`, `direction` (`vertical`|`horizontal`), `line_height`, `color`, `stroke_color`, `stroke_width`, `shadow`, `rotate`, `auto_fit`, `auto_tcy`.
  - Supported inline rich tags: `<tcy>15</tcy>`, `<ruby>主<rt>注</rt></ruby>`, `<b>`, `<shout>`, `<big>`, `<small>`, `<br>` / `\n`.

### Step 3: Build Lossless PNG + Cleaned Intermediate
Always pass `--cleaned-dir` so downstream QC and audits compare against the exact cleaned base:
```bash
mangakit build --out-dir exports --cleaned-dir cleaned pages/001.json
```
Check `autofit=[...]` logs in stdout: if a box shrank by more than 2px below your target font size, widen `box` or adjust manual line breaks (`\n`).

### Step 4: Visual Triple Sheet & Pixel-Level Audits
```bash
# 1. Static checks (bounds, TODOs, stale PNGs, vertical halfwidth punctuation, center shift)
mangakit qc --min-level WARN --cleaned-dir cleaned --out-dir exports pages

# 2. Per-page triple contact sheet (original | cleaned | export)
mangakit sheet --cleaned-dir cleaned --out-dir exports --sheet-dir qc --ids 001 pages

# 3. Deep pixel-level audits (white-fill damage + bubble centering + colored ink fidelity)
mangakit audit --all --cleaned-dir cleaned --out-dir exports --sheet-dir qc pages

# 4. High-magnification 3x crop on any suspicious bubble
mangakit crop --cleaned-dir cleaned --out-dir exports --ids 001 \
  --regions "656,554,86,148" --scale 3 --out qc/001_zoom.png pages
```

### Step 5: Refine & Re-render
Fix coordinates, cleaning parameters, or phrasing in `pages/<id>.json`, then re-run `mangakit build` and `mangakit audit --all` until:
- `qc` reports **0 ERROR** and **0 vertical halfwidth punctuation WARN**;
- `audit --fill` confirms **0 clipped borders / whitened colored backgrounds**;
- `audit --align` confirms **0 visibly off-center or border-colliding dialogue bubbles**;
- `audit --color` confirms **vivid colored original text keeps matching color** (or stays intentionally preserved).

## Typography & Centering Rules

| Role | Recommended Font Size (1080×1500 page) | Typical Use |
| --- | --- | --- |
| `normal` / `soft` | `24–26px` | Standard dialogue bubbles |
| `narration` | `24–28px` (short 2-char box up to `30px`) | Narration boxes (Serif) |
| `bold` | `27–34px` | Emphasis / punchlines |
| `shout` | `29–36px` (bursts up to `44px`) | Shouting / dramatic shock |
| `handwritten` | `18–22px` | Side quips, hand-drawn notes |
| `margin_note` | `16px` horizontal (`direction: "horizontal"`) | Footer translator notes (`注：...`) |

- **Vertical punctuation**:
  - Use fullwidth `！` / `？` for single marks; avoid halfwidth `!`, `?`, `-`, `~`, `,`, `.` in vertical mode.
  - `…` and `—` are rotated 90° automatically by `mangakit`; **never** manually rotate `～` (OpenType `vert` handles it natively).
  - Paired `!?` / `?!` / `!!` and standalone 2-digit numbers auto-combine horizontally via CSS TCY.
  - Use `「」` for quotes.
- **Geometric centering**: Align `box` to the main body of the oval/cloud bubble, excluding the speech tail or tiny spikes.

## Hard-Earned Pitfalls (Read `docs/FIELD_GUIDE.en.md` / `docs/FIELD_GUIDE.md` for Full Recipes)

- **Deep navy / violet ink specks**: Covered automatically inside the eroded bubble core (`ink_max_chroma=130`). If ink touches a colored border and gets excluded by `interior_only`, add a tight region with `interior_only: false, ink_chroma: 130, protect_chroma: 130, fill_mode: "white"`.
- **Pink / gradient / patterned bubbles**: Use a single clean rect covering the text with `interior_only: false, fill_mode: "inpaint", ink_luma: 170–218` (strictly lower than the background luma!), `dilate_px: 2–3`.
- **Colored handwriting on white bubble**: Set `ink_min_chroma: 90, ink_luma: 150, ink_chroma: 255, protect_chroma: 255, ink_max_chroma: 255, fill_mode: "white"`.
- **Keep hand-drawn doodles inside a bubble**: Pass `"protect_rects": [[x, y, w, h]]` inside the clean region.
- **When delegating batches to subagents**: Never let subagents spam `white_fill` patches or skip visual verification; always run `mangakit sheet` and `mangakit audit --all` at the coordinator level, and zoom in (`crop --scale 3`) before changing any translation you suspect is wrong.
