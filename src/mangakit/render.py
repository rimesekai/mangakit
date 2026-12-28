"""Headless Chrome CDP transparent OpenType vertical/horizontal text renderer + lossless PIL compositor."""

from __future__ import annotations

import base64
import functools
import html
import http.server
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.request
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import Image
import websocket

from .clean import clean_image


# Font specs served dynamically when present in the configured fonts directory.
# Each tuple: (css_family, weight, filenames_in_priority_order)
_FONT_SPECS: list[tuple[str, str, tuple[str, ...]]] = [
    ("RHR", "400", ("ResourceHanRoundedCN-Regular.ttf",)),
    ("RHR", "500", ("ResourceHanRoundedCN-Medium.ttf",)),
    ("RHR", "700", ("ResourceHanRoundedCN-Bold.ttf",)),
    ("RHR", "900", ("ResourceHanRoundedCN-Heavy.ttf",)),
    (
        "MangaSerif",
        "200 900",
        ("NotoSerifSC[wght].ttf", "NotoSerifSC-VF.ttf"),
    ),
    (
        "MangaSerif",
        "600",
        ("SourceHanSerifCN-SemiBold.otf", "SourceHanSerifSC-SemiBold.otf", "SourceHanSerifCN-Bold.otf"),
    ),
    (
        "MangaSerifHeavy",
        "900",
        ("SourceHanSerifSC-Heavy.otf", "SourceHanSerifCN-Heavy.otf"),
    ),
    ("YozaiLocal", "400", ("Yozai-Regular.ttf",)),
    ("LongZhuLocal", "400", ("LongZhuTi-Regular.ttf",)),
    ("FengYaSong", "400", ("MaoKenWangFengYaSong.ttf",)),
]


def resolve_fonts_dir(fonts_dir: str | Path | None = None) -> Path | None:
    """Locate the fonts directory via CLI arg, env var MANGAKIT_FONTS_DIR, ./fonts, or ~/.mangakit/fonts."""
    candidates: list[Path] = []
    if fonts_dir is not None:
        candidates.append(Path(fonts_dir))
    env_dir = os.environ.get("MANGAKIT_FONTS_DIR")
    if env_dir:
        candidates.append(Path(env_dir))
    candidates.append(Path.cwd() / "fonts")
    candidates.append(Path(__file__).resolve().parents[2] / "fonts")
    candidates.append(Path.home() / ".mangakit" / "fonts")

    for c in candidates:
        if c.exists() and c.is_dir():
            return c
    return None


def resolve_source_path(source: str | Path, config_path: str | Path | None = None) -> Path:
    """Resolve page_cfg['source']: absolute path, relative to page JSON dir, or relative to CWD."""
    p = Path(source)
    if p.is_absolute():
        return p
    if config_path is not None:
        rel = (Path(config_path).resolve().parent / p).resolve()
        if rel.exists():
            return rel
    return p.resolve()


