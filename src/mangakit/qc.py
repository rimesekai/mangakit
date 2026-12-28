"""Static QC, zoomed multi-region crops, and per-page triple contact sheets for mangakit."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .render import resolve_source_path

# Optional built-in coarse/slang tone red-flag list (can be overridden via --tone-words or disabled)
DEFAULT_TONE_RED_WORDS: list[str] = [
    "没戏", "硬闯", "搞定", "整活", "好嘞", "老铁", "绝了", "牛逼", "卧槽", "牛啊", "666",
    "咋", "俺", "咱", "贼", "扯淡",
]

# Recommended vertical manga font-size ranges per role (px)
ROLE_SIZE_RANGE: dict[str, tuple[int, int]] = {
    "normal": (22, 27),
    "soft": (22, 27),
    "narration": (22, 30),
    "bold": (27, 36),
    "shout": (27, 44),
    "handwritten": (18, 23),
}

HALFWIDTH_PUNCT = re.compile(r"[!?~\-,.:;]")


def load_ui_font(size: int = 14) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    """Load a legible CJK-capable label font across Windows, macOS, and Linux, falling back safely."""
    candidates = [
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _load_rgb(path: Path) -> np.ndarray:
    return np.array(Image.open(path).convert("RGB"))


def _residual_ink(rgb: np.ndarray, rect: list[int], inset: int = 5) -> tuple[int, int, list[tuple[int, int, int, int, int]]]:
    """Count dark low-chroma specks left inside rect that do NOT touch the inset border."""
    h, w = rgb.shape[:2]
    x, y, rw, rh = [int(round(v)) for v in rect]
    x1, y1 = max(0, x + inset), max(0, y + inset)
    x2, y2 = min(w, x + rw - inset), min(h, y + rh - inset)
    if x2 - x1 < 8 or y2 - y1 < 8:
        return 0, 0, []
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    chroma = rgb.max(axis=2).astype(np.int16) - rgb.min(axis=2).astype(np.int16)
    dark = ((gray < 175) & (chroma < 45))[y1:y2, x1:x2].astype(np.uint8)
    n, _labels, stats, _ = cv2.connectedComponentsWithStats(dark, connectivity=8)
    sub_w, sub_h = x2 - x1, y2 - y1
    res_px = 0
    clusters: list[tuple[int, int, int, int, int]] = []
    for i in range(1, n):
        bx, by, bw, bh, area = [int(v) for v in stats[i]]
        touches = bx <= 0 or by <= 0 or bx + bw >= sub_w or by + bh >= sub_h
        if not touches and area >= 3:
            res_px += area
            clusters.append((x1 + bx, y1 + by, bw, bh, area))
    return res_px, len(clusters), clusters


def _rect_center(r: list[int]) -> tuple[float, float]:
    x, y, w, h = r
    return x + w / 2.0, y + h / 2.0


def _tag(level: str, tid: str, msg: str) -> dict[str, Any]:
    return {"level": level, "id": tid, "msg": msg}


def find_export(page_cfg: dict[str, Any], export_dir: Path, stem: str) -> Path:
    name = page_cfg.get("output_name") or f"{stem}.png"
    return export_dir / name


def qc_page(
    page_cfg: dict[str, Any],
    cleaned_path: Path | None,
    export_path: Path | None,
    json_path: Path,
    tone_red_words: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Run static quality checks over a single page config and its rendered outputs."""
    issues: list[dict[str, Any]] = []
    texts = page_cfg.get("texts", [])
    cleans = page_cfg.get("clean", [])
    red_words = DEFAULT_TONE_RED_WORDS if tone_red_words is None else tone_red_words

    # Stale or missing export PNG
    if export_path is not None and export_path.exists():
        if export_path.stat().st_mtime + 1 < json_path.stat().st_mtime:
            issues.append(_tag("WARN", "-", f"Export PNG is older than JSON: {export_path.name}"))
    else:
        issues.append(_tag("ERROR", "-", f"Missing export PNG: {export_path}"))

    # Duplicate text IDs / orphan clean entries
    tids = [t.get("id") for t in texts]
    for i, v in enumerate(tids):
        if v is not None and v in tids[:i]:
            issues.append(_tag("ERROR", str(v), "Duplicate id in texts[]"))

    clean_by_id = {c.get("id"): c for c in cleans if c.get("id")}
    text_by_id = {t.get("id"): t for t in texts if t.get("id")}
    for cid, c in clean_by_id.items():
        matched = any(
            cid == tid or cid.startswith(str(tid) + "_") or str(tid).startswith(cid + "_")
            for tid in text_by_id
        )
        if not matched and c.get("mode", "bubble_ink") != "none":
            issues.append(_tag("INFO", str(cid), "Cleaned region has no matching text entry (ignore if intentional)"))

    # Source dimensions
    src = resolve_source_path(page_cfg["source"], config_path=json_path)
    if not src.exists():
        issues.append(_tag("ERROR", "-", f"Source image does not exist: {src}"))
        return issues
    with Image.open(src) as im:
        width, height = im.size

    cleaned_rgb = _load_rgb(cleaned_path) if cleaned_path and cleaned_path.exists() else None

    for t in texts:
        tid = str(t.get("id"))
        role = t.get("role", "normal")
        box = t.get("box")
        text = t.get("text", "")
        if not box or len(box) != 4:
            issues.append(_tag("ERROR", tid, "Missing or invalid box [x, y, w, h]"))
            continue
        x, y, bw, bh = box
        if x < 0 or y < 0 or x + bw > width or y + bh > height:
            issues.append(_tag("ERROR", tid, f"box out of bounds {box} (image {width}x{height})"))

        plain = re.sub(r"<[^>]+>", "", text)
        if "TODO" in plain:
            issues.append(_tag("ERROR", tid, f"Unfinished TODO placeholder: {plain.replace(chr(10), '/')}"))

        if red_words:
            hit = [w_ for w_ in red_words if w_ in plain]
            if hit:
                issues.append(_tag("WARN", tid, f"Tone red-flag words {hit}: {plain.replace(chr(10), '/')}"))

        # Vertical halfwidth punctuation check (excluding <tcy> spans and auto-TCY pairs)
        if t.get("direction", "vertical") == "vertical" and t.get("auto_tcy", True):
            stripped = re.sub(r"<tcy>.*?</tcy>", "", text)
            stripped = re.sub(r"(!\?|\?!|!!)", "", stripped)
            if HALFWIDTH_PUNCT.search(stripped):
                issues.append(_tag("WARN", tid, f"Halfwidth punctuation in vertical text (rotates sideways): {plain.replace(chr(10), '/')}"))

        rng = ROLE_SIZE_RANGE.get(role)
        fs = float(t.get("font_size", 26))
        if rng and not (rng[0] <= fs <= rng[1]):
            issues.append(_tag("INFO", tid, f"font_size {fs:g} outside {role} guideline {rng[0]}-{rng[1]}"))

        c = clean_by_id.get(tid)
        if c is not None and "rect" in c:
            tcx, tcy = _rect_center(box)
            ccx, ccy = _rect_center(c["rect"])
            dx, dy = tcx - ccx, tcy - ccy
            if abs(dx) > 8 or abs(dy) > 10:
                issues.append(_tag("WARN", tid, f"Text box center shifted vs clean rect: dx={dx:+.0f} dy={dy:+.0f}"))
            if cleaned_rgb is not None and c.get("mode", "bubble_ink") == "bubble_ink":
                res, ncl, clusters = _residual_ink(cleaned_rgb, c["rect"])
                if res >= 6:
                    cl = ", ".join(f"({a},{b})" for a, b, *_ in clusters[:4])
                    issues.append(_tag("WARN", tid, f"Possible residual ink {res}px/{ncl} clusters @ {cl} (rect {c['rect']})"))

    return issues


