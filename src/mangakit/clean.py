"""Lossless background-preserving text cleaning and feathered AI region blending for full-color manga."""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np
from PIL import Image


def _build_roi_mask(shape_hw: tuple[int, int], region: dict[str, Any]) -> np.ndarray:
    """Create a uint8 (0/255) mask for a rect, ellipse, or polygon region."""
    h, w = shape_hw
    mask = np.zeros((h, w), dtype=np.uint8)
    if "polygon" in region and region["polygon"]:
        pts = np.array(region["polygon"], dtype=np.int32).reshape((-1, 1, 2))
        cv2.fillPoly(mask, [pts], 255)
    elif "ellipse" in region and region["ellipse"]:
        cx, cy, rx, ry = [int(round(v)) for v in region["ellipse"]]
        cv2.ellipse(mask, (cx, cy), (rx, ry), 0, 0, 360, 255, -1)
    elif "rect" in region and region["rect"]:
        x, y, rw, rh = [int(round(v)) for v in region["rect"]]
        x1 = max(0, x)
        y1 = max(0, y)
        x2 = min(w, x + rw)
        y2 = min(h, y + rh)
        if x2 > x1 and y2 > y1:
            mask[y1:y2, x1:x2] = 255
    return mask


def _build_bubble_interior_mask(
    patch: np.ndarray,
    sub_roi: np.ndarray,
    protect_chroma: int = 45,
    ink_dark: int = 150,
    ink_max_chroma: int = 130,
    tinted: bool = False,
) -> np.ndarray | None:
    """Find the enclosed bubble interior using the full expanded patch so ROI seams never leave specks.

    tinted=True: treat any reasonably bright pixel (gray >= 215) as interior regardless of chroma, for
    yellow / pastel patterned bubbles whose stripes would otherwise be expelled and shield the ink on them.
    """
    cmax = patch.max(axis=2).astype(np.int16)
    cmin = patch.min(axis=2).astype(np.int16)
    chroma = (cmax - cmin).astype(np.uint8)
    gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)

    if tinted:
        non_border = gray >= 215
        bright_bg = non_border.copy()
    else:
        # Colored bubble borders have high chroma (>= protect_chroma) and are not very bright.
        # Pastel sparkles inside bubbles are very bright (gray >= 238), so keep them as interior.
        non_border = (gray >= 236) | (chroma < protect_chroma)
        bright_bg = (gray >= 230) & ((chroma < protect_chroma) | (gray >= 238))

    if not np.any(bright_bg):
        return None

    # Find connected components across the full expanded patch, then keep only components overlapping sub_roi
    num_labels, labels, _stats, _ = cv2.connectedComponentsWithStats(
        bright_bg.astype(np.uint8) * 255, connectivity=8
    )
    if num_labels <= 1:
        return None

    overlaps: list[tuple[int, int]] = []
    roi_bool = sub_roi > 0
    for i in range(1, num_labels):
        ov = int(np.sum((labels == i) & roi_bool))
        if ov >= 200:
            overlaps.append((i, ov))

    if not overlaps:
        return None

    overlaps.sort(key=lambda t: t[1], reverse=True)
    max_ov = overlaps[0][1]

    kept = np.zeros_like(sub_roi)
    for lbl, ov in overlaps:
        if ov >= max(200, int(max_ov * 0.18)):
            kept[labels == lbl] = 255

    # Fill all internal holes (the dark text ink sits as holes inside the bright bubble component)
    contours, _ = cv2.findContours(kept, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    filled = np.zeros_like(kept)
    cv2.drawContours(filled, contours, -1, 255, thickness=-1)

    # Erode 1px only along the true bubble boundary (far from ROI seams)
    k3 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    filled = cv2.erode(filled, k3, iterations=1)
    # Drop colored decor/stroke pixels, but keep genuinely dark ones: deep navy/violet ink has chroma 40-115
    # and would otherwise be expelled from the interior, surviving as specks after cleaning. Vivid decor
    # (pink speed-lines, hearts; chroma >= ink_max_chroma) stays expelled so it is never touched.
    filled[(~non_border) & ((gray >= ink_dark) | (chroma >= ink_max_chroma))] = 0
    return filled


def _clean_bubble_ink(
    bgr: np.ndarray,
    roi_mask: np.ndarray,
    ink_luma: int = 190,
    ink_chroma: int = 42,
    protect_chroma: int = 45,
    dilate_px: int = 3,
    fill_mode: str = "auto",
    interior_only: bool = True,
    interior_core_px: int = 3,
    ink_dark: int = 150,
    ink_max_chroma: int = 130,
    tinted: bool = False,
    ink_min_chroma: int = 0,
) -> np.ndarray:
    """Remove dark low-chroma printed ink inside roi_mask while preserving colored borders & decorations.

    ink_min_chroma > 0 flips the target to saturated ink (e.g. purple marker handwriting on a white
    bubble): only pixels with chroma >= ink_min_chroma are erased, so pale tinted background survives.
    """
    ys, xs = np.where(roi_mask > 0)
    if len(ys) == 0:
        return bgr

    y1 = max(0, int(ys.min()) - 24)
    y2 = min(bgr.shape[0], int(ys.max()) + 25)
    x1 = max(0, int(xs.min()) - 24)
    x2 = min(bgr.shape[1], int(xs.max()) + 25)

    patch = bgr[y1:y2, x1:x2].copy()
    sub_roi = roi_mask[y1:y2, x1:x2]

    # Restrict strictly to enclosed bubble interior so curved/cloud bubbles never leak onto outer background
    effective_roi = sub_roi
    interior = None
    if interior_only:
        interior = _build_bubble_interior_mask(
            patch,
            sub_roi,
            protect_chroma=protect_chroma,
            ink_dark=ink_dark,
            ink_max_chroma=ink_max_chroma,
            tinted=tinted,
        )
        if interior is not None and np.any(interior > 0):
            effective_roi = cv2.bitwise_and(sub_roi, interior)

    cmax = patch.max(axis=2).astype(np.int16)
    cmin = patch.min(axis=2).astype(np.int16)
    chroma = (cmax - cmin).astype(np.uint8)
    gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)

    # Deep navy / violet ink has chroma 40-115 and can be mistaken for a colored border.
    # Inside the enclosed bubble core (interior eroded by a few px), drop low-chroma gating for dark pixels
    # while vivid decor (chroma >= ink_max_chroma) keeps full protection.
    core = np.zeros_like(sub_roi)
    if interior_only and interior is not None and np.any(interior > 0):
        kc = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (interior_core_px * 2 + 1,) * 2)
        core = cv2.erode(effective_roi, kc)
    vivid = chroma >= ink_max_chroma

    ink_core = (effective_roi > 0) & (gray < ink_luma) & ((chroma < ink_chroma) | ((core > 0) & ~vivid))
    if ink_min_chroma > 0:
        ink_core &= chroma >= ink_min_chroma

    if dilate_px > 0 and np.any(ink_core):
        k = dilate_px * 2 + 1
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
        dilated = cv2.dilate(ink_core.astype(np.uint8) * 255, kernel) > 0
    else:
        dilated = ink_core

    colored_border = (chroma >= protect_chroma) & ((core == 0) | vivid)
    erase_mask = (dilated & (effective_roi > 0) & (~colored_border)).astype(np.uint8) * 255

    if not np.any(erase_mask):
        return bgr

    chosen_fill = fill_mode
    if chosen_fill == "auto":
        non_ink = (effective_roi > 0) & (erase_mask == 0)
        if np.any(non_ink):
            bg_pixels = patch[non_ink]
            bg_chroma = bg_pixels.max(axis=1).astype(np.int16) - bg_pixels.min(axis=1).astype(np.int16)
            bg_gray = cv2.cvtColor(bg_pixels.reshape(-1, 1, 3), cv2.COLOR_BGR2GRAY).ravel()
            tinted_ratio = float(np.mean((bg_chroma > 18) | (bg_gray < 240)))
            chosen_fill = "inpaint" if tinted_ratio > 0.04 else "white"
        else:
            chosen_fill = "white"

    if chosen_fill == "white":
        clean_patch = patch.copy()
        clean_patch[erase_mask > 0] = (255, 255, 255)
        ringing = (effective_roi > 0) & (chroma < 16) & (gray > 195) & (gray < 254)
        if np.any(erase_mask):
            rk = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
            near_ink = cv2.dilate(erase_mask, rk) > 0
            clean_patch[ringing & near_ink] = (255, 255, 255)
    else:
        clean_patch = cv2.inpaint(patch, erase_mask, inpaintRadius=3, flags=cv2.INPAINT_TELEA)

    out = bgr.copy()
    out[y1:y2, x1:x2] = clean_patch
    return out