def _find_browser(browser_path: str | Path | None = None) -> str:
    """Locate Chrome, Chromium, or Edge across Windows, macOS, and Linux."""
    if browser_path:
        p = str(browser_path)
        if os.path.exists(p):
            return p
        raise FileNotFoundError(f"Configured browser executable not found: {p}")

    env_browser = os.environ.get("MANGAKIT_CHROME") or os.environ.get("CHROME_PATH")
    if env_browser and os.path.exists(env_browser):
        return env_browser

    for cmd in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "msedge", "chrome"):
        found = shutil.which(cmd)
        if found:
            return found

    sys_name = platform.system()
    candidates: list[str] = []
    if sys_name == "Windows":
        local_app = os.environ.get("LOCALAPPDATA", "")
        candidates = [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.join(local_app, r"Google\Chrome\Application\chrome.exe"),
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        ]
    elif sys_name == "Darwin":
        candidates = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ]
    else:
        candidates = [
            "/usr/bin/google-chrome",
            "/usr/bin/google-chrome-stable",
            "/usr/bin/chromium",
            "/usr/bin/chromium-browser",
            "/usr/bin/microsoft-edge",
        ]

    for p in candidates:
        if p and os.path.exists(p):
            return p
    raise FileNotFoundError(
        "No Chrome/Chromium/Edge executable found. Install Chrome/Edge or set MANGAKIT_CHROME=/path/to/chrome."
    )


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _format_rich_text(text: str, vertical: bool = True, auto_tcy: bool = True) -> str:
    """Convert inline lightweight markup into safe HTML with vertical TCY and ruby support.

    Supported tags in text:
      <tcy>15</tcy>                -> upright combined horizontal-in-vertical
      <ruby>主字<rt>旁注</rt></ruby> -> native vertical/horizontal ruby
      <b>..</b>                    -> bold span
      <shout>..</shout>            -> heavy shout emphasis (1.28em)
      <big>..</big>                -> enlarged heavy emphasis (1.42em)
      <small>..</small>            -> smaller text (0.84em)
      <br> or \\n                  -> line break
    """
    token_re = re.compile(
        r"(</?(?:tcy|ruby|rt|b|shout|big|small|br)>|\n)",
        re.IGNORECASE,
    )
    parts = token_re.split(text)
    out: list[str] = []
    in_tcy = False

    def _apply_auto_tcy(escaped_chunk: str) -> str:
        if not vertical or in_tcy:
            return escaped_chunk
        # Force per-glyph 90deg vertical rotation for ellipsis & em-dash
        # (Note: wave dash '～' natively rotates via OpenType 'vert' and must NOT be rotated again)
        escaped_chunk = re.sub(
            r"([…—])",
            r'<span class="v-rot">\1</span>',
            escaped_chunk,
        )
        if not auto_tcy:
            return escaped_chunk
        # Combine !? / ?! / !! / ！？ / ？！ / ！！ and standalone 2-digit numbers
        escaped_chunk = re.sub(
            r"(！？|？！|！！|!\?|\?!|!!)",
            lambda m: f'<span class="tcy">{m.group(1).replace("！", "!").replace("？", "?")}</span>',
            escaped_chunk,
        )
        escaped_chunk = re.sub(
            r"(?<![0-9A-Za-z])([0-9]{2})(?![0-9A-Za-z])",
            r'<span class="tcy">\1</span>',
            escaped_chunk,
        )
        return escaped_chunk

    for part in parts:
        if not part:
            continue
        low = part.lower()
        if part == "\n" or low == "<br>":
            out.append("<br>")
        elif low == "<tcy>":
            in_tcy = True
            out.append('<span class="tcy">')
        elif low == "</tcy>":
            in_tcy = False
            out.append("</span>")
        elif low == "<shout>":
            out.append('<span class="inline-shout">')
        elif low == "</shout>":
            out.append("</span>")
        elif low == "<big>":
            out.append('<span class="inline-big">')
        elif low == "</big>":
            out.append("</span>")
        elif low == "<small>":
            out.append('<span class="inline-small">')
        elif low == "</small>":
            out.append("</span>")
        elif low in ("<b>", "</b>", "<ruby>", "</ruby>", "<rt>", "</rt>"):
            out.append(low)
        else:
            out.append(_apply_auto_tcy(html.escape(part)))
    return "".join(out)


def _build_font_face_css(font_base_url: str, fonts_dir: Path | None) -> str:
    """Emit @font-face declarations only for font files actually present on disk."""
    if fonts_dir is None or not fonts_dir.exists():
        return ""
    blocks: list[str] = []
    for family, weight, names in _FONT_SPECS:
        chosen = None
        for fname in names:
            if (fonts_dir / fname).is_file():
                chosen = fname
                break
        if chosen is None:
            continue
        fmt = "opentype" if chosen.lower().endswith(".otf") else "truetype"
        blocks.append(
            f"@font-face {{\n"
            f"  font-family: '{family}';\n"
            f"  src: url('{font_base_url}/fonts/{chosen}') format('{fmt}');\n"
            f"  font-weight: {weight};\n"
            f"  font-style: normal;\n"
            f"}}"
        )
    return "\n".join(blocks)


