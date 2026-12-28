#!/usr/bin/env python3
"""Download recommended free & commercially usable (SIL OFL 1.1) fonts for mangakit.

Pure Python standard library — no third-party dependencies required.
Supports optional mirror prefix (e.g. --mirror https://gh-proxy.com/) for faster access.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

FONT_PACKS = {
    "rhr": {
        "name": "Resource Han Rounded CN (资源圆体, v0.990)",
        "license": "SIL OFL 1.1 (https://github.com/CyanoHao/Resource-Han-Rounded)",
        "url": "https://github.com/CyanoHao/Resource-Han-Rounded/releases/download/v0.990/RHR-CN-0.990.7z",
        "kind": "7z",
        "files": [
            "ResourceHanRoundedCN-Regular.ttf",
            "ResourceHanRoundedCN-Medium.ttf",
            "ResourceHanRoundedCN-Bold.ttf",
            "ResourceHanRoundedCN-Heavy.ttf",
        ],
        "roles": "normal / soft / bold / shout / note / margin_note",
    },
    "noto-serif": {
        "name": "Noto Serif SC Variable (思源宋体可变版)",
        "license": "SIL OFL 1.1 (https://github.com/google/fonts/tree/main/ofl/notoserifsc)",
        "url": "https://github.com/google/fonts/raw/main/ofl/notoserifsc/NotoSerifSC%5Bwght%5D.ttf",
        "kind": "file",
        "files": ["NotoSerifSC[wght].ttf"],
        "roles": "narration (weight 200-900)",
    },
    "yozai": {
        "name": "Yozai Font (悠哉字体, v0.868)",
        "license": "SIL OFL 1.1 (https://github.com/lxgw/yozai-font)",
        "url": "https://github.com/lxgw/yozai-font/releases/download/v0.868/Yozai-Regular.ttf",
        "kind": "file",
        "files": ["Yozai-Regular.ttf"],
        "roles": "handwritten",
    },
}


def _apply_mirror(url: str, mirror: str | None) -> str:
    if not mirror:
        return url
    prefix = mirror.rstrip("/") + "/"
    return prefix + url


def _download_file(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "mangakit-font-downloader/0.2"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        with tmp.open("wb") as fh:
            while True:
                chunk = resp.read(1024 * 128)
                if not chunk:
                    break
                fh.write(chunk)
                done += len(chunk)
                if total > 0:
                    pct = done * 100.0 / total
                    print(f"\r  downloading {dest.name}: {done / 1048576:.1f}/{total / 1048576:.1f} MB ({pct:5.1f}%)", end="", flush=True)
                else:
                    print(f"\r  downloading {dest.name}: {done / 1048576:.1f} MB", end="", flush=True)
    print()
    tmp.replace(dest)


def _find_7z() -> str | None:
    for name in ("7z", "7zz", "7za"):
        found = shutil.which(name)
        if found:
            return found
    for cand in (
        r"C:\Program Files\7-Zip\7z.exe",
        r"C:\Program Files (x86)\7-Zip\7z.exe",
        r"D:\7-Zip\7z.exe",
    ):
        if os.path.exists(cand):
            return cand
    return None


def _extract_7z(archive_path: Path, wanted_files: list[str], target_dir: Path) -> bool:
    seven_z = _find_7z()
    with tempfile.TemporaryDirectory(prefix="mangakit_rhr_") as tmp_dir:
        tmp_p = Path(tmp_dir)
        if seven_z:
            cmd = [seven_z, "e", "-y", f"-o{tmp_p}", str(archive_path), *wanted_files]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0:
                # Fallback: extract all and pick wanted files
                res = subprocess.run([seven_z, "x", "-y", f"-o{tmp_p}", str(archive_path)], capture_output=True, text=True)
            if res.returncode == 0:
                copied = 0
                for wf in wanted_files:
                    matches = list(tmp_p.rglob(wf))
                    if matches:
                        shutil.copy2(matches[0], target_dir / wf)
                        copied += 1
                if copied > 0:
                    return True

        # Optional Python py7zr fallback if installed
        try:
            import py7zr  # type: ignore[import-not-found]

            with py7zr.SevenZipFile(archive_path, mode="r") as z:
                z.extractall(path=tmp_p)
            copied = 0
            for wf in wanted_files:
                matches = list(tmp_p.rglob(wf))
                if matches:
                    shutil.copy2(matches[0], target_dir / wf)
                    copied += 1
            return copied > 0
        except ImportError:
            pass
    return False


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Download recommended SIL OFL 1.1 open-source fonts for mangakit.",
    )
    parser.add_argument("--dir", default="fonts", help="Target fonts directory (default: ./fonts)")
    parser.add_argument(
        "--only",
        nargs="+",
        choices=list(FONT_PACKS.keys()),
        help="Download only specific font packs (default: all)",
    )
    parser.add_argument(
        "--mirror",
        default=None,
        help="Optional GitHub mirror prefix, e.g. https://ghfast.top/",
    )
    parser.add_argument("--force", action="store_true", help="Re-download even if target font files exist")
    parser.add_argument("--list", action="store_true", help="List font packs and licenses without downloading")
    args = parser.parse_args()

    if args.list:
        for key, info in FONT_PACKS.items():
            print(f"- {key:<10} : {info['name']}")
            print(f"  roles      : {info['roles']}")
            print(f"  license    : {info['license']}")
            print(f"  files      : {', '.join(info['files'])}")
            print(f"  url        : {info['url']}")
        return

    target_dir = Path(args.dir).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    selected = args.only or list(FONT_PACKS.keys())

    print(f"[fonts] Target directory: {target_dir}")
    for key in selected:
        info = FONT_PACKS[key]
        wanted: list[str] = info["files"]
        if not args.force and all((target_dir / f).is_file() for f in wanted):
            print(f"[fonts] {key}: already present ({', '.join(wanted)}), skipping.")
            continue

        url = _apply_mirror(info["url"], args.mirror)
        print(f"[fonts] {key}: {info['name']}")
        print(f"  source: {url}")

        if info["kind"] == "file":
            dest = target_dir / wanted[0]
            _download_file(url, dest)
            print(f"  saved -> {dest.name}")
        elif info["kind"] == "7z":
            archive_dest = target_dir / Path(info["url"]).name
            _download_file(url, archive_dest)
            ok = _extract_7z(archive_dest, wanted, target_dir)
            if ok:
                archive_dest.unlink(missing_ok=True)
                print(f"  extracted -> {', '.join(wanted)}")
            else:
                print(
                    f"  [WARN] Downloaded {archive_dest.name}, but neither `7z` nor `py7zr` is installed.\n"
                    f"         Please extract {', '.join(wanted)} into {target_dir} manually,\n"
                    f"         or install 7-Zip / `pip install py7zr` and re-run."
                )

    print("[fonts] Done. You can pass `--fonts-dir` or set `MANGAKIT_FONTS_DIR` if using a custom location.")


if __name__ == "__main__":
    main()