def _clean_solid_fill(
    bgr: np.ndarray,
    roi_mask: np.ndarray,
    bg_color_rgb: list[int] | None = None,
    sample_margin: int = 6,
) -> np.ndarray:
    """Fill a region on a uniform-color background (e.g. character profile cards)."""
    ys, xs = np.where(roi_mask > 0)
    if len(ys) == 0:
        return bgr

    if bg_color_rgb is not None:
        r, g, b = bg_color_rgb
        fill_bgr = (int(b), int(g), int(r))
    else:
        k = sample_margin * 2 + 1
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (k, k))
        outer = (cv2.dilate(roi_mask, kernel) > 0) & (roi_mask == 0)
        if np.any(outer):
            med = np.median(bgr[outer], axis=0)
            fill_bgr = (int(round(med[0])), int(round(med[1])), int(round(med[2])))
        else:
            fill_bgr = (255, 255, 255)

    out = bgr.copy()
    out[roi_mask > 0] = fill_bgr
    return out


def clean_image(pil_img: Image.Image, clean_regions: list[dict[str, Any]]) -> Image.Image:
    """Apply lossless region-based cleaning to a PIL Image and return RGB/RGBA PIL Image."""
    has_alpha = pil_img.mode == "RGBA"
    rgb = np.array(pil_img.convert("RGB"))
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    h, w = bgr.shape[:2]

    for region in clean_regions:
        mode = region.get("mode", "bubble_ink")
        if mode == "none":
            continue
        roi_mask = _build_roi_mask((h, w), region)
        for pr in region.get("protect_rects", []) or []:
            px, py, pw, ph = [int(round(v)) for v in pr]
            roi_mask[max(0, py) : min(h, py + ph), max(0, px) : min(w, px + pw)] = 0
        if mode == "bubble_ink":
            bgr = _clean_bubble_ink(
                bgr,
                roi_mask,
                ink_luma=int(region.get("ink_luma", 190)),
                ink_chroma=int(region.get("ink_chroma", 42)),
                protect_chroma=int(region.get("protect_chroma", 45)),
                dilate_px=int(region.get("dilate_px", 3)),
                fill_mode=str(region.get("fill_mode", "auto")),
                interior_only=bool(region.get("interior_only", True)),
                interior_core_px=int(region.get("interior_core_px", 3)),
                ink_dark=int(region.get("ink_dark", 150)),
                ink_max_chroma=int(region.get("ink_max_chroma", 130)),
                tinted=bool(region.get("tinted", False)),
                ink_min_chroma=int(region.get("ink_min_chroma", 0)),
            )
        elif mode == "solid_fill":
            bgr = _clean_solid_fill(
                bgr,
                roi_mask,
                bg_color_rgb=region.get("bg_color"),
                sample_margin=int(region.get("sample_margin", 6)),
            )
        elif mode == "white_fill":
            bgr[roi_mask > 0] = (255, 255, 255)
        else:
            raise ValueError(f"Unsupported clean mode: {mode}")

    out_rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    if has_alpha:
        alpha = np.array(pil_img.split()[-1])
        return Image.fromarray(np.dstack([out_rgb, alpha]), mode="RGBA")
    return Image.fromarray(out_rgb, mode="RGB")