def _build_html(
    page_cfg: dict[str, Any],
    width: int,
    height: int,
    font_base_url: str,
    fonts_dir: Path | None = None,
) -> str:
    """Build transparent exact-size HTML overlay with OpenType vertical/horizontal typesetting."""
    items_html: list[str] = []

    for idx, item in enumerate(page_cfg.get("texts", [])):
        box = item["box"]  # [x, y, w, h]
        x, y, bw, bh = box
        direction = item.get("direction", "vertical")  # vertical | horizontal
        style_role = item.get("role", "normal")
        font_size = float(item.get("font_size", 26))
        min_font_size = float(item.get("min_font_size", max(13, font_size * 0.65)))
        line_height = float(item.get("line_height", 1.24 if direction == "vertical" else 1.32))
        letter_spacing = item.get("letter_spacing", "0.02em" if direction == "vertical" else "0.01em")
        color = item.get("color", "#1B1B1F")
        align = item.get("align", "center")
        justify = item.get("justify", "center")
        stroke_color = item.get("stroke_color")
        stroke_width = float(item.get("stroke_width", 0))
        shadow = item.get("shadow")
        bg_pill = item.get("bg_pill")
        rotate = float(item.get("rotate", 0))
        auto_fit = bool(item.get("auto_fit", True))
        auto_tcy = bool(item.get("auto_tcy", True))
        padding = item.get("padding", "2px")
        font_weight = item.get("font_weight")

        justify_map = {"start": "flex-start", "center": "center", "end": "flex-end"}
        align_map = {"start": "flex-start", "center": "center", "end": "flex-end"}
        text_align_map = {"start": "left", "center": "center", "end": "right"}

        box_styles = [
            f"left:{x}px",
            f"top:{y}px",
            f"width:{bw}px",
            f"height:{bh}px",
            f"padding:{padding}",
            f"justify-content:{justify_map.get(justify, 'center')}",
            f"align-items:{align_map.get(align, 'center')}",
        ]
        if rotate:
            box_styles.append(f"transform:rotate({rotate}deg)")
        if bg_pill:
            box_styles.append(f"background:{bg_pill}")
            box_styles.append(f"border-radius:{item.get('border_radius', '6px')}")

        inner_styles = [
            f"font-size:{font_size}px",
            f"line-height:{line_height}",
            f"letter-spacing:{letter_spacing}",
            f"color:{color}",
            f"text-align:{text_align_map.get(item.get('text_align', 'start' if direction == 'vertical' else align), 'left')}",
        ]
        if font_weight is not None:
            inner_styles.append(f"font-weight:{font_weight}")
        if stroke_color and stroke_width > 0:
            inner_styles.append(f"-webkit-text-stroke:{stroke_width}px {stroke_color}")
            inner_styles.append("paint-order:stroke fill")
        if shadow:
            inner_styles.append(f"text-shadow:{shadow}")

        rich = _format_rich_text(item["text"], vertical=(direction == "vertical"), auto_tcy=auto_tcy)
        cls = f"tb dir-{direction} role-{style_role}"
        items_html.append(
            f'<div class="tb-wrap" data-id="{html.escape(str(item.get("id", idx)))}" '
            f'data-autofit="{1 if auto_fit else 0}" data-minfs="{min_font_size}" '
            f'style="{";".join(box_styles)}">'
            f'<div class="{cls}" style="{";".join(inner_styles)}">{rich}</div>'
            f"</div>"
        )

    font_faces = _build_font_face_css(font_base_url, fonts_dir)
    sans_fallback = "'RHR', 'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', 'Noto Sans CJK SC', sans-serif"
    serif_fallback = "'MangaSerif', 'Source Han Serif SC', 'Noto Serif SC', 'Songti SC', 'SimSun', serif"
    hand_fallback = "'YozaiLocal', 'RHR', 'Kaiti SC', 'STKaiti', 'KaiTi', cursive, sans-serif"

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<style>
{font_faces}

