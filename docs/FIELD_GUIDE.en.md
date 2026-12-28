# `mangakit` Field Guide: Real-World Pitfalls & Parameter Tuning

[简体中文](FIELD_GUIDE.md) | **English**

> Distilled from a full **113-page full-color 4-koma manga** localization run with multi-pass pixel-level audits. Every parameter, gating heuristic, and QA threshold in this guide was battle-tested in production to help both human typesetters and AI coding agents sidestep subtle failure modes.

---

## Contents

1. [Vertical Typesetting & OpenType Punctuation Traps](#1-vertical-typesetting--opentype-punctuation-traps)
2. [Edge-Preserving Cleaning Engine & 6 Difficult Bubble Recipes](#2-edge-preserving-cleaning-engine--6-difficult-bubble-recipes)
3. [Why You Must Never Abuse `white_fill` & Border-Damage Auditing](#3-why-you-must-never-abuse-white_fill--border-damage-auditing)
4. [Bubble Centering Law & Dual-Signal Pixel Alignment Auditing](#4-bubble-centering-law--dual-signal-pixel-alignment-auditing)
5. [Colored Original Ink, Handwritten Notes & In-Art Text](#5-colored-original-ink-handwritten-notes--in-art-text)
6. [Feathered Local AI Blending (100% Original Character Pixels)](#6-feathered-local-ai-blending-100-original-character-pixels)
7. [Multi-Agent Batch Localization QA Discipline](#7-multi-agent-batch-localization-qa-discipline)

---

## 1. Vertical Typesetting & OpenType Punctuation Traps

### 1.1 Differential Rotation of `…`, `—`, and `～`

Under Chromium / DirectWrite with CJK rounded fonts (such as `Resource Han Rounded`) in `writing-mode: vertical-rl`, punctuation marks behave inconsistently across OpenType `vert` / `vrt2` tables:

- **Ellipsis (`…`) and Em-dash (`—`)**: Relying purely on CSS `text-orientation: sideways` or `vert` often leaves them lying horizontally in rounded CJK fonts.
  - **Built-in solution**: `mangakit` automatically wraps every `…` and `—` in `<span class="v-rot">` (isolated `horizontal-tb`, `vert`/`vrt2` disabled, `transform: rotate(90deg)`).
- **Fullwidth Wave Dash (`～`, U+FF5E)**: **Never rotate `～` manually!** Rounded CJK fonts already rotate `～` vertically via their OpenType `vert` table; applying another 90° rotation flips it sideways again.

### 1.2 Tate-Chu-Yoko (TCY) & Fullwidth Punctuation Law

- Single exclamation / question marks **must use fullwidth** `！` / `？`. Any halfwidth `!`, `?`, `-`, `~`, `,`, or `.` in vertical text rotates sideways (`mangakit qc` flags these as `WARN`).
- Paired punctuation (`!?`, `?!`, `!!`, `！？`, `？！`, `！！`) and standalone 2-digit numbers (e.g., `15`, `88`) are automatically combined horizontally via CSS TCY (`auto_tcy: true`). For 3-digit numbers or custom clusters, wrap them explicitly as `<tcy>100</tcy>`.
- Prefer corner brackets `「」` over curly quotes `“”` for clean vertical alignment.

### 1.3 Font Size & Line-Height Guidelines (Reference: ~1080×1500 4-Koma Page)

Starting around `20–21px` looks sparse and underpowered on mobile screens. Tested baselines:

| Text Role (`role`) | Recommended `font_size` | `line_height` | Typical Use |
| --- | --- | --- | --- |
| `normal` / `soft` | `24–26px` | `1.16–1.22` | Standard speech bubbles |
| `narration` | `24–28px` (up to `30px` for short 2-char boxes) | `1.18–1.24` | Rectangular narration boxes (Serif) |
| `bold` | `27–34px` | `1.16–1.20` | Emphasis, punchlines, quips |
| `shout` | `29–36px` (up to `44px` in burst bubbles) | `1.12–1.18` | Shouting, dramatic shock |
| `handwritten` | `18–22px` | `1.15–1.20` | Outside-bubble doodles & side quips |
| `margin_note` | `16px` (`direction: "horizontal"`) | `1.30` | Footer translator notes (`注：…`, use sparingly) |

> **Watch the `autofit` log**: `mangakit build` prints any box that had to shrink to fit. If a box shrank by more than `2px` below your configured `font_size`, widen `box` or adjust manual line breaks (`\n`) rather than letting it shrink aggressively.

---

## 2. Edge-Preserving Cleaning Engine & 6 Difficult Bubble Recipes

### 2.1 Core Design: Why "+24px Expanded Enclosed Interior Gating" Matters

Erasing dark pixels naively inside a rectangular ROI inevitably carves ugly white notches out of railings, hair, or line art peeking into the corners of oval/cloud bubbles.

`mangakit`'s `bubble_ink` mode uses four layered protections:
1. **Expanded-window enclosed bright-region gate (`interior_only: true`)**: Expands the ROI by `24px` on all sides, locates the full enclosed bright bubble connected component, fills internal holes (where dark text sits), and intersects with the ROI. Expanding by `24px` is crucial — computing components strictly inside the ROI leaves stray horizontal strokes (`ー`, `〜`) right along ROI seams.
2. **Core-region dark low/medium-chroma exemption (`interior_core_px: 3`, `ink_max_chroma: 130`)**: Full-color manga frequently prints dialogue in **deep navy or dark violet ink** (`chroma 40–115`). Older filters mistook it for colored borders and left speckles. Inside the bubble core (interior eroded by `3px`), `mangakit` relaxes low-chroma gating for dark ink while keeping full protection for vivid decorations (pink speed-lines, red hearts, typically `chroma >= 170`).
3. **Automatic fill-mode switching (`fill_mode: "auto"`)**: If `> 4%` of non-ink pixels inside the bubble have visible tint or sparkles, it switches to OpenCV Telea `inpaint`; pure white bubbles receive clean white fill plus adjacent JPEG-ringing suppression.
4. **Protected sub-rectangles (`protect_rects`)**: Carve out any `[x, y, w, h]` zones inside a clean region that must remain byte-for-byte untouched (e.g., hand-drawn hearts, mini avatars, or universal `(笑)` marks).

### 2.2 Recipe Table for 6 Real-World Difficult Bubbles

| Scenario | Recommended Parameters | Why It Works & Pitfalls to Avoid |
| --- | --- | --- |
| **1. Standard white bubble with colored border** | `mode: "bubble_ink", fill_mode: "white", ink_luma: 225, ink_chroma: 55, dilate_px: 4` | Default `interior_only: true` hugs curved/cloud borders cleanly with zero edge clipping. |
| **2. Text touching a colored burst border (excluded by gate)** | Add a tight `rect` covering only the missed glyph on white: `interior_only: false, ink_chroma: 130, protect_chroma: 130, fill_mode: "white"` | Chroma `130` sits right between deep navy/violet ink (`<= 115`) and vivid pink spikes (`>= 170`). **Never** keep default `ink_chroma: 42` here — chroma 42–130 strokes get protected and inpainted into dark blue blobs. |
| **3. Pink / pastel / gradient bubbles** | **One single large `rect`** over the text area: `interior_only: false, fill_mode: "inpaint", ink_luma: 170, ink_chroma: 120, protect_chroma: 130, dilate_px: 3–4` | `ink_luma` **must stay strictly below background luma** (pastel pink is ~`205`), or the pink fill itself gets bleached white. One large rect avoids seam artifacts from stacking tiny rects. |
| **4. Yellow striped / plaid patterned bubbles** | Tight `rect` over text: `interior_only: false, fill_mode: "inpaint", ink_luma: 218, ink_chroma: 100, protect_chroma: 120, dilate_px: 2` | Avoid large `tinted: true` + inpaint (causes muddy gray smudges). Reducing `dilate_px` from `4` to `2` dramatically improves stripe continuity. For very dense patterns, use Section 6 AI local feather-blending. |
| **5. Saturated colored handwriting on a white bubble** | Tight `rect` (stay inside border!): `ink_luma: 150, ink_chroma: 255, protect_chroma: 255, ink_max_chroma: 255, ink_min_chroma: 90, dilate_px: 4, fill_mode: "white"` | `ink_min_chroma > 0` targets only saturated ink; cap `ink_luma` below surrounding pale tint; **do not use `inpaint`** (it bleeds nearby colored borders inward). |
| **6. Uniform solid-color profile cards / banners** | `mode: "solid_fill"` (optional `"bg_color": [R, G, B]`; auto-samples outer `6px` median when omitted) | Perfectly flat, artifact-free background restoration. |

---

## 3. Why You Must Never Abuse `white_fill` & Border-Damage Auditing

### The Anti-Pattern

In multi-agent batch runs, subagents often see 1–2 leftover ink specks and casually stack a `"mode": "white_fill"` rectangle on top of `bubble_ink`. That silently:
- Slices rectangular chunks out of curved cloud borders;
- Stamps stark white patches across pastel backgrounds or colored rims;
- Passes casual zoomed-out glances while looking broken at 100% zoom.

### Fix & Automated Audit

1. **Rule**: Tune `bubble_ink` or use a tight `polygon` instead of slapping `white_fill` near any colored outline.
2. **Audit every batch**:
   ```bash
   mangakit audit --fill --cleaned-dir cleaned --out-dir exports --sheet-dir qc pages
   ```
   This flags pixels inside clean rects that were visibly colored (`chroma >= 50`) in the original, turned pure white in `cleaned`, and sit within `2px` of remaining non-white border/background pixels, generating triple contact sheets (`qc/audit_fill_*.png`):
   - Low `edge_px` counts are occasionally harmless JPEG halos around dark navy ink;
   - **`edge_px >= 150` is almost always real border/background damage** — inspect the sheet and replace the offending `white_fill` with `bubble_ink` / `polygon` / `inpaint`.

---

## 4. Bubble Centering Law & Dual-Signal Pixel Alignment Auditing

### Why Naive Bounding Boxes Look Off-Center

Speech bubbles have **pointing tails, spikes, and asymmetric cloud lobes**. Centering text on the raw `bbox` from `detect.json` frequently pushes text noticeably toward the tail or uncomfortably close to one wall.

### Dual-Signal Pixel Alignment Audit (`mangakit audit --align`)

By comparing pixel diffs across `export`, `cleaned`, and `original`, `mangakit` checks four concrete metrics:

1. **Single-bubble 4-way margin symmetry (`single_offcenter`)**: For any dialogue box occupying a single connected white bubble, casts multiple scanlines across the rendered text span to measure median `(Left, Right, Top, Bottom)` clearances to the inner bubble wall (naturally ignoring tails). Flags `max(|L-R|/2, |T-B|/2) >= 10px` or `min_margin <= 3px`.
2. **Shift vs. original ink centroid (`jp_shift_clean`)**: Compares the rendered translated ink center against the erased original ink center.
3. **Border collision (`border_hits`)**: Measures the fraction of translated text pixels overlapping non-white pixels in `cleaned` (flags `>= 2.5%`).
4. **Configured box drift (`text_box_drift`)**: Flags cases where rendered ink drifts away from the configured `box` center (often due to stray blank lines or alignment settings).

```bash
mangakit audit --align --cleaned-dir cleaned --out-dir exports --sheet-dir qc pages
```
Outputs `qc/audit_alignment.json` plus sorted `original | export` sheets (`audit_offcenter.jpg`, `audit_vs_orig_shift.jpg`, `audit_border_hits.jpg`) so you can fix the worst outliers first.

---

## 5. Colored Original Ink, Handwritten Notes & In-Art Text

1. **Colored SFX, phone screens, signboards, and hand-drawn quips over art**:
   - Preserve the original artwork and place a compact `handwritten` or `note` translation nearby (`14–18px` with `stroke_color: "#FFFFFF", stroke_width: 3.5`) so original brushwork stays intact.
2. **Vivid colored dialogue inside bubbles**:
   - Batch runs often forget to set `color`, turning expressive colored lines into generic black text.
   - Run the colored-ink fidelity audit:
     ```bash
     mangakit audit --color --cleaned-dir cleaned --out-dir exports --sheet-dir qc pages
     ```
     It flags cleaned regions where vivid original ink (`chroma >= 80`, `>= 80px`) was replaced by plain black output, and **automatically samples the median `#RRGGBB` hex color** of the original ink so you can paste it directly into `texts[].color`.

---

## 6. Feathered Local AI Blending (100% Original Character Pixels)

For extreme backgrounds where traditional OpenCV cleaning falls short — floating borderless text over patterned wallpaper, clouds, pillows, or translucent glass/water bubbles — AI image editing is very effective, **if and only if you never use the full AI output directly**.

### Why Full-Page AI Replacement Fails

Even top image-editing models subtly shift character eyes, soften fine ink lines, and alter global color/sharpness across untouched panels.

### The Safe Pipeline: AI Fill + `mangakit blend --feather 17`

1. Run your preferred AI image editor to remove the floating text, producing `cleaned/ai_raw/010_ai.png`.
2. Composite **ONLY** the text rectangles back onto the lossless original with `17px` Gaussian feathering:
   ```bash
   mangakit blend \
     --orig raw/010.jpg \
     --ai cleaned/ai_raw/010_ai.png \
     --regions "120,760,210,160" "680,820,190,140" \
     --feather 17 \
     --out cleaned/ai_merged/010_clean.png
   ```
   If a text rectangle grazes a character's face, pass `--protect "280,790,60,70"` to hard-lock those pixels to the original.
3. Point `pages/010.json`'s `source` to `../cleaned/ai_merged/010_clean.png`, set `"mode": "none"` for that region, and render borderless text with subtle `shadow` or `stroke`.
4. Always rebuild with `--cleaned-dir` so `cleaned/010.cleaned.png` stays in sync with the new `source`.

---

## 7. Multi-Agent Batch Localization QA Discipline

1. **Gold-standard pilot batch first**: Hand-craft and approve 3–6 representative pages (dialogue, narration, burst bubbles, colored ink, profile cards) before launching batch agents; pass those approved JSONs as few-shot references.
2. **Per-page triple contact sheets (`mangakit sheet`)**:
   ```bash
   mangakit sheet --cleaned-dir cleaned --out-dir exports --sheet-dir qc --ids 044-050 pages
   ```
   Displays every text box side-by-side as `original | cleaned | export`, letting one quick glance catch omissions, mistranslations, residual ink, off-center text, and art collisions simultaneously.
3. **Never edit a suspected mistranslation from a tiny thumbnail**: Small kana look deceptively similar at low resolution. Always run `mangakit crop --scale 3` to inspect the raw strokes at 3× zoom before changing a line.
4. **Treat static `qc` residual-ink `WARN` as leads, not ground truth**: Static dark-blob checks have a low true-positive rate (~3–10%) because polka dots, background lines, and mini icons trigger false alarms. Confirm visually with `sheet` / `crop` instead of blindly adding `white_fill`.
5. **Watch for recurring LLM translation drift**:
   - Unintended Traditional/Simplified mixing or harsh internet slang (guard with `--tone-words`);
   - Invented temporal adverbs or subjects not present in the source;
   - Dropping causal connectors or soft sentence-ending tone to save space;
   - Guessing real-world song titles or Easter eggs on screens from memory instead of cropping at 3× to read the exact characters.
