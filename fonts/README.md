# Fonts Directory

To keep this repository lightweight, binary font files (`.ttf` / `.otf`) are excluded via `.gitignore`.

Run the bundled downloader to fetch the recommended **SIL OFL 1.1** (free for personal & commercial use) CJK manga fonts:

```bash
python scripts/download_fonts.py
```

| Role in `mangakit` | Recommended Font | License |
| --- | --- | --- |
| `normal` / `soft` / `bold` / `shout` / `note` | Resource Han Rounded CN (`Regular`/`Medium`/`Bold`/`Heavy`) | SIL OFL 1.1 |
| `narration` | Noto Serif SC Variable (`NotoSerifSC[wght].ttf`) | SIL OFL 1.1 |
| `handwritten` | Yozai Regular (`Yozai-Regular.ttf`) | SIL OFL 1.1 |

If fonts are not downloaded yet, `mangakit` still works out of the box by gracefully falling back to your system CJK fonts (`PingFang SC`, `Microsoft YaHei`, `Noto Sans CJK SC`, etc.).
