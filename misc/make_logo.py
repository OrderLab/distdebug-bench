#!/usr/bin/env python3
"""Generate the DistDebug-Bench logo family as SVG (and optionally PNG).

The mark is a small cluster: four healthy nodes on a ring, and one node whose
links have dropped (dotted) and that is framed by a localization reticle. It
stands for what the benchmark asks of an agent: find the faulty component in a
distributed system and point at it.

Outputs (written next to this script unless --out is given):

    mark.svg / mark-dark.svg              the symbol alone, transparent
    icon.svg                              the symbol on a rounded tile (avatar, favicon)
    logo.svg / logo-dark.svg              horizontal lockup: symbol + wordmark
    social-preview.svg                    1280x640 card for GitHub's social preview
    *.png                                 raster copies, if rsvg-convert is installed

The wordmark is set in Inter Display (SIL Open Font License) and converted to
outlines, so the SVGs render the same everywhere without the font installed.

Requirements: pip install fonttools uharfbuzz
Usage:        python make_logo.py [--font-dir DIR] [--out DIR] [--no-png]
"""

from __future__ import annotations

import argparse
import math
import shutil
import subprocess
from pathlib import Path

import uharfbuzz as hb
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

# --------------------------------------------------------------------------
# Palette
# --------------------------------------------------------------------------
LIGHT = dict(ink="#0B1220", muted="#64748B", link="#94A3B8", accent="#FF4F2E")
DARK = dict(ink="#E6EDF3", muted="#9AA7B6", link="#5B6778", accent="#FF6A4D")
TILE = dict(bg="#0B1220", ink="#F8FAFC", link="#475569", accent="#FF5A3A")

# --------------------------------------------------------------------------
# Geometry of the mark, in a 120 x 120 box
# --------------------------------------------------------------------------
BOX = 120
RING_C = (56.0, 52.0)  # ring centre (nudged up-left so the reticle fits)
RING_R = 40.0
N_NODES = 5
FAULT = 2  # index of the faulty node (bottom right)
BROKEN = (1, 2)  # edges i -> i+1 that are dropped
NODE_R = 8.5
EDGE_W = 6.0
DOT_W = 4.6
DOT_GAP = 7.5
RETICLE_H = 17.5  # half-size of the reticle
RETICLE_ARM = 7.5
RETICLE_W = 4.5


def ring_points():
    cx, cy = RING_C
    return [
        (cx + RING_R * math.cos(math.radians(-90 + i * 360 / N_NODES)),
         cy + RING_R * math.sin(math.radians(-90 + i * 360 / N_NODES)))
        for i in range(N_NODES)
    ]