* {{
  box-sizing: border-box;
  margin: 0;
  padding: 0;
}}
html, body {{
  width: {width}px;
  height: {height}px;
  overflow: hidden;
  background: transparent;
  -webkit-font-smoothing: antialiased;
  text-rendering: geometricPrecision;
}}
.canvas {{
  position: relative;
  width: {width}px;
  height: {height}px;
  overflow: hidden;
  background: transparent;
}}
.tb-wrap {{
  position: absolute;
  display: flex;
  overflow: visible;
}}
.tb {{
  white-space: nowrap;
  font-kerning: normal;
  font-feature-settings: "palt" 0;
}}
.dir-vertical {{
  writing-mode: vertical-rl;
  text-orientation: mixed;
  font-feature-settings: "vert" 1, "vrt2" 1;
}}
.dir-horizontal {{
  writing-mode: horizontal-tb;
}}

/* Layered manga font roles with graceful cross-platform fallbacks */
.role-normal {{
  font-family: {sans_fallback};
  font-weight: 500;
}}
.role-soft {{
  font-family: {sans_fallback};
  font-weight: 400;
}}
.role-narration {{
  font-family: {serif_fallback};
  font-weight: 600;
}}
.role-bold {{
  font-family: {sans_fallback};
  font-weight: 700;
}}
.role-shout {{
  font-family: {sans_fallback};
  font-weight: 900;
}}
.role-handwritten {{
  font-family: {hand_fallback};
  font-weight: 400;
}}
.role-note {{
  font-family: {sans_fallback};
  font-weight: 700;
}}
.role-margin_note {{
  font-family: {sans_fallback};
  font-weight: 500;
}}
.role-profile_title {{
  font-family: {sans_fallback};
  font-weight: 900;
}}
.role-profile_label {{
  font-family: {sans_fallback};
  font-weight: 500;
}}
.role-profile_value {{
  font-family: {sans_fallback};
  font-weight: 700;
}}

