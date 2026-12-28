"""End-to-end smoke tests for mangakit using zero-copyright synthetic images."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
EXAMPLES_DIR = REPO_ROOT / "examples"
for p in (SRC_DIR, EXAMPLES_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from generate_demo import create_synthetic_4koma  # noqa: E402
from mangakit.audit import audit_alignment, audit_colors, audit_fill  # noqa: E402
from mangakit.clean import blend_ai_regions, clean_image  # noqa: E402
from mangakit.detect import detect_to_files, scaffold_page_config  # noqa: E402
from mangakit.qc import qc_page, run_crop, run_sheet  # noqa: E402
from mangakit.render import ChromeOverlayRenderer, render_page  # noqa: E402


class MangakitSmokeTest(unittest.TestCase):
    def test_clean_and_protect_rects(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            raw_p = create_synthetic_4koma(Path(td) / "raw.png")
            orig = Image.open(raw_p).convert("RGB")
            orig_arr = np.array(orig)

            # Clean panel 2 left bubble while protecting the red heart at [130, 560, 44, 44]
            cleaned = clean_image(
                orig,
                [
                    {
                        "id": "p2_l",
                        "mode": "bubble_ink",
                        "fill_mode": "white",
                        "ink_luma": 225,
                        "ink_chroma": 55,
                        "dilate_px": 4,
                        "rect": [110, 420, 230, 216],
                        "protect_rects": [[130, 560, 44, 44]],
                    }
                ],
            )
            cln_arr = np.array(cleaned)
            # Protected red heart region must remain 100% byte-identical to original
            self.assertTrue(np.array_equal(orig_arr[560:604, 130:174], cln_arr[560:604, 130:174]))
            # Outside ROI must remain 100% untouched
            self.assertTrue(np.array_equal(orig_arr[0:100, 0:100], cln_arr[0:100, 0:100]))

    def test_blend_ai_regions_preserves_outside_pixels(self) -> None:
        orig = Image.new("RGB", (200, 200), (100, 120, 140))
        ai = Image.new("RGB", (200, 200), (240, 240, 240))
        blended = blend_ai_regions(orig, ai, [{"rect": [60, 60, 80, 80]}], feather_px=11)
        o_arr = np.array(orig)
        b_arr = np.array(blended)
        # Far outside feathered ROI remains 100% original pixels
        self.assertTrue(np.array_equal(o_arr[0:30, 0:30], b_arr[0:30, 0:30]))
        # Center of ROI adopts AI pixels
        self.assertGreater(int(b_arr[100, 100, 0]), 235)

    def test_full_pipeline_detect_build_qc_audit(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            raw_p = create_synthetic_4koma(root / "demo_raw.png")
            det = detect_to_files(raw_p, root / "detect" / "demo.detect.json", root / "detect" / "demo.grid.jpg")
            self.assertGreaterEqual(len(det["bubbles"]), 3)
            self.assertTrue((root / "detect" / "demo.grid.jpg").is_file())

            # Scaffold starter JSON with portable relative source path
            scf_path = root / "pages" / "scaffolded.json"
            scf_cfg = scaffold_page_config(det, page_id="scaffolded", out_json_path=scf_path)
            self.assertEqual(scf_cfg["source"], "../demo_raw.png")
            self.assertGreaterEqual(len(scf_cfg["clean"]), 3)

            # Build sample page end-to-end with headless Chrome CDP
            sample_cfg = json.loads((EXAMPLES_DIR / "sample_page.json").read_text(encoding="utf-8"))
            page_json = root / "pages" / "demo_page.json"
            page_json.write_text(json.dumps(sample_cfg, ensure_ascii=False, indent=2), encoding="utf-8")

            cleaned_dir = root / "cleaned"
            exports_dir = root / "exports"
            qc_dir = root / "qc"
            with ChromeOverlayRenderer() as renderer:
                render_page(
                    sample_cfg,
                    exports_dir / sample_cfg["output_name"],
                    renderer=renderer,
                    save_cleaned_path=cleaned_dir / "demo_page.cleaned.png",
                    config_path=page_json,
                )

            self.assertTrue((exports_dir / "demo_page_zh.png").is_file())
            self.assertTrue((cleaned_dir / "demo_page.cleaned.png").is_file())

            # Static QC must pass with 0 ERROR
            issues = qc_page(
                sample_cfg,
                cleaned_dir / "demo_page.cleaned.png",
                exports_dir / "demo_page_zh.png",
                page_json,
            )
            errors = [i for i in issues if i["level"] == "ERROR"]
            self.assertEqual(errors, [])

            # Contact sheet & zoomed crop
            sheets = run_sheet([page_json], cleaned_dir, exports_dir, qc_dir)
            self.assertGreaterEqual(len(sheets), 1)
            crop_out = run_crop([page_json], cleaned_dir, exports_dir, [[736, 76, 228, 228]], qc_dir / "crop.png")
            self.assertTrue(crop_out.is_file())

            # Deep audits on clean sample page should report 0 border damage & 0 color mismatches
            fill_hits = audit_fill([page_json], cleaned_dir, exports_dir)
            self.assertEqual(fill_hits, [])
            color_hits = audit_colors([page_json], cleaned_dir, exports_dir)
            self.assertEqual(color_hits, [])
            align_rep = audit_alignment([page_json], cleaned_dir, exports_dir, sheet_dir=qc_dir)
            self.assertEqual(align_rep["border_hits"], [])

            # Negative check: intentional abusive white_fill clipping the pink border + black text on colored original
            bad_cfg = json.loads(json.dumps(sample_cfg))
            bad_cfg["clean"][0] = {"id": "p1_r", "mode": "white_fill", "rect": [726, 68, 130, 130]}
            bad_cfg["texts"][4]["color"] = "#1B1B1F"  # overwrite blue text with plain black
            bad_json = root / "pages" / "bad_page.json"
            bad_cfg["output_name"] = "bad_page.png"
            bad_json.write_text(json.dumps(bad_cfg, ensure_ascii=False, indent=2), encoding="utf-8")
            with ChromeOverlayRenderer() as renderer:
                render_page(
                    bad_cfg,
                    exports_dir / bad_cfg["output_name"],
                    renderer=renderer,
                    save_cleaned_path=cleaned_dir / "bad_page.cleaned.png",
                    config_path=bad_json,
                )
            bad_fill = audit_fill([bad_json], cleaned_dir, exports_dir)
            self.assertGreaterEqual(len(bad_fill), 1, "audit_fill must catch border-clipping white_fill")
            bad_color = audit_colors([bad_json], cleaned_dir, exports_dir)
            self.assertGreaterEqual(len(bad_color), 1, "audit_colors must catch colored ink rendered as black")


if __name__ == "__main__":
    unittest.main()