def blend_ai_regions(
    orig_img: Image.Image,
    ai_img: Image.Image,
    regions: list[dict[str, Any]],
    feather_px: int = 17,
) -> Image.Image:
    """Composite ONLY specified text regions from an AI-inpainted image onto the lossless original.

    Preserves 100% original pixels for character faces, line art, and untouched backgrounds while
    smoothly feathering AI-cleaned text regions back in.
    """
    orig_rgb = np.array(orig_img.convert("RGB"), dtype=np.float32)
    h, w = orig_rgb.shape[:2]

    if ai_img.size != (w, h):
        ai_resized = ai_img.convert("RGB").resize((w, h), Image.Resampling.LANCZOS)
    else:
        ai_resized = ai_img.convert("RGB")
    ai_rgb = np.array(ai_resized, dtype=np.float32)

    combined_mask = np.zeros((h, w), dtype=np.uint8)
    for reg in regions:
        m = _build_roi_mask((h, w), reg)
        for pr in reg.get("protect_rects", []) or []:
            px, py, pw, ph = [int(round(v)) for v in pr]
            m[max(0, py) : min(h, py + ph), max(0, px) : min(w, px + pw)] = 0
        combined_mask = cv2.bitwise_or(combined_mask, m)

    if feather_px > 0:
        k = feather_px if feather_px % 2 == 1 else feather_px + 1
        alpha = cv2.GaussianBlur(combined_mask.astype(np.float32) / 255.0, (k, k), 0)
    else:
        alpha = combined_mask.astype(np.float32) / 255.0

    alpha3 = alpha[:, :, None]
    blended = np.clip(orig_rgb * (1.0 - alpha3) + ai_rgb * alpha3, 0, 255).astype(np.uint8)
    if orig_img.mode == "RGBA":
        orig_a = np.array(orig_img.split()[-1])
        return Image.fromarray(np.dstack([blended, orig_a]), mode="RGBA")
    return Image.fromarray(blended, mode="RGB")