def run_qc(
    page_files: list[Path],
    cleaned_dir: Path,
    export_dir: Path,
    min_level: str = "INFO",
    as_json: bool = False,
    tone_red_words: list[str] | None = None,
) -> int:
    order = {"ERROR": 0, "WARN": 1, "INFO": 2}
    min_rank = order[min_level]
    total = {"ERROR": 0, "WARN": 0, "INFO": 0}
    report: dict[str, list[dict[str, Any]]] = {}
    for pf in page_files:
        cfg = json.loads(pf.read_text(encoding="utf-8"))
        cleaned = cleaned_dir / f"{pf.stem}.cleaned.png"
        export = find_export(cfg, export_dir, pf.stem)
        issues = qc_page(
            cfg,
            cleaned if cleaned.exists() else None,
            export,
            pf,
            tone_red_words=tone_red_words,
        )
        issues = [i for i in issues if order[i["level"]] <= min_rank]
        report[pf.stem] = issues
        for i in issues:
            total[i["level"]] += 1
        if not as_json:
            if not issues:
                head = f"[qc] {pf.stem}: OK"
            else:
                e = sum(1 for i in issues if i["level"] == "ERROR")
                w = sum(1 for i in issues if i["level"] == "WARN")
                inf = sum(1 for i in issues if i["level"] == "INFO")
                head = f"[qc] {pf.stem}: E{e} W{w} I{inf}"
            print(head)
            for i in issues:
                print(f"    {i['level']:<5} {i['id']}: {i['msg']}")
    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"[qc] Total: ERROR={total['ERROR']} WARN={total['WARN']} INFO={total['INFO']}")
    return 0 if total["ERROR"] == 0 else 1


