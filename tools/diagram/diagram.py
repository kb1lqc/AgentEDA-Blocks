#!/usr/bin/env python3
"""Render a channel block diagram (Fox-1 MPPT figure style) to SVG from a TOML spec.

Usage: python3 tools/diagram/diagram.py <spec.toml> [out.svg]
Spec format: see boards/FourStringSwitchMonitor/block-diagram.toml. Standard library only (Python 3.11+).
Text and values come from the spec; this script only places them. Output is deterministic.
"""
import sys
import tomllib
from pathlib import Path
from xml.sax.saxutils import escape

COLORS = {
    "switch": ("#f5a623", "#8a5a00"),
    "monitor": ("#b4c7e7", "#2f4a8a"),
    "host": ("#a9d18e", "#3a6b1f"),
    "ext": ("#d9d9d9", "#444444"),
}
RED, GREEN, INK = "#b22222", "#3a7d1e", "#111111"
FONT = "font-family:Helvetica,Arial,sans-serif"

# Geometry (px).
W = 1120
TOP = 96
PITCH = 150
STAGE_H = 56
STAGE_W = 170
GAP = 80
BUS_X = 250
LINE = 5


def t(x, y, s, size=14, bold=False, fill=INK, anchor="middle", italic=False):
    w = "700" if bold else "400"
    st = "italic" if italic else "normal"
    return (f'<text x="{x}" y="{y}" text-anchor="{anchor}" fill="{fill}" '
            f'style="{FONT};font-size:{size}px;font-weight:{w};font-style:{st}">{escape(s)}</text>')


def line(x1, y1, x2, y2, w=LINE, color=INK, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="{w}"{d}/>'


def box(x, y, w, h, kind, title, sub=()):
    fill, stroke = COLORS[kind]
    out = [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{fill}" stroke="{stroke}" stroke-width="2"/>']
    n = 1 + len(sub)
    y0 = y + h / 2 - (n - 1) * 9 + 5
    out.append(t(x + w / 2, y0, title, 16, True))
    for i, s in enumerate(sub):
        out.append(t(x + w / 2, y0 + 18 * (i + 1), s, 12))
    return out


def render(spec):
    rows = spec["rows"]
    tpl = spec["row"]
    n = len(rows)
    height = TOP + n * PITCH + 40
    mid_ys = [TOP + i * PITCH + 30 + STAGE_H / 2 for i in range(n)]
    bus_top, bus_bot = mid_ys[0], mid_ys[-1]
    bus_mid = (bus_top + bus_bot) / 2
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {height}" width="{W}" height="{height}">',
         f'<rect width="{W}" height="{height}" fill="#ffffff"/>']
    s.append(t(W / 2, 34, spec["title"], 24, True, "#1a1aa6"))
    s.append(t(W / 2, 60, spec["subtitle"], 14, False, "#555555", italic=True))

    # Input box and the common bus.
    inp = spec["input"]
    s += box(28, bus_mid - 40, 150, 80, "ext", inp["name"], inp.get("sub", []))
    s.append(t(214, bus_mid - 10, inp["net"], 15, True, RED))
    s.append(line(178, bus_mid, BUS_X, bus_mid))
    s.append(line(BUS_X, bus_top, BUS_X, bus_bot))

    x1 = BUS_X + 50
    x2 = x1 + STAGE_W + GAP
    xe = x2 + STAGE_W
    out_x = xe + 90
    for i, r in enumerate(rows):
        y0 = TOP + i * PITCH
        my = mid_ys[i]
        sub = lambda v: v.replace("{n}", r)
        # String container.
        cx, cw = x1 - 18, (xe + 18) - (x1 - 18)
        s.append(f'<rect x="{cx}" y="{y0}" width="{cw}" height="{PITCH - 24}" rx="8" fill="none" '
                 f'stroke="#888" stroke-width="1.2" stroke-dasharray="6 4"/>')
        s.append(t(cx + 10, y0 + 17, sub(tpl["label"]), 12, True, "#666", anchor="start"))
        # Power path: bus tap, stage 1, link, stage 2, output.
        s.append(line(BUS_X, my, x1, my))
        s.append(line(x1 + STAGE_W, my, x2, my))
        s.append(line(xe, my, out_x, my))
        s.append(t((x1 + STAGE_W + x2) / 2, my - 9, tpl["link"], 11, False, RED))
        for k, (st, xx) in enumerate(((tpl["stage"][0], x1), (tpl["stage"][1], x2))):
            s += box(xx, my - STAGE_H / 2, STAGE_W, STAGE_H, st["kind"], st["name"], st.get("sub", []))
            yb = my + STAGE_H / 2
            for j, (arrow, lab) in enumerate([("↓ ", sub(v)) for v in st.get("in", [])]
                                             + [("↑ ", sub(v)) for v in st.get("out", [])]):
                s.append(t(xx + STAGE_W / 2, yb + 22 + 15 * j, arrow + lab, 12, True, GREEN))
        s.append(t(out_x + 8, my - 4, sub(tpl["out_net"]), 15, True, RED, anchor="start"))
        s.append(t(out_x + 8, my + 14, sub(tpl["out_sub"]), 11, False, "#555", anchor="start"))

    # Host.
    h = spec["host"]
    hx, hw = out_x + 150, W - (out_x + 150) - 20
    hh = 150
    hy = bus_mid - hh / 2
    s += box(hx, hy, hw, hh, "host", h["name"], h["sub"])
    s.append("</svg>")
    return "\n".join(s)


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    spec_path = Path(argv[1])
    spec = tomllib.loads(spec_path.read_text())
    out = Path(argv[2]) if len(argv) > 2 else spec_path.with_suffix(".svg")
    out.write_text(render(spec) + "\n")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
