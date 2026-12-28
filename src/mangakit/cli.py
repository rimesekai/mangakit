"""Unified CLI for mangakit: detect, scaffold, build, blend, qc, crop, sheet, and audit."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from PIL import Image

from .audit import audit_alignment, audit_colors, audit_fill
from .clean import blend_ai_regions
from .detect import detect_to_files, scaffold_page_config
from .qc import parse_rect, run_crop, run_qc, run_sheet
from .render import ChromeOverlayRenderer, render_page


def _collect_pages(paths: list[str]) -> list[Path]:
    page_files: list[Path] = []
    for p_str in paths:
        p = Path(p_str)
        if p.is_dir():
            page_files.extend(sorted(p.glob("*.json")))
        else:
            page_files.append(p)
    return page_files


def _select_by_ids(page_files: list[Path], ids: list[str] | None) -> list[Path]:
    """Filter page JSONs by ID; accepts single ids (001 / 1 / demo) and inclusive numeric ranges (1-10)."""
    if not ids:
        return page_files
    wanted: set[str] = set()
    for v in ids:
        if "-" in v and all(part.isdigit() for part in v.split("-", 1)):
            a, b = v.split("-", 1)
            wanted.update(f"{n:03d}" for n in range(int(a), int(b) + 1))
        else:
            wanted.add(v)
            if v.isdigit():
                wanted.add(v.zfill(3))
    return [p for p in page_files if p.stem in wanted or p.stem[:3] in wanted]


def cmd_detect(args: argparse.Namespace) -> None:
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for img_str in args.images:
        img_p = Path(img_str)
        stem = img_p.stem
        out_json = out_dir / f"{stem}.detect.json"
        out_grid = out_dir / f"{stem}.grid.jpg"
        det = detect_to_files(
            img_p,
            out_json,
            out_grid,
            min_area=args.min_area,
            panel_height=args.panel_height,
        )
        print(f"[detect] {img_p.name}: {det['width']}x{det['height']}, {len(det['bubbles'])} bubbles -> {out_grid.name}")


def cmd_scaffold(args: argparse.Namespace) -> None:
    det_path = Path(args.detect_json)
    det = json.loads(det_path.read_text(encoding="utf-8"))
    out_path = Path(args.out)
    if out_path.exists() and not args.force:
        print(f"[scaffold] {out_path} already exists (pass --force to overwrite)")
        return
    page_id = args.id or out_path.stem
    cfg = scaffold_page_config(
        det,
        page_id=page_id,
        out_json_path=out_path,
        output_name=args.output_name,
        title=args.title,
        source_path=args.source,
        panel_tiers=args.panel_tiers,
        include_narration=not args.no_narration,
    )
    print(f"[scaffold] {page_id}: {len(cfg['clean'])} regions -> {out_path}")


def cmd_build(args: argparse.Namespace) -> None:
    page_files = _select_by_ids(_collect_pages(args.pages), args.ids)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cleaned_dir = Path(args.cleaned_dir) if args.cleaned_dir else None

    with ChromeOverlayRenderer(fonts_dir=args.fonts_dir, browser_path=args.chrome) as renderer:
        for pf in page_files:
            cfg = json.loads(pf.read_text(encoding="utf-8"))
            out_name = cfg.get("output_name") or (pf.stem + ".png")
            out_path = out_dir / out_name
            c_path = (cleaned_dir / (pf.stem + ".cleaned.png")) if cleaned_dir else None
            logs = render_page(
                cfg,
                out_path,
                renderer=renderer,
                save_cleaned_path=c_path,
                config_path=pf,
            )
            log_note = f" | autofit={logs}" if logs else ""
            print(f"[build] {pf.name} -> {out_path.name}{log_note}")


def cmd_blend(args: argparse.Namespace) -> None:
    orig = Image.open(args.orig)
    ai = Image.open(args.ai)
    regions: list[dict[str, Any]] = [{"rect": parse_rect(r)} for r in args.regions]
    if args.protect:
        prot = [parse_rect(r) for r in args.protect]
        for reg in regions:
            reg["protect_rects"] = prot
    merged = blend_ai_regions(orig, ai, regions, feather_px=args.feather)
    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    merged.save(out_p, format="PNG", compress_level=6)
    print(f"[blend] merged {len(regions)} region(s) with feather={args.feather}px -> {out_p}")


def cmd_qc(args: argparse.Namespace) -> None:
    pages = _select_by_ids(_collect_pages(args.pages), args.ids)
    tone_words: list[str] | None = None
    if args.no_tone_check:
        tone_words = []
    elif args.tone_words:
        raw = Path(args.tone_words).read_text(encoding="utf-8")
        tone_words = [ln.strip() for ln in raw.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    rc = run_qc(
        pages,
        Path(args.cleaned_dir),
        Path(args.out_dir),
        min_level=args.min_level,
        as_json=args.json,
        tone_red_words=tone_words,
    )
    raise SystemExit(rc)


def cmd_crop(args: argparse.Namespace) -> None:
    pages = _select_by_ids(_collect_pages(args.pages), args.ids)
    regions = [parse_rect(r) for r in args.regions]
    run_crop(
        pages,
        Path(args.cleaned_dir),
        Path(args.out_dir),
        regions,
        Path(args.out),
        scale=args.scale,
        pad=args.pad,
        mode=args.mode,
    )


def cmd_sheet(args: argparse.Namespace) -> None:
    pages = _select_by_ids(_collect_pages(args.pages), args.ids)
    run_sheet(
        pages,
        Path(args.cleaned_dir),
        Path(args.out_dir),
        Path(args.sheet_dir),
        scale=args.scale,
        cols=args.cols,
        nrows=args.rows,
        pad=args.pad,
    )


def cmd_audit(args: argparse.Namespace) -> None:
    pages = _select_by_ids(_collect_pages(args.pages), args.ids)
    cleaned_dir = Path(args.cleaned_dir)
    out_dir = Path(args.out_dir)
    sheet_dir = Path(args.sheet_dir) if args.sheet_dir else None

    run_all = args.all or not (args.fill or args.align or args.color)
    summary: dict[str, Any] = {}

    if run_all or args.fill:
        fill_hits = audit_fill(
            pages,
            cleaned_dir,
            out_dir,
            min_colored_px=args.min_colored_px,
            min_edge_px=args.min_edge_px,
            sheet_dir=sheet_dir,
        )
        summary["fill_damage"] = fill_hits
        if not args.json:
            print(f"[audit:fill] {len(fill_hits)} candidate clean rect(s) with border/bg whitening")
            for it in fill_hits[:20]:
                print(f"    {it['pid']} {it['cid']} ({it['mode']}): edge_px={it['edge_px']} colored_px={it['colored_px']} rect={it['rect']}")

    if run_all or args.align:
        align_rep = audit_alignment(
            pages,
            cleaned_dir,
            out_dir,
            offcenter_thresh=args.offcenter_thresh,
            vs_jp_thresh=args.vs_orig_thresh,
            sheet_dir=sheet_dir,
        )
        summary["alignment"] = align_rep
        if not args.json:
            print(
                f"[audit:align] offcenter={len(align_rep['single_offcenter'])} "
                f"vs_orig_shift={len(align_rep['jp_shift_clean'])} "
                f"border_hits={len(align_rep['border_hits'])} "
                f"box_drift={len(align_rep['text_box_drift'])}"
            )
            for it in align_rep["single_offcenter"][:15]:
                print(f"    OFFCENTER {it['pid']} {it['tid']}: shift=({it['sx']:+.0f},{it['sy']:+.0f}) L/R/T/B={it['margins']}")
            for it in align_rep["border_hits"][:15]:
                print(f"    BORDER_HIT {it['pid']} {it['tid']}: {it['score']}% box={it['box']}")

    if run_all or args.color:
        color_hits = audit_colors(
            pages,
            cleaned_dir,
            out_dir,
            sheet_dir=sheet_dir,
        )
        summary["color_mismatch"] = color_hits
        if not args.json:
            print(f"[audit:color] {len(color_hits)} vivid colored original text region(s) rendered as black")
            for it in color_hits[:15]:
                print(f"    COLOR {it['pid']} {it['cid']}: orig_hex={it['sampled_hex']} ({it['orig_colored_px']}px -> {it['export_colored_px']}px)")

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mangakit",
        description="Lossless comic cleaning, OpenType vertical typesetting, and pixel-level QC CLI",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    # detect
    p_det = sub.add_parser("detect", help="Detect bubbles and output 100px coordinate grid debug images")
    p_det.add_argument("--out-dir", required=True)
    p_det.add_argument("--min-area", type=int, default=1800)
    p_det.add_argument("--panel-height", type=int, default=320)
    p_det.add_argument("images", nargs="+")
    p_det.set_defaults(func=cmd_detect)

    # scaffold
    p_scf = sub.add_parser("scaffold", help="Scaffold a starter page JSON config from a .detect.json file")
    p_scf.add_argument("detect_json")
    p_scf.add_argument("--out", required=True, help="Output page JSON path")
    p_scf.add_argument("--id", default=None, help="Page ID (defaults to output filename stem)")
    p_scf.add_argument("--title", default=None)
    p_scf.add_argument("--output-name", default=None)
    p_scf.add_argument("--source", default=None, help="Override source image path")
    p_scf.add_argument("--panel-tiers", type=int, default=4)
    p_scf.add_argument("--no-narration", action="store_true")
    p_scf.add_argument("--force", action="store_true")
    p_scf.set_defaults(func=cmd_scaffold)

    # build
    p_bld = sub.add_parser("build", help="Clean and render translated PNGs from page JSON configs")
    p_bld.add_argument("--out-dir", required=True)
    p_bld.add_argument("--cleaned-dir", default=None)
    p_bld.add_argument("--fonts-dir", default=None, help="Directory with open-source TTF/OTF fonts")
    p_bld.add_argument("--chrome", default=None, help="Path to Chrome/Edge/Chromium executable")
    p_bld.add_argument("--ids", nargs="*", help="Filter page IDs (e.g. 001 002 or 1-10)")
    p_bld.add_argument("pages", nargs="+")
    p_bld.set_defaults(func=cmd_build)

    # blend
    p_bln = sub.add_parser("blend", help="Feather-blend ONLY specified text regions from an AI-cleaned image onto the lossless original")
    p_bln.add_argument("--orig", required=True, help="Lossless original comic image")
    p_bln.add_argument("--ai", required=True, help="AI-inpainted image")
    p_bln.add_argument("--regions", nargs="+", required=True, help="Text rects to blend: x,y,w,h ...")
    p_bln.add_argument("--protect", nargs="*", help="Sub-rects to protect from AI pixels: x,y,w,h ...")
    p_bln.add_argument("--feather", type=int, default=17, help="Gaussian feather kernel size in px (default: 17)")
    p_bln.add_argument("--out", required=True, help="Output lossless PNG path")
    p_bln.set_defaults(func=cmd_blend)

    # qc
    p_qc = sub.add_parser("qc", help="Static QC over page configs (residual ink / bounds / off-center / punctuation / tone)")
    p_qc.add_argument("--out-dir", required=True, help="exports directory")
    p_qc.add_argument("--cleaned-dir", required=True)
    p_qc.add_argument("--ids", nargs="*", help="Filter page IDs")
    p_qc.add_argument("--min-level", default="INFO", choices=["ERROR", "WARN", "INFO"])
    p_qc.add_argument("--tone-words", default=None, help="Custom newline-separated tone red-flag word list")
    p_qc.add_argument("--no-tone-check", action="store_true", help="Disable tone red-flag word check")
    p_qc.add_argument("--json", action="store_true")
    p_qc.add_argument("pages", nargs="+")
    p_qc.set_defaults(func=cmd_qc)

    # crop
    p_crop = sub.add_parser("crop", help="Tile zoomed crops of original | cleaned | export for close inspection")
    p_crop.add_argument("--out-dir", required=True, help="exports directory")
    p_crop.add_argument("--cleaned-dir", required=True)
    p_crop.add_argument("--ids", nargs="*", help="Filter page IDs")
    p_crop.add_argument("--regions", nargs="+", required=True, help="x,y,w,h ...")
    p_crop.add_argument("--scale", type=float, default=2.0)
    p_crop.add_argument("--pad", type=int, default=8)
    p_crop.add_argument("--mode", default="triple", choices=["triple", "pair", "export"])
    p_crop.add_argument("--out", required=True)
    p_crop.add_argument("pages", nargs="+")
    p_crop.set_defaults(func=cmd_crop)

    # sheet
    p_sh = sub.add_parser("sheet", help="Generate per-page triple contact sheets (original | cleaned | export) for every text box")
    p_sh.add_argument("--out-dir", required=True, help="exports directory")
    p_sh.add_argument("--cleaned-dir", required=True)
    p_sh.add_argument("--sheet-dir", required=True, help="Output directory for sheet_*.png")
    p_sh.add_argument("--ids", nargs="*", help="Filter page IDs")
    p_sh.add_argument("--scale", type=float, default=2.0)
    p_sh.add_argument("--cols", type=int, default=2)
    p_sh.add_argument("--rows", type=int, default=4)
    p_sh.add_argument("--pad", type=int, default=10)
    p_sh.add_argument("pages", nargs="+")
    p_sh.set_defaults(func=cmd_sheet)

    # audit
    p_aud = sub.add_parser("audit", help="Deep pixel-level audit suite: white-fill damage, bubble centering, and colored text fidelity")
    p_aud.add_argument("--out-dir", required=True, help="exports directory")
    p_aud.add_argument("--cleaned-dir", required=True)
    p_aud.add_argument("--sheet-dir", default=None, help="Optional output directory for visual audit contact sheets")
    p_aud.add_argument("--ids", nargs="*", help="Filter page IDs")
    p_aud.add_argument("--all", action="store_true", help="Run all 3 audits (default when no specific flag is given)")
    p_aud.add_argument("--fill", action="store_true", help="Audit white_fill / border-whitening damage")
    p_aud.add_argument("--align", action="store_true", help="Audit single-bubble pixel centering & border collision")
    p_aud.add_argument("--color", action="store_true", help="Audit vivid colored original text rendered as black")
    p_aud.add_argument("--min-colored-px", type=int, default=20)
    p_aud.add_argument("--min-edge-px", type=int, default=8)
    p_aud.add_argument("--offcenter-thresh", type=float, default=10.0)
    p_aud.add_argument("--vs-orig-thresh", type=float, default=14.0)
    p_aud.add_argument("--json", action="store_true")
    p_aud.add_argument("pages", nargs="+")
    p_aud.set_defaults(func=cmd_audit)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