def parse_rect(s: str) -> list[int]:
    parts = [int(v.strip()) for v in s.replace("，", ",").split(",")]
    if len(parts) != 4:
        raise ValueError(f"rect expects 4 integers x,y,w,h: {s}")
    return parts


def run_crop(
    page_files: list[Path],
    cleaned_dir: Path,
    export_dir: Path,
    regions: list[list[int]],
    out_path: Path,
    scale: float = 2.0,
    pad: int = 8,
    label: bool = True,
    mode: str = "triple",
) -> Path:
    """Tile zoomed crops of original | cleaned | export for close inspection."""
    tiles: list[list[Image.Image]] = []
    for pf in page_files:
        cfg = json.loads(pf.read_text(encoding="utf-8"))
        src = resolve_source_path(cfg["source"], config_path=pf)
        cleaned = cleaned_dir / f"{pf.stem}.cleaned.png"
        export = find_export(cfg, export_dir, pf.stem)
        if mode == "triple":
            imgs = [src, cleaned, export]
        elif mode == "pair":
            imgs = [src, export]
        else:
            imgs = [export]
        opened = [Image.open(p).convert("RGB") for p in imgs if p and p.exists()]
        if not opened:
            continue
        for r in regions:
            x, y, w, h = r
            x1, y1 = max(0, x - pad), max(0, y - pad)
            x2, y2 = min(opened[0].width, x + w + pad), min(opened[0].height, y + h + pad)
            row = []
            for im in opened:
                cr = im.crop((x1, y1, x2, y2))
                cr = cr.resize((max(1, int(cr.width * scale)), max(1, int(cr.height * scale))), Image.Resampling.LANCZOS)
                if label:
                    d = ImageDraw.Draw(cr)
                    bx1, by1 = (x - x1) * scale, (y - y1) * scale
                    bx2, by2 = (x + w - x1) * scale, (y + h - y1) * scale
                    d.rectangle([bx1, by1, bx2, by2], outline=(230, 40, 60), width=1)
                row.append(cr)
            tiles.append(row)

    if not tiles:
        raise ValueError("No valid images/regions found to crop.")

    gap = 6
    cols = max(len(r) for r in tiles)
    cw = max(t.width for r in tiles for t in r)
    ch = max(t.height for r in tiles for t in r)
    out = Image.new("RGB", (cols * (cw + gap) + gap, len(tiles) * (ch + gap) + gap), (90, 90, 96))
    for ri, row in enumerate(tiles):
        for ci, t in enumerate(row):
            out.paste(t, (gap + ci * (cw + gap), gap + ri * (ch + gap)))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out.save(out_path)
    print(f"[crop] {out_path} ({out.width}x{out.height}, {len(tiles)} regions x {cols})")
    return out_path