.tcy {{
  text-combine-upright: all;
  -webkit-text-combine: horizontal;
  font-variant-numeric: proportional-nums;
}}
.v-rot {{
  display: inline-block;
  writing-mode: horizontal-tb;
  font-feature-settings: "vert" 0, "vrt2" 0;
  transform: rotate(90deg);
  line-height: 1;
  width: 1em;
  height: 1em;
  text-align: center;
  vertical-align: middle;
}}
.inline-shout {{
  font-family: {sans_fallback};
  font-weight: 900;
  font-size: 1.28em;
}}
.inline-big {{
  font-family: {sans_fallback};
  font-weight: 900;
  font-size: 1.42em;
}}
.inline-small {{
  font-size: 0.84em;
}}
ruby {{
  ruby-position: over;
}}
rt {{
  font-size: 0.44em;
  font-weight: 500;
  letter-spacing: 0.02em;
}}
</style>
</head>
<body>
<div class="canvas">
{"".join(items_html)}
</div>
<script>
window.__MANGAKIT_LOG = [];
window.__MANGAKIT_READY = false;
document.fonts.ready.then(() => {{
  const wraps = document.querySelectorAll('.tb-wrap');
  for (const w of wraps) {{
    if (w.dataset.autofit !== '1') continue;
    const tb = w.querySelector('.tb');
    const minFs = parseFloat(w.dataset.minfs || '14');
    const maxW = w.clientWidth;
    const maxH = w.clientHeight;
    let fs = parseFloat(getComputedStyle(tb).fontSize);
    let shrunk = false;
    while (fs > minFs) {{
      const r = tb.getBoundingClientRect();
      if (r.width <= maxW + 1 && r.height <= maxH + 1) break;
      fs = Math.max(minFs, fs - 0.5);
      tb.style.fontSize = fs + 'px';
      shrunk = true;
    }}
    const fr = tb.getBoundingClientRect();
    if (shrunk || fr.width > maxW + 2 || fr.height > maxH + 2) {{
      window.__MANGAKIT_LOG.push({{
        id: w.dataset.id,
        final_fs: fs,
        box: [maxW, maxH],
        actual: [Math.round(fr.width), Math.round(fr.height)]
      }});
    }}
  }}
  window.__MANGAKIT_READY = true;
}});
</script>
</body>
</html>
"""


class _AssetHandler(http.server.BaseHTTPRequestHandler):
    """Minimal local HTTP handler serving fonts & dynamic HTML to headless Chrome."""

    def __init__(
        self,
        *args: Any,
        html_store: dict[str, bytes],
        fonts_dir: Path | None,
        **kwargs: Any,
    ) -> None:
        self._html_store = html_store
        self._fonts_dir = fonts_dir
        super().__init__(*args, **kwargs)

    def log_message(self, format: str, *args: Any) -> None:
        return  # silent

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path.startswith("/page/"):
            key = path[len("/page/") :]
            data = self._html_store.get(key)
            if data is None:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if path.startswith("/fonts/") and self._fonts_dir is not None:
            fname = os.path.basename(path)
            fpath = self._fonts_dir / fname
            if fpath.is_file():
                data = fpath.read_bytes()
                ctype = "font/otf" if fpath.suffix.lower() == ".otf" else "font/ttf"
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

        self.send_error(404)


class ChromeOverlayRenderer:
    """Reusable headless Chrome CDP session for batch rendering transparent text overlays."""

    def __init__(
        self,
        fonts_dir: str | Path | None = None,
        browser_path: str | Path | None = None,
    ) -> None:
        self.fonts_dir = resolve_fonts_dir(fonts_dir)
        self.browser_path = browser_path
        self._html_store: dict[str, bytes] = {}
        self._http_port = _find_free_port()
        self._cdp_port = _find_free_port()
        self._profile_dir = tempfile.mkdtemp(prefix="mangakit_chrome_")
        self._server: http.server.ThreadingHTTPServer | None = None
        self._server_thread: threading.Thread | None = None
        self._proc: subprocess.Popen[bytes] | None = None
        self._ws: websocket.WebSocket | None = None
        self._cmd_id = 0

    def __enter__(self) -> "ChromeOverlayRenderer":
        handler_cls = functools.partial(
            _AssetHandler,
            html_store=self._html_store,
            fonts_dir=self.fonts_dir,
        )
        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", self._http_port), handler_cls)
        self._server_thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._server_thread.start()

        browser = _find_browser(self.browser_path)
        cmd = [
            browser,
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            "--hide-scrollbars",
            "--force-device-scale-factor=1",
            f"--remote-debugging-port={self._cdp_port}",
            f"--user-data-dir={self._profile_dir}",
        ]
        if os.environ.get("CI") or os.environ.get("MANGAKIT_NO_SANDBOX"):
            cmd.extend(["--no-sandbox", "--disable-dev-shm-usage"])
        cmd.append("about:blank")
        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        ws_url = None
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        deadline = time.time() + 20
        while time.time() < deadline:
            try:
                with opener.open(f"http://127.0.0.1:{self._cdp_port}/json/list", timeout=2) as resp:
                    targets = json.loads(resp.read().decode("utf-8"))
                    for t in targets:
                        if t.get("type") == "page" and t.get("webSocketDebuggerUrl"):
                            ws_url = t["webSocketDebuggerUrl"]
                            break
                if ws_url:
                    break
            except Exception:
                time.sleep(0.25)

        if not ws_url:
            self.__exit__(None, None, None)
            raise RuntimeError("Headless Chrome CDP failed to start within 20s")

        self._ws = websocket.create_connection(ws_url, timeout=30)
        self._cdp("Page.enable")
        self._cdp("Runtime.enable")
        self._cdp(
            "Emulation.setDefaultBackgroundColorOverride",
            {"color": {"r": 0, "g": 0, "b": 0, "a": 0}},
        )
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._ws is not None:
            try:
                self._ws.close()
            except Exception:
                pass
            self._ws = None
        if self._proc is not None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=5)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None
        shutil.rmtree(self._profile_dir, ignore_errors=True)

    def _cdp(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        assert self._ws is not None
        self._cmd_id += 1
        cid = self._cmd_id
        payload = {"id": cid, "method": method, "params": params or {}}
        self._ws.send(json.dumps(payload))
        while True:
            msg = json.loads(self._ws.recv())
            if msg.get("id") == cid:
                if "error" in msg:
                    raise RuntimeError(f"CDP error on {method}: {msg['error']}")
                return msg.get("result", {})

    def render_overlay(self, page_cfg: dict[str, Any], width: int, height: int) -> tuple[Image.Image, list[dict[str, Any]]]:
        """Render transparent RGBA text overlay for a single page."""
        base_url = f"http://127.0.0.1:{self._http_port}"
        html_doc = _build_html(page_cfg, width, height, base_url, fonts_dir=self.fonts_dir)
        key = f"p_{time.time_ns()}.html"
        self._html_store[key] = html_doc.encode("utf-8")

        try:
            self._cdp(
                "Emulation.setDeviceMetricsOverride",
                {
                    "width": width,
                    "height": height,
                    "deviceScaleFactor": 1,
                    "mobile": False,
                },
            )
            self._cdp("Page.navigate", {"url": f"{base_url}/page/{key}"})

            deadline = time.time() + 15
            while time.time() < deadline:
                ev = self._cdp(
                    "Runtime.evaluate",
                    {"expression": "Boolean(window.__MANGAKIT_READY)", "returnByValue": True},
                )
                if ev.get("result", {}).get("value") is True:
                    break
                time.sleep(0.05)
            else:
                raise TimeoutError("Timed out waiting for Chrome font/layout ready")

            time.sleep(0.05)
            log_ev = self._cdp(
                "Runtime.evaluate",
                {"expression": "JSON.stringify(window.__MANGAKIT_LOG || [])", "returnByValue": True},
            )
            logs = json.loads(log_ev.get("result", {}).get("value", "[]"))

            shot = self._cdp(
                "Page.captureScreenshot",
                {
                    "format": "png",
                    "fromSurface": True,
                    "clip": {"x": 0, "y": 0, "width": width, "height": height, "scale": 1},
                },
            )
            png_bytes = base64.b64decode(shot["data"])
            overlay = Image.open(BytesIO(png_bytes)).convert("RGBA")
            return overlay, logs
        finally:
            self._html_store.pop(key, None)


def render_page(
    page_cfg: dict[str, Any],
    out_path: str | Path,
    renderer: ChromeOverlayRenderer | None = None,
    save_cleaned_path: str | Path | None = None,
    config_path: str | Path | None = None,
    fonts_dir: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Run full clean -> overlay render -> lossless alpha composite -> PNG export."""
    src_path = resolve_source_path(page_cfg["source"], config_path=config_path)
    orig = Image.open(src_path)
    w, h = orig.size

    cleaned = clean_image(orig, page_cfg.get("clean", []))
    if save_cleaned_path is not None:
        Path(save_cleaned_path).parent.mkdir(parents=True, exist_ok=True)
        cleaned.save(save_cleaned_path)

    if renderer is not None:
        overlay, logs = renderer.render_overlay(page_cfg, w, h)
    else:
        with ChromeOverlayRenderer(fonts_dir=fonts_dir) as local_r:
            overlay, logs = local_r.render_overlay(page_cfg, w, h)

    if overlay.size != (w, h):
        overlay = overlay.resize((w, h), Image.Resampling.LANCZOS)

    final_rgba = Image.alpha_composite(cleaned.convert("RGBA"), overlay)
    final_img = final_rgba if orig.mode == "RGBA" else final_rgba.convert("RGB")

    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    final_img.save(out_p, format="PNG", compress_level=6)
    return logs
