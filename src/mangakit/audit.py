"""Battle-tested pixel-level audit suite for mangakit:

1. audit_fill      : Detect overwritten colored bubble borders / tinted backgrounds (white_fill / cleaning damage)
2. audit_alignment : Dual-signal pixel centering & border-collision audit (bubble margins + vs-original-ink center)
3. audit_colors    : Detect vivid colored original text accidentally re-rendered in plain black
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np
from PIL import Image, ImageDraw

from .qc import find_export, load_ui_font
from .render import resolve_source_path


def _save_pair_sheet(
    items: list[dict[str, Any]],
    out_path: Path,
    label_fn: Callable[[dict[str, Any]], str],
    rect_key: str = "rect",
    pad: int = 30,
    cols: int = 3,
    max_tile: int = 240,
) -> Path | None:
    if not items:
        return None
    font = load_ui_font(14)
    cache: dict[str, Image.Image] = {}
    entries: list[tuple[str, Image.Image, Image.Image]] = []
    for it in items:
        s_p, e_p = it["src"], it["exp"]
        if s_p not in cache:
            cache[s_p] = Image.open(s_p).convert("RGB")
        if e_p not in cache:
            cache[e_p] = Image.open(e_p).convert("RGB")
        im_s, im_e = cache[s_p], cache[e_p]
        rx, ry, rw, rh = it.get("bubble", it[rect_key])
        x1, y1 = max(0, rx - pad), max(0, ry - pad)
        x2, y2 = min(im_s.width, rx + rw + pad), min(im_s.height, ry + rh + pad)
        cs = im_s.crop((x1, y1, x2, y2))
        ce = im_e.crop((x1, y1, x2, y2))
        sc = min(max_tile / max(1, cs.width), max_tile / max(1, cs.height), 1.8)
        nw, nh = max(20, int(cs.width * sc)), max(20, int(cs.height * sc))
        entries.append(
            (
                label_fn(it),
                cs.resize((nw, nh), Image.Resampling.LANCZOS),
                ce.resize((nw, nh), Image.Resampling.LANCZOS),
            )
        )

    rows = (len(entries) + cols - 1) // cols
    ew = max(max(a.width, b.width) for _, a, b in entries)
    eh = max(max(a.height, b.height) for _, a, b in entries)
    gap, lh = 8, 22
    cw, ch = ew * 2 + 4, eh + lh
    canvas = Image.new("RGB", (cols * (cw + gap) + gap, rows * (ch + gap) + gap), (48, 50, 58))
    draw = ImageDraw.Draw(canvas)
    for idx, (lbl, cs, ce) in enumerate(entries):
        r, c = divmod(idx, cols)
        lx = gap + c * (cw + gap)
        ty = gap + r * (ch + gap)
        draw.text((lx, ty), lbl[:48], fill=(255, 240, 180), font=font)
        canvas.paste(cs, (lx, ty + lh))
        canvas.paste(ce, (lx + ew + 4, ty + lh))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, quality=90)
    print(f"[audit] sheet -> {out_path} ({canvas.width}x{canvas.height}, {len(entries)} items)")
    return out_path


def audit_fill(
    page_files: list[Path],
    cleaned_dir: Path,
    export_dir: Path,
    min_colored_px: int = 20,
    min_edge_px: int = 8,
    chroma_thresh: int = 50,
    sheet_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Audit clean rects for overwritten colored borders or tinted backgrounds.

    Flags pixels inside clean rects that were colored in source (chroma >= chroma_thresh), turned pure white
    in cleaned, and touch (within 2px) remaining non-white border/background pixels.
    """
    k2 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    hits: list[dict[str, Any]] = []

    for pf in page_files:
        cfg = json.loads(pf.read_text(encoding="utf-8"))
        pid = pf.stem
        src_p = resolve_source_path(cfg["source"], config_path=pf)
        cln_p = cleaned_dir / f"{pid}.cleaned.png"
        exp_p = find_export(cfg, export_dir, pid)
        if not (src_p.exists() and cln_p.exists()):
            continue

        s_rgb = np.array(Image.open(src_p).convert("RGB")).astype(np.int16)
        c_rgb = np.array(Image.open(cln_p).convert("RGB")).astype(np.int16)
        h, w = s_rgb.shape[:2]
        s_chroma = s_rgb.max(axis=2) - s_rgb.min(axis=2)
        c_white = c_rgb.min(axis=2) >= 250
        near_nonwhite = cv2.dilate((~c_white).astype(np.uint8), k2) > 0

        for c in cfg.get("clean", []):
            mode = c.get("mode", "bubble_ink")
            if mode == "none" or "rect" not in c:
                continue
            rx, ry, rw, rh = [int(round(v)) for v in c["rect"]]
            x1, y1, x2, y2 = max(0, rx), max(0, ry), min(w, rx + rw), min(h, ry + rh)
            if x2 <= x1 or y2 <= y1:
                continue
            colored = (s_chroma[y1:y2, x1:x2] >= chroma_thresh) & c_white[y1:y2, x1:x2]
            n_col = int(colored.sum())
            if n_col < min_colored_px:
                continue
            edge = colored & near_nonwhite[y1:y2, x1:x2]
            n_edge = int(edge.sum())
            if n_edge < min_edge_px:
                continue
            ys, xs = np.where(edge)
            bbox = [
                x1 + int(xs.min()),
                y1 + int(ys.min()),
                int(xs.max() - xs.min() + 1),
                int(ys.max() - ys.min() + 1),
            ]
            hits.append(
                {
                    "pid": pid,
                    "cid": str(c.get("id", "")),
                    "mode": mode,
                    "edge_px": n_edge,
                    "colored_px": n_col,
                    "rect": [rx, ry, rw, rh],
                    "damage_bbox": bbox,
                    "src": str(src_p),
                    "cln": str(cln_p),
                    "exp": str(exp_p),
                }
            )

    hits.sort(key=lambda x: -x["edge_px"])
    if sheet_dir is not None and hits:
        font = load_ui_font(14)
        sheet_dir.mkdir(parents=True, exist_ok=True)
        per = 10
        for k in range(0, len(hits), per):
            chunk = hits[k : k + per]
            rows_data = []
            for h_it in chunk:
                imgs = [
                    Image.open(Path(q)).convert("RGB")
                    for q in (h_it["src"], h_it["cln"], h_it["exp"])
                    if Path(q).exists()
                ]
                if not imgs:
                    continue
                bx, by, bw, bh = h_it["damage_bbox"]
                rx, ry, rw, rh = h_it["rect"]
                cx1, cy1 = max(0, min(bx, rx) - 12), max(0, min(by, ry) - 12)
                cx2 = min(imgs[0].width, max(bx + bw, rx + rw) + 12)
                cy2 = min(imgs[0].height, max(by + bh, ry + rh) + 12)
                cw, ch = max(1, cx2 - cx1), max(1, cy2 - cy1)
                sc = min(3.0, 260.0 / cw, 200.0 / ch)
                tiles = []
                for im in imgs:
                    cr = im.crop((cx1, cy1, cx2, cy2)).resize(
                        (max(1, int(cw * sc)), max(1, int(ch * sc))), Image.Resampling.LANCZOS
                    )
                    d = ImageDraw.Draw(cr)
                    d.rectangle(
                        [(rx - cx1) * sc, (ry - cy1) * sc, (rx + rw - cx1) * sc, (ry + rh - cy1) * sc],
                        outline=(230, 40, 60),
                        width=1,
                    )
                    d.rectangle(
                        [(bx - cx1) * sc, (by - cy1) * sc, (bx + bw - cx1) * sc, (by + bh - cy1) * sc],
                        outline=(0, 120, 255),
                        width=1,
                    )
                    tiles.append(cr)
                lbl = f"{h_it['pid']} {h_it['cid']} {h_it['mode']} edge={h_it['edge_px']} col={h_it['colored_px']}"
                rows_data.append((lbl, tiles))
            if not rows_data:
                continue
            ew = max(t.width for _, ts in rows_data for t in ts)
            eh = max(t.height for _, ts in rows_data for t in ts)
            gap, lh = 6, 20
            cols_n = max(len(ts) for _, ts in rows_data)
            out = Image.new(
                "RGB",
                (cols_n * (ew + gap) + gap, len(rows_data) * (eh + lh + gap) + gap),
                (78, 80, 88),
            )
            d = ImageDraw.Draw(out)
            for i, (lbl, ts) in enumerate(rows_data):
                top = gap + i * (eh + lh + gap)
                d.text((gap, top), lbl[:72], fill=(255, 245, 200), font=font)
                for ci, tile in enumerate(ts):
                    out.paste(tile, (gap + ci * (ew + gap), top + lh))
            out_p = sheet_dir / f"audit_fill_{k // per + 1}.png"
            out.save(out_p)
            print(f"[audit] fill sheet -> {out_p} ({len(rows_data)} items)")

    return hits