def run_sheet(
    page_files: list[Path],
    cleaned_dir: Path,
    export_dir: Path,
    out_dir: Path,
    scale: float = 2.0,
    cols: int = 2,
    nrows: int = 4,
    pad: int = 10,
    max_tile_w: int = 480,
) -> list[Path]:
    """Generate per-page triple contact sheets (original | cleaned | export) for every text box."""
    font = load_ui_font(14)
    out_dir.mkdir(parents=True, exist_ok=True)
    created: list[Path] = []

    for pf in page_files:
        cfg = json.loads(pf.read_text(encoding="utf-8"))
        src_p = resolve_source_path(cfg["source"], config_path=pf)
        cln_p = cleaned_dir / f"{pf.stem}.cleaned.png"
        exp_p = find_export(cfg, export_dir, pf.stem)
        if not (src_p.exists() and cln_p.exists() and exp_p.exists()):
            print(f"[sheet] skip {pf.stem}: missing src/cleaned/export")
            continue

        src = Image.open(src_p).convert("RGB")
        cln = Image.open(cln_p).convert("RGB")
        exp = Image.open(exp_p).convert("RGB")

        entries: list[tuple[str, list[Image.Image]]] = []
        for t in cfg.get("texts", []):
            x, y, w, h = [int(round(v)) for v in t["box"]]
            crop_box = (max(0, x - pad), max(0, y - pad), min(src.width, x + w + pad), min(src.height, y + h + pad))
            tiles = []
            for im in (src, cln, exp):
                cr = im.crop(crop_box)
                sc = scale
                if cr.width * sc > max_tile_w:
                    sc = max_tile_w / max(1, cr.width)
                cr = cr.resize((max(1, int(cr.width * sc)), max(1, int(cr.height * sc))), Image.Resampling.LANCZOS)
                tiles.append(cr)
            dir_tag = " H" if t.get("direction") == "horizontal" else ""
            label = f"{t.get('id')} [{t.get('role', 'normal')}{dir_tag}] fs={t.get('font_size')} box={t['box']}"
            entries.append((label, tiles))

        if not entries:
            continue

        per_sheet = max(1, cols * nrows)
        chunks = [entries[i : i + per_sheet] for i in range(0, len(entries), per_sheet)]
        gap, lh = 6, 22
        for idx, sh in enumerate(chunks, 1):
            ew = max(t.width for _, ts in sh for t in ts)
            eh = max(t.height for _, ts in sh for t in ts)
            cw, ch = ew * 3 + gap * 2, eh + lh
            actual_rows = (len(sh) + cols - 1) // cols
            out = Image.new("RGB", (cols * (cw + gap) + gap, actual_rows * (ch + gap) + gap), (72, 74, 82))
            d = ImageDraw.Draw(out)
            for i, (lbl, ts) in enumerate(sh):
                r, c = divmod(i, cols)
                left, top = gap + c * (cw + gap), gap + r * (ch + gap)
                d.text((left, top), lbl[:64], fill=(255, 245, 210), font=font)
                for ci, tile in enumerate(ts):
                    out.paste(tile, (left + ci * (ew + gap), top + lh))
            out_path = out_dir / f"sheet_{pf.stem}_{idx}.png"
            out.save(out_path)
            created.append(out_path)
            print(f"[sheet] {out_path} ({out.width}x{out.height}, {len(sh)} boxes)")

    return created
