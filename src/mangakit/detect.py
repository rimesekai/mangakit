"""Bubble & narration box detector, 100px coordinate grid generator, and page JSON scaffolder."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw


def detect_bubbles(
    image_path: str | Path,
    min_area: int = 1800,
    panel_height: int = 320,
) -> dict[str, Any]:
    """Detect white speech bubbles and narration boxes inside comic panels."""
    pil_im = Image.open(image_path).convert("RGB")
    w, h = pil_im.size
    rgb = np.array(pil_im)
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

    cmax = bgr.max(axis=2).astype(np.int16)
    cmin = bgr.min(axis=2).astype(np.int16)
    chroma = (cmax - cmin).astype(np.uint8)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)

    # White/near-white interior OR dark low-chroma ink inside bubbles
    # Colored borders (chroma >= 30) act as walls
    bubble_interior = ((gray >= 235) & (chroma <= 24)) | ((gray < 200) & (chroma <= 28))

    # Flood-fill outer page margin starting from the 4 corners so page white border is excluded
    inv = bubble_interior.astype(np.uint8) * 255
    ff_mask = np.zeros((h + 2, w + 2), dtype=np.uint8)
    work = inv.copy()
    for sx, sy in [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]:
        if work[sy, sx] == 255:
            cv2.floodFill(work, ff_mask, (sx, sy), 128)

    enclosed = (work == 255).astype(np.uint8) * 255
    k3 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    enclosed = cv2.morphologyEx(enclosed, cv2.MORPH_OPEN, k3)

    num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(enclosed, connectivity=8)

    candidates: list[dict[str, Any]] = []
    for i in range(1, num_labels):
        x, y, bw, bh, area = [int(v) for v in stats[i]]
        if area < min_area or bw < 35 or bh < 45:
            continue
        if bw > w * 0.7 or bh > h * 0.45:
            continue

        comp_mask = labels[y : y + bh, x : x + bw] == i
        sub_gray = gray[y : y + bh, x : x + bw]
        sub_chroma = chroma[y : y + bh, x : x + bw]

        white_ratio = float(np.mean((sub_gray[comp_mask] >= 235) & (sub_chroma[comp_mask] <= 24)))
        ink_pixels = int(np.sum((sub_gray[comp_mask] < 170) & (sub_chroma[comp_mask] <= 32)))
        if white_ratio < 0.45 or ink_pixels < 60:
            continue

        ink_mask = comp_mask & (sub_gray < 175) & (sub_chroma <= 32)
        iys, ixs = np.where(ink_mask)
        if len(iys) == 0:
            continue
        ix1 = x + int(ixs.min())
        iy1 = y + int(iys.min())
        ix2 = x + int(ixs.max())
        iy2 = y + int(iys.max())

        pad_x = max(8, int(bw * 0.09))
        pad_y = max(10, int(bh * 0.08))
        sx = x + pad_x
        sy = y + pad_y
        sw = max(20, bw - pad_x * 2)
        sh = max(20, bh - pad_y * 2)

        fill_ratio = area / float(bw * bh)
        kind = "narration" if fill_ratio > 0.88 else "speech"

        candidates.append(
            {
                "kind": kind,
                "bbox": [x, y, bw, bh],
                "safe_box": [sx, sy, sw, sh],
                "ink_bbox": [ix1, iy1, ix2 - ix1 + 1, iy2 - iy1 + 1],
                "center": [int(round(centroids[i][0])), int(round(centroids[i][1]))],
                "area": area,
                "fill_ratio": round(fill_ratio, 3),
            }
        )

    # Reading order: panel row (top-to-bottom), then right-to-left (Japanese manga order)
    step = max(1, int(panel_height))
    candidates.sort(key=lambda c: (c["center"][1] // step, -c["center"][0]))
    for idx, c in enumerate(candidates, 1):
        c["id"] = f"b{idx:02d}"

    return {
        "image": str(image_path),
        "width": w,
        "height": h,
        "bubbles": candidates,
    }


def save_debug_grid(image_path: str | Path, detection: dict[str, Any], out_path: str | Path) -> None:
    """Save an annotated debug image with 100px grid + detected bubble boxes and IDs."""
    im = Image.open(image_path).convert("RGBA")
    w, h = im.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    for gx in range(100, w, 100):
        draw.line([(gx, 0), (gx, h)], fill=(0, 140, 255, 70), width=1)
        draw.text((gx + 2, 4), str(gx), fill=(0, 90, 200, 220))
    for gy in range(100, h, 100):
        draw.line([(0, gy), (w, gy)], fill=(0, 140, 255, 70), width=1)
        draw.text((4, gy + 2), str(gy), fill=(0, 90, 200, 220))

    for b in detection["bubbles"]:
        x, y, bw, bh = b["bbox"]
        ix, iy, iw, ih = b["ink_bbox"]
        color = (220, 30, 80, 220) if b["kind"] == "speech" else (30, 130, 30, 220)
        draw.rectangle([x, y, x + bw, y + bh], outline=color, width=2)
        draw.rectangle([ix, iy, ix + iw, iy + ih], outline=(255, 140, 0, 200), width=1)
        label = f"{b['id']} ({x},{y},{bw}x{bh})"
        draw.rectangle([x, max(0, y - 16), x + len(label) * 7 + 4, y], fill=color)
        draw.text((x + 2, max(0, y - 15)), label, fill=(255, 255, 255, 255))

    out = Image.alpha_composite(im, overlay).convert("RGB")
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    out.save(out_path, quality=92)


def detect_to_files(
    image_path: str | Path,
    out_json: str | Path,
    out_grid: str | Path | None = None,
    min_area: int = 1800,
    panel_height: int = 320,
) -> dict[str, Any]:
    det = detect_bubbles(image_path, min_area=min_area, panel_height=panel_height)
    Path(out_json).parent.mkdir(parents=True, exist_ok=True)
    Path(out_json).write_text(json.dumps(det, ensure_ascii=False, indent=2), encoding="utf-8")
    if out_grid is not None:
        save_debug_grid(image_path, det, out_grid)
    return det


def scaffold_page_config(
    detection: dict[str, Any],
    page_id: str,
    out_json_path: str | Path,
    output_name: str | None = None,
    title: str | None = None,
    source_path: str | Path | None = None,
    panel_tiers: int = 4,
    include_narration: bool = True,
) -> dict[str, Any]:
    """Generate a starter page JSON config from detection results using portable relative source paths."""
    out_p = Path(out_json_path)
    src_raw = Path(source_path) if source_path is not None else Path(detection["image"])
    try:
        rel_src = os.path.relpath(src_raw.resolve(), out_p.parent.resolve()).replace("\\", "/")
    except ValueError:
        rel_src = str(src_raw).replace("\\", "/")

    w = max(1, int(detection.get("width", 1080)))
    h = max(1, int(detection.get("height", 1500)))
    tier_h = max(1, h / float(max(1, panel_tiers)))

    clean: list[dict[str, Any]] = []
    texts: list[dict[str, Any]] = []
    groups: dict[tuple[int, str], list[dict[str, Any]]] = {}

    for b in detection.get("bubbles", []):
        kind = b.get("kind", "speech")
        if kind == "narration" and not include_narration:
            continue
        cx, cy = b["center"]
        panel = min(panel_tiers - 1, int(cy // tier_h)) + 1
        col = "l" if cx < w / 3.0 else ("m" if cx < w * 2.0 / 3.0 else "r")
        groups.setdefault((panel, col), []).append(b)

    for (panel, col), bs in sorted(groups.items()):
        for k, b in enumerate(bs, 1):
            tid = f"p{panel}_{col}{k}" if len(bs) > 1 else f"p{panel}_{col}"
            x, y, bw, bh = b["bbox"]
            rect = [x + 3, y + 3, max(8, bw - 6), max(8, bh - 6)]
            clean.append(
                {
                    "id": tid,
                    "mode": "bubble_ink",
                    "fill_mode": "auto",
                    "ink_luma": 225,
                    "ink_chroma": 55,
                    "dilate_px": 4,
                    "rect": rect,
                }
            )
            role = "narration" if b.get("kind") == "narration" else "normal"
            texts.append(
                {
                    "id": tid,
                    "role": role,
                    "font_size": 25 if role == "narration" else 24,
                    "box": b["safe_box"],
                    "text": "〔TODO〕",
                }
            )

    cfg = {
        "id": page_id,
        "title": title or f"Page {page_id}",
        "source": rel_src,
        "output_name": output_name or f"{page_id}.png",
        "clean": clean,
        "texts": texts,
    }
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return cfg
