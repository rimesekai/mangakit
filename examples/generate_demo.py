#!/usr/bin/env python3
"""Generate a 100% original, zero-copyright synthetic 4-koma comic page and run the full mangakit pipeline."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from mangakit.audit import audit_alignment, audit_colors, audit_fill  # noqa: E402
from mangakit.detect import detect_to_files  # noqa: E402
from mangakit.qc import load_ui_font, run_qc, run_sheet  # noqa: E402
from mangakit.render import ChromeOverlayRenderer, render_page  # noqa: E402


def _draw_vertical_mock_text(
    draw: ImageDraw.ImageDraw,
    columns: list[str],
    center_x: int,
    center_y: int,
    font_size: int = 24,
    fill: tuple[int, int, int] = (32, 34, 42),
    col_gap: int = 34,
    row_gap: int = 28,
) -> None:
    """Draw simple vertical placeholder text strokes (right-to-left) for testing cleaning."""
    font = load_ui_font(font_size)
    n_cols = len(columns)
    total_w = (n_cols - 1) * col_gap
    start_x = center_x + total_w // 2
    for ci, col_text in enumerate(columns):
        cx = start_x - ci * col_gap
        total_h = (len(col_text) - 1) * row_gap
        start_y = center_y - total_h // 2
        for ri, ch in enumerate(col_text):
            cy = start_y + ri * row_gap
            draw.text((cx, cy), ch, fill=fill, font=font, anchor="mm")


def create_synthetic_4koma(out_path: Path) -> Path:
    """Create a 1080x1500 full-color synthetic 4-koma comic page covering all core mangakit scenarios."""
    w, h = 1080, 1500
    im = Image.new("RGB", (w, h), (255, 255, 255))
    draw = ImageDraw.Draw(im)

    panels = [
        (60, 56, 1020, 356, (218, 236, 255), (120, 165, 225)),   # Panel 1: sky blue
        (60, 392, 1020, 692, (255, 228, 238), (225, 130, 165)),  # Panel 2: pastel pink
        (60, 728, 1020, 1028, (216, 244, 229), (105, 185, 145)), # Panel 3: mint green
        (60, 1064, 1020, 1364, (252, 234, 186), (225, 175, 85)), # Panel 4: warm cream yellow
    ]
    for x1, y1, x2, y2, bg, border in panels:
        draw.rectangle([x1, y1, x2, y2], fill=bg, outline=border, width=4)

    # Simple geometric mascot silhouettes in each panel (never touched by bubble_ink!)
    for idx, (x1, y1, x2, y2, _bg, border) in enumerate(panels):
        mx = 500 if idx != 3 else 360
        my = (y1 + y2) // 2 + 20
        draw.ellipse([mx - 65, my - 65, mx + 65, my + 65], fill=(255, 244, 232), outline=(90, 72, 68), width=4)
        draw.ellipse([mx - 26, my - 14, mx - 12, my], fill=(60, 52, 58))
        draw.ellipse([mx + 12, my - 14, mx + 26, my], fill=(60, 52, 58))
        draw.arc([mx - 18, my + 8, mx + 18, my + 32], start=15, end=165, fill=(215, 95, 115), width=3)

    # Panel 1 right: white oval bubble with vivid pink border + deep navy ink (chroma ~60)
    draw.ellipse([732, 72, 968, 308], fill=(255, 255, 255), outline=(235, 95, 155), width=5)
    _draw_vertical_mock_text(draw, ["テスト一", "深藍文字"], 850, 190, fill=(38, 44, 96))

    # Panel 1 left: white narration rectangle with blue border
    draw.rectangle([104, 88, 276, 292], fill=(255, 255, 255), outline=(80, 135, 215), width=4)
    _draw_vertical_mock_text(draw, ["第一幕", "ナレ枠"], 190, 190, fill=(35, 35, 42))

    # Panel 2 right: pastel pink tinted bubble with dark text (tests inpaint mode)
    draw.ellipse([722, 418, 962, 638], fill=(255, 218, 230), outline=(220, 85, 130), width=5)
    _draw_vertical_mock_text(draw, ["ピンク泡", "背景維持"], 842, 528, fill=(40, 35, 45))

    # Panel 2 left: white bubble with a vivid red heart icon (tests protect_rects!)
    draw.ellipse([106, 416, 344, 640], fill=(255, 255, 255), outline=(230, 120, 160), width=5)
    _draw_vertical_mock_text(draw, ["保護枠", "テスト"], 225, 514, fill=(35, 35, 42))
    # Draw vivid red doodle heart at bottom-left edge inside bubble
    draw.ellipse([136, 566, 154, 584], fill=(235, 55, 85))
    draw.ellipse([150, 566, 168, 584], fill=(235, 55, 85))
    draw.polygon([(137, 578), (167, 578), (152, 598)], fill=(235, 55, 85))

    # Panel 3 right: white bubble with vivid blue colored ink (tests ink_min_chroma & color fidelity!)
    draw.ellipse([732, 760, 964, 984], fill=(255, 255, 255), outline=(85, 175, 135), width=5)
    _draw_vertical_mock_text(draw, ["青文字", "色再現"], 848, 872, fill=(38, 103, 212))

    # Panel 4 right: large white bubble with vivid purple border for shout/vertical punctuation showcase
    draw.ellipse([690, 1090, 970, 1330], fill=(255, 255, 255), outline=(150, 68, 225), width=6)
    _draw_vertical_mock_text(draw, ["縦書き", "記号検証", "完成！"], 830, 1210, fill=(30, 30, 38))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    im.save(out_path, format="PNG")
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic demo comic and run end-to-end mangakit pipeline.")
    parser.add_argument("--out-root", default=str(REPO_ROOT / "examples" / "out"))
    parser.add_argument("--fonts-dir", default=None, help="Optional fonts directory (defaults to ./fonts or system fallback)")
    args = parser.parse_args()

    out_root = Path(args.out_root).resolve()
    raw_path = out_root / "demo_raw.png"
    detect_dir = out_root / "detect"
    pages_dir = out_root / "pages"
    cleaned_dir = out_root / "cleaned"
    exports_dir = out_root / "exports"
    qc_dir = out_root / "qc"

    print(f"[demo] 1/5 Generating synthetic 4-koma image -> {raw_path}")
    create_synthetic_4koma(raw_path)

    print(f"[demo] 2/5 Detecting bubbles & 100px coordinate grid -> {detect_dir}")
    det = detect_to_files(raw_path, detect_dir / "demo_raw.detect.json", detect_dir / "demo_raw.grid.jpg")
    print(f"       Detected {len(det['bubbles'])} bubbles.")

    # Copy sample_page.json into examples/out/pages/demo_page.json
    sample_cfg = json.loads((REPO_ROOT / "examples" / "sample_page.json").read_text(encoding="utf-8"))
    page_json = pages_dir / "demo_page.json"
    pages_dir.mkdir(parents=True, exist_ok=True)
    page_json.write_text(json.dumps(sample_cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"[demo] 3/5 Building lossless cleaned & translated PNG -> {exports_dir}")
    with ChromeOverlayRenderer(fonts_dir=args.fonts_dir) as renderer:
        logs = render_page(
            sample_cfg,
            exports_dir / sample_cfg["output_name"],
            renderer=renderer,
            save_cleaned_path=cleaned_dir / "demo_page.cleaned.png",
            config_path=page_json,
        )
    print(f"       Build finished (autofit={logs}).")

    print("[demo] 4/5 Running static QC & generating triple contact sheet...")
    rc = run_qc([page_json], cleaned_dir, exports_dir, min_level="WARN")
    run_sheet([page_json], cleaned_dir, exports_dir, qc_dir, scale=1.5, cols=2, nrows=4)

    print("[demo] 5/5 Running deep pixel-level audit suite (fill / alignment / color)...")
    fill_hits = audit_fill([page_json], cleaned_dir, exports_dir, sheet_dir=qc_dir)
    align_rep = audit_alignment([page_json], cleaned_dir, exports_dir, sheet_dir=qc_dir)
    color_hits = audit_colors([page_json], cleaned_dir, exports_dir, sheet_dir=qc_dir)

    print(
        f"[demo] Summary: qc_rc={rc} | fill_damage={len(fill_hits)} | "
        f"offcenter={len(align_rep['single_offcenter'])} | border_hits={len(align_rep['border_hits'])} | "
        f"color_mismatch={len(color_hits)}"
    )
    print(f"[demo] Inspect outputs in: {out_root}")


if __name__ == "__main__":
    main()