def f(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


def mark(c: dict) -> str:
    """Return the mark's SVG elements for palette ``c`` in the 120 x 120 box."""
    pts = ring_points()
    out = []
    # Healthy links.
    for i in range(N_NODES):
        if i in BROKEN:
            continue
        (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % N_NODES]
        out.append(f'<line x1="{f(x1)}" y1="{f(y1)}" x2="{f(x2)}" y2="{f(y2)}" '
                   f'stroke="{c["ink"]}" stroke-width="{EDGE_W}" stroke-linecap="round"/>')
    # Dropped links: dotted, trimmed so the dots stop short of the nodes.
    for i in BROKEN:
        (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % N_NODES]
        L = math.hypot(x2 - x1, y2 - y1)
        ux, uy = (x2 - x1) / L, (y2 - y1) / L
        # Healthy end: clear the node. Faulty end: stop at the reticle.
        a = NODE_R + 5.5
        b = RETICLE_H * 1.25 + 2
        if i + 1 == FAULT:
            t0, t1 = a, L - b
        else:
            t0, t1 = b, L - a
        n = max(int((t1 - t0) // DOT_GAP), 1)
        for k in range(n + 1):
            t = t0 + (t1 - t0) * k / n
            out.append(f'<circle cx="{f(x1 + ux * t)}" cy="{f(y1 + uy * t)}" '
                       f'r="{f(DOT_W / 2)}" fill="{c["link"]}"/>')
    # Nodes.
    for i, (x, y) in enumerate(pts):
        color = c["accent"] if i == FAULT else c["ink"]
        out.append(f'<circle cx="{f(x)}" cy="{f(y)}" r="{f(NODE_R)}" fill="{color}"/>')
    # Reticle around the faulty node.
    fx, fy = pts[FAULT]
    h, a = RETICLE_H, RETICLE_ARM
    d = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            x, y = fx + sx * h, fy + sy * h
            d.append(f"M{f(x)},{f(y - sy * a)}V{f(y)}H{f(x - sx * a)}")
    out.append(f'<path d="{"".join(d)}" fill="none" stroke="{c["accent"]}" '
               f'stroke-width="{RETICLE_W}" stroke-linecap="round" stroke-linejoin="round"/>')
    return "\n  ".join(out)


def mark_bbox():
    pts = ring_points()
    xs = [x for x, _ in pts]
    ys = [y for _, y in pts]
    fx, fy = pts[FAULT]
    pad = NODE_R
    x0 = min(min(xs) - pad, fx - RETICLE_H - RETICLE_W / 2)
    x1 = max(max(xs) + pad, fx + RETICLE_H + RETICLE_W / 2)
    y0 = min(min(ys) - pad, fy - RETICLE_H - RETICLE_W / 2)
    y1 = max(max(ys) + pad, fy + RETICLE_H + RETICLE_W / 2)
    return x0, y0, x1, y1


# --------------------------------------------------------------------------
# Text to outlines
# --------------------------------------------------------------------------
class Face:
    def __init__(self, path: Path):
        self.path = path
        self.tt = TTFont(path)
        self.glyphs = self.tt.getGlyphSet()
        self.upem = self.tt["head"].unitsPerEm
        blob = hb.Blob.from_file_path(str(path))
        self.hbfont = hb.Font(hb.Face(blob))
        os2 = self.tt["OS/2"]
        self.cap = os2.sCapHeight

    def outline(self, text: str, size: float, x: float, baseline: float,
                tracking: float = 0.0):
        """Return (svg path data, advance width) for ``text`` set at ``size``."""
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(self.hbfont, buf, {"kern": True, "liga": True, "ss01": False})
        scale = size / self.upem
        order = self.tt.getGlyphOrder()
        pen = SVGPathPen(self.glyphs, ntos=lambda v: f"{v:.1f}".rstrip("0").rstrip("."))
        cursor = 0.0
        for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
            name = order[info.codepoint]
            gx = x + (cursor + pos.x_offset) * scale
            gy = baseline - pos.y_offset * scale
            tpen = TransformPen(pen, (scale, 0, 0, -scale, gx, gy))
            self.glyphs[name].draw(tpen)
            cursor += pos.x_advance + tracking * self.upem
        width = (cursor - tracking * self.upem) * scale
        return pen.getCommands(), width


# --------------------------------------------------------------------------
# Compositions
# --------------------------------------------------------------------------
def svg(w: float, h: float, body: str, title: str) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {f(w)} {f(h)}" '
            f'width="{f(w)}" height="{f(h)}" role="img" aria-label="{title}">\n'
            f'  <title>{title}</title>\n  {body}\n</svg>\n')


def build_mark(c: dict) -> str:
    x0, y0, x1, y1 = mark_bbox()
    pad = 2
    w, h = x1 - x0 + 2 * pad, y1 - y0 + 2 * pad
    body = f'<g transform="translate({f(pad - x0)} {f(pad - y0)})">\n  {mark(c)}\n  </g>'
    return svg(w, h, body, "DistDebug-Bench")


def build_icon() -> str:
    size = 512
    x0, y0, x1, y1 = mark_bbox()
    mw, mh = x1 - x0, y1 - y0
    s = size * 0.62 / max(mw, mh)
    tx = (size - mw * s) / 2 - x0 * s
    ty = (size - mh * s) / 2 - y0 * s
    c = dict(ink=TILE["ink"], link=TILE["link"], accent=TILE["accent"])
    body = (f'<rect width="{size}" height="{size}" rx="112" fill="{TILE["bg"]}"/>\n'
            f'  <g transform="translate({f(tx)} {f(ty)}) scale({f(s)})">\n  {mark(c)}\n  </g>')
    return svg(size, size, body, "DistDebug-Bench")


def wordmark(bold: Face, light: Face, c: dict, size: float, x: float, baseline: float):
    """'DistDebug' in bold ink, '-Bench' in a lighter weight and muted colour."""
    track = -0.012
    d1, w1 = bold.outline("DistDebug", size, x, baseline, track)
    d2, w2 = light.outline("-Bench", size, x + w1 + size * 0.01, baseline, track)
    body = (f'<path d="{d1}" fill="{c["ink"]}"/>\n'
            f'  <path d="{d2}" fill="{c["muted"]}"/>')
    return body, w1 + size * 0.01 + w2


def build_logo(bold: Face, light: Face, c: dict) -> str:
    x0, y0, x1, y1 = mark_bbox()
    mh = y1 - y0
    H = 120.0  # mark drawn 120 px tall
    s = H / mh
    pad = 4
    size = 64.0
    cap = bold.cap * size / bold.upem
    # Optically centre the cap height on the ring centre, not the bbox.
    ring_cy = (RING_C[1] - y0) * s + pad
    baseline = ring_cy + cap / 2
    gap = 26
    tx = (x1 - x0) * s + pad + gap
    text, tw = wordmark(bold, light, c, size, tx, baseline)
    W = tx + tw + pad
    Ht = H + 2 * pad
    body = (f'<g transform="translate({f(pad - x0 * s)} {f(pad - y0 * s)}) scale({f(s)})">\n  {mark(c)}\n  </g>\n'
            f'  {text}')
    return svg(W, Ht, body, "DistDebug-Bench")


def build_social(bold: Face, light: Face, regular: Face) -> str:
    W, H = 1280, 640
    c = LIGHT
    x0, y0, x1, y1 = mark_bbox()
    s = 200 / (y1 - y0)
    mw = (x1 - x0) * s
    size = 96.0
    # measure the wordmark to centre the lockup
    _, tw = wordmark(bold, light, c, size, 0, 0)
    gap = 44
    total = mw + gap + tw
    left = (W - total) / 2
    top = 190
    ring_cy = top + (RING_C[1] - y0) * s
    cap = bold.cap * size / bold.upem
    text, _ = wordmark(bold, light, c, size, left + mw + gap, ring_cy + cap / 2)
    tag = "Can LLM agents diagnose bugs in distributed systems?"
    td, tw2 = regular.outline(tag, 34, 0, 0)
    td, _ = regular.outline(tag, 34, (W - tw2) / 2, 500)
    meta = "120 real bugs  ·  11 systems  ·  5 languages  ·  root-cause localization"
    md, mw2 = regular.outline(meta, 24, 0, 0)
    md, _ = regular.outline(meta, 24, (W - mw2) / 2, 552)
    body = (f'<rect width="{W}" height="{H}" fill="#FFFFFF"/>\n'
            f'  <rect y="{H - 10}" width="{W}" height="10" fill="{c["accent"]}"/>\n'
            f'  <g transform="translate({f(left - x0 * s)} {f(top - y0 * s)}) scale({f(s)})">\n  {mark(c)}\n  </g>\n'
            f'  {text}\n'
            f'  <path d="{td}" fill="{c["ink"]}"/>\n'
            f'  <path d="{md}" fill="{c["muted"]}"/>')
    return svg(W, H, body, "DistDebug-Bench")


# --------------------------------------------------------------------------
def find_font(dirs: list[Path], name: str) -> Path:
    for d in dirs:
        for p in d.rglob(name):
            return p
    raise SystemExit(f"Could not find {name}; pass --font-dir pointing at Inter Display "
                     "(https://github.com/rsms/inter/releases).")


def main():
    here = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--font-dir", type=Path, action="append",
                    help="directory containing InterDisplay-*.otf (searched recursively)")
    ap.add_argument("--out", type=Path, default=here)
    ap.add_argument("--no-png", action="store_true")
    args = ap.parse_args()

    dirs = args.font_dir or [Path("/usr/share/fonts"), Path.home() / "Library/Fonts",
                             Path("/Library/Fonts"), Path.home() / ".local/share/fonts"]
    dirs = [d for d in dirs if d.exists()]
    bold = Face(find_font(dirs, "InterDisplay-Bold.otf"))
    light = Face(find_font(dirs, "InterDisplay-Regular.otf"))
    regular = Face(find_font(dirs, "InterDisplay-Regular.otf"))

    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    files = {
        "mark.svg": build_mark(LIGHT),
        "mark-dark.svg": build_mark(DARK),
        "icon.svg": build_icon(),
        "logo.svg": build_logo(bold, light, LIGHT),
        "logo-dark.svg": build_logo(bold, light, DARK),
        "social-preview.svg": build_social(bold, light, regular),
    }
    for name, text in files.items():
        (out / name).write_text(text)
        print("wrote", out / name)

    if args.no_png:
        return
    if not shutil.which("rsvg-convert"):
        print("rsvg-convert not found; skipping PNG export")
        return
    rasters = [("icon.svg", "icon.png", ["-w", "512"]),
               ("logo.svg", "logo.png", ["-z", "2"]),
               ("logo-dark.svg", "logo-dark.png", ["-z", "2"]),
               ("social-preview.svg", "social-preview.png", ["-w", "1280"])]
    for src, dst, opts in rasters:
        subprocess.run(["rsvg-convert", *opts, str(out / src), "-o", str(out / dst)], check=True)
        print("wrote", out / dst)


if __name__ == "__main__":
    main()