def audit_alignment(
    page_files: list[Path],
    cleaned_dir: Path,
    export_dir: Path,
    offcenter_thresh: float = 10.0,
    vs_jp_thresh: float = 14.0,
    border_hit_ratio: float = 0.025,
    box_drift_thresh: float = 12.0,
    sheet_dir: Path | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Dual-signal pixel-level centering & border-collision audit.

    Checks:
      - single_offcenter : asymmetry of median L/R/T/B margins from rendered text ink to single bubble walls
      - jp_shift_clean   : shift between rendered translated ink center and erased original ink center
      - border_hits      : ratio of translated text pixels landing on non-white bubble border/decor
      - text_box_drift   : shift between rendered ink center and configured box center
    """
    single_offcenter: list[dict[str, Any]] = []
    jp_shift_clean: list[dict[str, Any]] = []
    border_hits: list[dict[str, Any]] = []
    text_box_drift: list[dict[str, Any]] = []
    rotated_list: list[dict[str, Any]] = []

    for pf in page_files:
        cfg = json.loads(pf.read_text(encoding="utf-8"))
        pid = pf.stem
        src_p = resolve_source_path(cfg["source"], config_path=pf)
        cln_p = cleaned_dir / f"{pid}.cleaned.png"
        exp_p = find_export(cfg, export_dir, pid)
        if not (src_p.exists() and cln_p.exists() and exp_p.exists()):
            continue

        orig = np.array(Image.open(src_p).convert("RGB"))
        cln = np.array(Image.open(cln_p).convert("RGB"))
        exp = np.array(Image.open(exp_p).convert("RGB"))
        h, w = cln.shape[:2]

        diff_cn = np.max(np.abs(exp.astype(np.int16) - cln.astype(np.int16)), axis=2) > 25
        diff_jp = np.max(np.abs(orig.astype(np.int16) - cln.astype(np.int16)), axis=2) > 25

        cln_gray = cv2.cvtColor(cln, cv2.COLOR_RGB2GRAY)
        cln_chroma = cln.max(axis=2).astype(np.int16) - cln.min(axis=2).astype(np.int16)
        is_white = (cln_gray >= 230) & (cln_chroma <= 30)

        _num_l, full_lbl, full_stats, _ = cv2.connectedComponentsWithStats(is_white.astype(np.uint8), connectivity=4)

        texts = cfg.get("texts", [])
        clean_by_id = {c.get("id"): c for c in cfg.get("clean", []) if c.get("id")}

        lbl_text_count: dict[int, int] = {}
        text_infos = []
        for t in texts:
            tid = str(t.get("id", ""))
            role = t.get("role", "normal")
            box = t.get("box", [0, 0, 0, 0])
            bx, by, bw, bh = [int(round(v)) for v in box]
            rot = float(t.get("rotate", 0) or 0)
            txt = t.get("text", "").replace("\n", "/")

            if rot != 0:
                rotated_list.append(
                    {"pid": pid, "tid": tid, "role": role, "rot": rot, "box": box, "txt": txt, "src": str(src_p), "exp": str(exp_p)}
                )

            px1, py1 = max(0, bx - 16), max(0, by - 16)
            px2, py2 = min(w, bx + bw + 16), min(h, by + bh + 16)
            sub_cn = diff_cn[py1:py2, px1:px2]
            ys, xs = np.where(sub_cn)
            if len(xs) < 10:
                continue
            cx1, cy1 = px1 + int(xs.min()), py1 + int(ys.min())
            cx2, cy2 = px1 + int(xs.max()), py1 + int(ys.max())
            cn_cx, cn_cy = (cx1 + cx2) / 2.0, (cy1 + cy2) / 2.0
            cn_w, cn_h = cx2 - cx1 + 1, cy2 - cy1 + 1

            box_cx, box_cy = bx + bw / 2.0, by + bh / 2.0
            b_dx, b_dy = cn_cx - box_cx, cn_cy - box_cy
            if max(abs(b_dx), abs(b_dy)) >= box_drift_thresh and role not in (
                "margin_note",
                "profile_title",
                "profile_label",
                "profile_value",
            ):
                text_box_drift.append(
                    {
                        "score": round(max(abs(b_dx), abs(b_dy)), 1),
                        "pid": pid,
                        "tid": tid,
                        "role": role,
                        "dx": round(b_dx, 1),
                        "dy": round(b_dy, 1),
                        "box": box,
                        "cn": [cx1, cy1, cn_w, cn_h],
                        "txt": txt,
                        "src": str(src_p),
                        "exp": str(exp_p),
                    }
                )

            sx = min(w - 1, max(0, int(round(cn_cx))))
            sy = min(h - 1, max(0, int(round(cn_cy))))
            lbl_id = int(full_lbl[sy, sx]) if is_white[sy, sx] else 0
            if lbl_id > 0:
                lbl_text_count[lbl_id] = lbl_text_count.get(lbl_id, 0) + 1

            text_infos.append(
                (t, tid, role, box, rot, txt, (cx1, cy1, cx2, cy2, cn_cx, cn_cy, cn_w, cn_h), lbl_id, sub_cn, (px1, py1, px2, py2))
            )

        for _t, tid, role, box, _rot, txt, cn_geom, lbl_id, sub_cn, pad_b in text_infos:
            cx1, cy1, cx2, cy2, cn_cx, cn_cy, cn_w, cn_h = cn_geom
            px1, py1, px2, py2 = pad_b
            is_dialogue = role in ("normal", "soft", "bold", "shout", "narration")

            # 1. Single-bubble off-center check (only when 1 text occupies this white component)
            if is_dialogue and lbl_id > 0 and lbl_text_count.get(lbl_id, 0) == 1:
                fx, fy, fw, fh, farea = [int(v) for v in full_stats[lbl_id]]
                touches_edge = fx == 0 or fy == 0 or fx + fw >= w or fy + fh >= h
                if not touches_edge and 1500 <= farea <= 150000:
                    bmask = full_lbl[fy : fy + fh, fx : fx + fw] == lbl_id
                    ml_list, mr_list, mt_list, mb_list = [], [], [], []
                    y_start = max(fy, cy1 + int(cn_h * 0.1))
                    y_end = min(fy + fh - 1, cy2 - int(cn_h * 0.1))
                    for yy in range(y_start, max(y_start + 1, y_end + 1), max(1, (y_end - y_start) // 9 + 1)):
                        lx = min(fx + fw - 1, max(fx, cx1))
                        while lx > fx and bmask[yy - fy, lx - fx]:
                            lx -= 1
                        rx = min(fx + fw - 1, max(fx, cx2))
                        while rx < fx + fw - 1 and bmask[yy - fy, rx - fx]:
                            rx += 1
                        ml_list.append(cx1 - lx)
                        mr_list.append(rx - cx2)
                    x_start = max(fx, cx1 + int(cn_w * 0.1))
                    x_end = min(fx + fw - 1, cx2 - int(cn_w * 0.1))
                    for xx in range(x_start, max(x_start + 1, x_end + 1), max(1, (x_end - x_start) // 9 + 1)):
                        ty = min(fy + fh - 1, max(fy, cy1))
                        while ty > fy and bmask[ty - fy, xx - fx]:
                            ty -= 1
                        by_ = min(fy + fh - 1, max(fy, cy2))
                        while by_ < fy + fh - 1 and bmask[by_ - fy, xx - fx]:
                            by_ += 1
                        mt_list.append(cy1 - ty)
                        mb_list.append(by_ - cy2)

                    if ml_list and mt_list:
                        ml = float(np.median(ml_list))
                        mr = float(np.median(mr_list))
                        mt = float(np.median(mt_list))
                        mb = float(np.median(mb_list))
                        sx_shift = (ml - mr) / 2.0
                        sy_shift = (mt - mb) / 2.0
                        score = max(abs(sx_shift), abs(sy_shift))
                        min_m = min(ml, mr, mt, mb)
                        if score >= offcenter_thresh or (min_m <= 3 and score >= 6):
                            single_offcenter.append(
                                {
                                    "score": round(score, 1),
                                    "pid": pid,
                                    "tid": tid,
                                    "role": role,
                                    "sx": round(sx_shift, 1),
                                    "sy": round(sy_shift, 1),
                                    "margins": [round(ml), round(mr), round(mt), round(mb)],
                                    "box": box,
                                    "bubble": [fx, fy, fw, fh],
                                    "txt": txt,
                                    "src": str(src_p),
                                    "exp": str(exp_p),
                                }
                            )

            # 2. Border collision check
            if is_dialogue and lbl_id > 0:
                nonwhite = int(np.sum(sub_cn & (~is_white[py1:py2, px1:px2])))
                ratio = nonwhite / max(1, int(np.sum(sub_cn)))
                if ratio >= border_hit_ratio:
                    border_hits.append(
                        {
                            "score": round(ratio * 100, 1),
                            "pid": pid,
                            "tid": tid,
                            "role": role,
                            "box": box,
                            "cn": [cx1, cy1, cn_w, cn_h],
                            "txt": txt,
                            "src": str(src_p),
                            "exp": str(exp_p),
                        }
                    )

            # 3. Center shift vs original erased text ink (only when clean rect belongs exclusively to this 1 text)
            c = clean_by_id.get(tid)
            if is_dialogue and c and "rect" in c:
                rx, ry, rw, rh = [int(round(v)) for v in c["rect"]]
                others_in = sum(
                    1
                    for _, otid, _, _, _, _, og, _, _, _ in text_infos
                    if otid != tid and rx <= og[4] <= rx + rw and ry <= og[5] <= ry + rh
                )
                if others_in == 0:
                    sub_jp = diff_jp[max(0, ry) : min(h, ry + rh), max(0, rx) : min(w, rx + rw)]
                    jys, jxs = np.where(sub_jp)
                    if len(jxs) >= 20:
                        jx1, jy1 = max(0, rx) + int(jxs.min()), max(0, ry) + int(jys.min())
                        jx2, jy2 = max(0, rx) + int(jxs.max()), max(0, ry) + int(jys.max())
                        jp_cx, jp_cy = (jx1 + jx2) / 2.0, (jy1 + jy2) / 2.0
                        dx, dy = cn_cx - jp_cx, cn_cy - jp_cy
                        dist = max(abs(dx), abs(dy))
                        if dist >= vs_jp_thresh:
                            jp_shift_clean.append(
                                {
                                    "score": round(dist, 1),
                                    "pid": pid,
                                    "tid": tid,
                                    "role": role,
                                    "dx": round(dx, 1),
                                    "dy": round(dy, 1),
                                    "box": box,
                                    "clean_rect": [rx, ry, rw, rh],
                                    "txt": txt,
                                    "src": str(src_p),
                                    "exp": str(exp_p),
                                }
                            )

    single_offcenter.sort(key=lambda x: -x["score"])
    jp_shift_clean.sort(key=lambda x: -x["score"])
    border_hits.sort(key=lambda x: -x["score"])
    text_box_drift.sort(key=lambda x: -x["score"])

    report = {
        "single_offcenter": single_offcenter,
        "jp_shift_clean": jp_shift_clean,
        "border_hits": border_hits,
        "text_box_drift": text_box_drift,
        "rotated_list": rotated_list,
    }

    if sheet_dir is not None:
        sheet_dir.mkdir(parents=True, exist_ok=True)
        (sheet_dir / "audit_alignment.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        _save_pair_sheet(
            single_offcenter[:24],
            sheet_dir / "audit_offcenter.jpg",
            lambda x: f"{x['pid']} {x['tid']} s=({x['sx']:+.0f},{x['sy']:+.0f}) {x['margins']}",
            rect_key="box",
        )
        _save_pair_sheet(
            jp_shift_clean[:24],
            sheet_dir / "audit_vs_orig_shift.jpg",
            lambda x: f"{x['pid']} {x['tid']} dOrig=({x['dx']:+.0f},{x['dy']:+.0f})",
            rect_key="box",
        )
        _save_pair_sheet(
            border_hits[:24],
            sheet_dir / "audit_border_hits.jpg",
            lambda x: f"{x['pid']} {x['tid']} hit={x['score']}%",
            rect_key="box",
        )

    return report


def audit_colors(
    page_files: list[Path],
    cleaned_dir: Path,
    export_dir: Path,
    min_orig_colored_px: int = 80,
    orig_chroma_thresh: int = 80,
    min_export_colored_px: int = 40,
    sheet_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Detect vividly colored original text ink that was re-rendered as plain black."""
    mismatches: list[dict[str, Any]] = []

    for pf in page_files:
        cfg = json.loads(pf.read_text(encoding="utf-8"))
        pid = pf.stem
        src_p = resolve_source_path(cfg["source"], config_path=pf)
        cln_p = cleaned_dir / f"{pid}.cleaned.png"
        exp_p = find_export(cfg, export_dir, pid)
        if not (src_p.exists() and cln_p.exists() and exp_p.exists()):
            continue

        orig = np.array(Image.open(src_p).convert("RGB"))
        cln = np.array(Image.open(cln_p).convert("RGB"))
        exp = np.array(Image.open(exp_p).convert("RGB"))
        h, w = orig.shape[:2]

        diff_jp = np.max(np.abs(orig.astype(np.int16) - cln.astype(np.int16)), axis=2) > 30
        diff_cn = np.max(np.abs(exp.astype(np.int16) - cln.astype(np.int16)), axis=2) > 25

        orig_chroma = orig.max(axis=2).astype(np.int16) - orig.min(axis=2).astype(np.int16)
        orig_gray = cv2.cvtColor(orig, cv2.COLOR_RGB2GRAY)
        exp_chroma = exp.max(axis=2).astype(np.int16) - exp.min(axis=2).astype(np.int16)

        for c in cfg.get("clean", []):
            if c.get("mode") == "none":
                continue
            cid = str(c.get("id", ""))
            if "rect" in c:
                rx, ry, rw, rh = [int(round(v)) for v in c["rect"]]
            elif "polygon" in c:
                pts = np.array(c["polygon"])
                rx, ry = int(pts[:, 0].min()), int(pts[:, 1].min())
                rw, rh = int(pts[:, 0].max()) - rx, int(pts[:, 1].max()) - ry
            else:
                continue
            x1, y1 = max(0, rx), max(0, ry)
            x2, y2 = min(w, rx + rw), min(h, ry + rh)
            if x2 <= x1 or y2 <= y1:
                continue

            sub_jp = diff_jp[y1:y2, x1:x2]
            sub_col_jp = sub_jp & (orig_chroma[y1:y2, x1:x2] >= orig_chroma_thresh) & (orig_gray[y1:y2, x1:x2] < 215)
            col_jp_px = int(np.sum(sub_col_jp))
            if col_jp_px >= min_orig_colored_px:
                sub_cn = diff_cn[y1:y2, x1:x2]
                col_cn_px = int(np.sum(sub_cn & (exp_chroma[y1:y2, x1:x2] >= 55)))
                col_pixels = orig[y1:y2, x1:x2][sub_col_jp]
                med_rgb = tuple(np.median(col_pixels, axis=0).astype(int).tolist())
                hex_c = f"#{med_rgb[0]:02X}{med_rgb[1]:02X}{med_rgb[2]:02X}"
                if col_cn_px < min_export_colored_px:
                    mismatches.append(
                        {
                            "pid": pid,
                            "cid": cid,
                            "orig_colored_px": col_jp_px,
                            "export_colored_px": col_cn_px,
                            "sampled_hex": hex_c,
                            "rect": [rx, ry, rw, rh],
                            "src": str(src_p),
                            "exp": str(exp_p),
                        }
                    )

    mismatches.sort(key=lambda x: -x["orig_colored_px"])
    if sheet_dir is not None and mismatches:
        sheet_dir.mkdir(parents=True, exist_ok=True)
        _save_pair_sheet(
            mismatches[:30],
            sheet_dir / "audit_color_mismatch.jpg",
            lambda m: f"{m['pid']} {m['cid']} {m['sampled_hex']} ({m['orig_colored_px']}px)",
            rect_key="rect",
        )

    return mismatches
