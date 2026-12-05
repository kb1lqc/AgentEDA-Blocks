#!/usr/bin/env python3
"""Placement generator for the non-block levels of FourStringSwitchMonitor (root sheet and STR1..STR4 sheets).

    python3 boards/FourStringSwitchMonitor/arrange_board.py [--eda DIR]

Reads eda/FourStringSwitchMonitor.kicad_sch and eda/STRn.kicad_sch as `pcb apply schematic` left them (or as an
earlier run of this script left them) and rewrites placement, wiring, labels, group boxes, paper and title blocks.
Parts are selected by sheet name, value or reference, never by position; every coordinate is computed from the
sheet-symbol and symbol-pin geometry; the instance prefix is taken from the file name. Nothing here changes
connectivity: gate it with `pcb apply schematic --no-open` twice (second run "schematic unchanged") and the netlist
diff. The stamped block sheets eda/STRn.TPS.kicad_sch and eda/STRn.INA.kicad_sch are never read or written.

Root: block diagram, left to right: input jacks, the VIN bus, four string sheet symbols, output jacks (one pair per
string) and the host header; board-level nets are local labels. String sheets: BUS_IN -> TPS -> BUS_MID -> INA ->
BUS_OUT left to right on one straight path; interfaces right below the path; V3V3 and GND as the generated power
symbols (V3V3 up, GND down). The TPS interface rows leave the TPS symbol, drop in the channel between the two
blocks and run under INA to the same flag column as the INA interface rows.

Helpers: set ZL_TOOLS to the directory holding place.py, kicad_sexpr.py (default: ../AgentEDA-Parts/tools/schematic).
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
ZL = os.environ.get("ZL_TOOLS", str(REPO.parent / "AgentEDA-Parts" / "tools" / "schematic"))
sys.path.insert(0, ZL)
sys.path.insert(0, str(REPO / "tools" / "schematic"))
import canon  # noqa: E402
import kicad_sexpr as kx  # noqa: E402
import overlap  # noqa: E402
import place  # noqa: E402
import stamp_hash  # noqa: E402
from place import Sheet  # noqa: E402

NS = "AgentEDA-Blocks/boards/FourStringSwitchMonitor"
DATE, REV, COMPANY, AUTHOR = "2026-12-02", "A", "Bryce Salmi Consulting", "Bryce Salmi"
SUBDIR = "boards/FourStringSwitchMonitor"
N_STRINGS = 4
TPS_BLOCK, INA_BLOCK = "TPS48000HighSideSwitch", "INA229HighSideMonitor"
# DESIGN VALUES are copied at generation time from each block's bench parent sheet (never retyped): the text node that
# starts with `first` is the content, the one that starts with "DESIGN VALUES (" is the heading.
BENCH_FIRST = {TPS_BLOCK: "Rating 12-40 V", INA_BLOCK: "Bus 12-40 V DC"}
GAP = 1.27  # clearance inside a box and between a box and its text
LINE = 2.03  # text line pitch at FONT (1.6 x size)
OPEN_ITEM = ("OPEN ITEM (issue 37): this ladder is the 12 V bench instance; its OV trip is the range above, and the "
             "28 V input is above it. The ladder must be set for this board's input range.")
STR_NOTES = ("Signal roles: EN active high; FAULT_N, PGOOD_N and ALERT_N open drain, active low; SPI CS active low; "
             "pull-ups are on the blocks.\n"
             "All strings are identical; each carries its own CS, EN, FAULT_N, PGOOD_N and ALERT_N; "
             "SPI CLK, MOSI and MISO are shared.")
ROOT_NOTES = ("VIN: one common input, 28 V nominal, tolerance not specified (open item). Input jack and wiring carry the "
              "sum of the four strings' load currents; jack rating is an open item. All jacks are placeholders, no part "
              "chosen. 3.3 V comes from J_HOST; no regulator on the board. Block values: see the bench reports of the "
              "two blocks.")


def wrap(text, width):
    """Lines of `text` at word boundaries, each at most `width` mm wide (words and newlines unchanged). tw() runs
    about 4 % short of the rendered text, so the test allows 12 % more than the estimate."""
    out = []
    for para in text.split("\n"):
        line = ""
        for word in para.split(" "):
            cand = word if not line else line + " " + word
            if line and tw(cand) * 1.12 > width:
                out.append(line)
                line = word
            else:
                line = cand
        out.append(line)
    return out


def design_values(block, width):
    """Heading and lines of a block's DESIGN VALUES, read from the bench parent sheet."""
    path = REPO / "benches" / block / "eda" / (block + "_bench.kicad_sch")
    texts = [n.args()[0] for n in Sheet.load(str(path), NS).root.nodes("text")]
    body = [t for t in texts if t.startswith(BENCH_FIRST[block])]
    head = [t for t in texts if t.startswith("DESIGN VALUES (")]
    assert len(body) == 1 and len(head) == 1, (block, body, head)
    return wrap(head[0] + " - bench report, not a per-instance run", width) + wrap(body[0], width)


def tw(text, size=place.FONT):
    """Estimated width of one line of text in mm."""
    return 1.07 * max(overlap.text_width(line, size) for line in text.split("\n"))


def r4(v):
    return round(v, 4)


class Sk:
    """Parts by reference, auto-keyed emitters."""

    def __init__(self, path):
        self.path = str(path)
        self.sh = Sheet.load(self.path, NS + "/" + Path(path).stem)
        self.n = 0

    def key(self, kind):
        self.n += 1
        return "%s%d" % (kind, self.n)

    def wire(self, *pts):
        self.sh.wire([(r4(x), r4(y)) for x, y in pts], self.key("w"))

    def junction(self, x, y):
        self.sh.junction(r4(x), r4(y), self.key("j"))

    def label(self, text, x, y, direction):
        self.sh.label(text, r4(x), r4(y), direction, self.key("l"))

    def hlabel(self, text, x, y, direction):
        self.sh.hlabel(text, r4(x), r4(y), direction, self.key("h"))

    def box(self, x1, y1, x2, y2, title):
        self.sh.group_box(r4(x1), r4(y1), r4(x2), r4(y2), title, self.key("b"))

    def text(self, s, x, y):
        """Free text, top-left anchored at (x, y); lines of `s` are separated by newlines."""
        self.sh.text(s, r4(x), r4(y), self.key("t"), "left top")

    def clear(self):
        self.sh.clear(kinds=place.SIDE_KINDS + ("text", "rectangle"))

    def put(self, ref, pin, x, y, rot, mirror=None):
        """Place symbol `ref` so that its pin `pin` lands on (x, y)."""
        s = self.sh.symbol(ref)
        p = self.sh.lib_pins(s.lib_id, s.unit)[pin]
        ox, oy = place.pin_endpoint((p.x, p.y), (0, 0), rot, mirror)
        self.sh.place_symbol(ref, r4(x - ox), r4(y - oy), rot=rot, mirror=mirror)

    def field(self, ref, which, x, y, justify=None):
        s = self.sh.symbol(ref)
        angle = 180 if s.rot == 180 else 0  # a stored 180 on a 180-degree part reads upside down: see pcb-toolchain.md
        self.sh.set_field(ref, which, r4(x - s.at[0]), r4(y - s.at[1]), angle, justify)

    def by_value(self, value, power_only=True):
        out = []
        for s in self.sh.symbols():
            if s.value == value and (not power_only or self.sh.lib_symbol(s.lib_id).get("power") is not None):
                out.append(s.ref)
        return sorted(out)


def title_block(sh, title, desc):
    sh.set_paper(place.PAPER_TABLOID)
    sh.set_title_block(title=title, rev=REV, date=DATE, company=COMPANY,
                       comments={1: stamp_hash.title_comment(sh.path, SUBDIR), 2: desc, 3: "Author: " + AUTHOR})


def sheets_by_name(sh):
    out = {}
    for s in sh.root.nodes("sheet"):
        name = [p for p in s.nodes("property") if p.args()[0] == "Sheetname"][0].args()[1]
        out[name] = s
    return out


def set_sheet(sheet, x, y, w, h, pins, name_at, file_at):
    """Position a sheet symbol, its pins {name: (x, y, angle)} and its Sheetname / Sheetfile texts."""
    sheet.get("at").set_nums(x, y)
    sheet.get("size").set_nums(w, h)
    seen = set()
    for p in sheet.nodes("pin"):
        nm = p.args()[0]
        px, py, ang = pins[nm]
        p.get("at").set_nums(r4(px), r4(py), ang)
        p.get("effects").get("justify").atoms()[1].raw = {180: "left", 0: "right", 90: "right", 270: "left"}[ang]
        seen.add(nm)
    assert seen == set(pins), (sorted(seen), sorted(pins))
    for prop, (px, py, just) in (("Sheetname", name_at), ("Sheetfile", file_at)):
        pr = [p for p in sheet.nodes("property") if p.args()[0] == prop][0]
        pr.get("at").set_nums(r4(px), r4(py), 0)
        pr.get("do_not_autoplace").atoms()[1].raw = "yes"  # KiCad would re-centre the text on load
        eff = pr.get("effects")
        if eff.get("justify") is not None:
            eff.remove(eff.get("justify"))
        eff.append(kx.parse_snippet("(justify %s)" % just), indent=4)
    return seen


# ------------------------------------------------------------------------------------------------------------------
# String sheet
# ------------------------------------------------------------------------------------------------------------------
def string_sheet(path):
    sk = Sk(path)
    sh = sk.sh
    stem = Path(path).stem  # instance name, e.g. STR1: never hard-coded
    sk.clear()
    title_block(sh, stem, "One switched, monitored string: switch, then monitor")
    sheets = sheets_by_name(sh)
    tps, ina = sheets["TPS"], sheets["INA"]

    y0 = 76.2
    yp = r4(y0 + 12.7)  # power path height: same offset from the top on both symbols
    w = 50.8
    xt = 63.5
    xi = r4(xt + w + 50.8)
    x_e = r4(xi + w + 25.4)  # flag column
    # ---- TPS symbol -----------------------------------------------------------------------------------------
    t_rows = {"FAULT_N": yp + 10.16, "PGOOD_N": yp + 15.24, "EN": yp + 20.32}
    ht = 12.7 + 20.32 + 10.16
    xtr = r4(xt + w)
    t_pins = {"BUS_IN": (xt, yp, 180), "V3V3": (xt, yp + 15.24, 180), "BUS_OUT": (xtr, yp, 0),
              "GND": (xt + 25.4, y0 + ht, 270)}
    t_pins.update({k: (xtr, v, 0) for k, v in t_rows.items()})
    set_sheet(tps, xt, y0, w, ht, t_pins, (xt, y0 - 1.9, "left bottom"), (xt, y0 + ht + 1.9, "left top"))
    # ---- INA symbol -----------------------------------------------------------------------------------------
    i_names = ("ALERT_N", "SPI.CS", "SPI.CLK", "SPI.MOSI", "SPI.MISO")
    i_rows = dict(zip(i_names, [yp + 10.16, yp + 20.32, yp + 25.4, yp + 30.48, yp + 35.56]))
    hi = 12.7 + 35.56 + 10.16
    xir = r4(xi + w)
    i_pins = {"BUS_IN": (xi, yp, 180), "BUS_OUT": (xir, yp, 0), "V3V3": (xi + 38.1, y0, 90),
              "GND": (xi + 25.4, y0 + hi, 270)}
    i_pins.update({k: (xir, v, 0) for k, v in i_rows.items()})
    set_sheet(ina, xi, y0, w, hi, i_pins, (xi, y0 - 1.9, "left bottom"), (xi, y0 + hi + 1.9, "left top"))
    yb_t, yb_i = y0 + ht, y0 + hi

    # ---- power path -----------------------------------------------------------------------------------------
    x_bin = r4(xt - 20.32)
    sk.wire((x_bin, yp), (xt, yp))
    sk.hlabel("BUS_IN", x_bin, yp, 180)
    sk.wire((xtr, yp), (xi, yp))
    sk.label(stem + ".BUS_MID", xi - 10.16, yp, 180)  # internal net keeps the instance prefix, from the file name
    sk.wire((xir, yp), (x_e, yp))
    sk.hlabel("BUS_OUT", x_e, yp, 0)
    # the generated VIN power symbols inside the sheet name the same net as the BUS_IN port (ERC multiple_net_names):
    # the port flag alone carries the net into the sheet
    for extra in sk.by_value("VIN"):
        sh.remove_symbol(extra)
    # ---- rails ----------------------------------------------------------------------------------------------
    v33, gnd = sk.by_value("V3V3"), sk.by_value("GND")
    assert len(v33) == 2 and len(gnd) == 2, (v33, gnd)
    # TPS: V3V3 feeds pull-ups only: short wire left from the lower-left pin, symbol up at its left end
    x_v = r4(xt - 12.7)
    sh.place_symbol(v33[0], x_v, r4(yp + 15.24))
    sk.wire((x_v, yp + 15.24), (xt, yp + 15.24))
    # INA: V3V3 powers the IC: top edge
    sh.place_symbol(v33[1], r4(xi + 38.1), r4(y0 - 12.7))
    sk.wire((xi + 38.1, y0 - 12.7), (xi + 38.1, y0))
    # ground: bottom edges
    sh.place_symbol(gnd[0], r4(xt + 25.4), r4(yb_t + 7.62))
    sk.wire((xt + 25.4, yb_t), (xt + 25.4, yb_t + 7.62))
    sh.place_symbol(gnd[1], r4(xi + 25.4), r4(yb_i + 7.62))
    sk.wire((xi + 25.4, yb_i), (xi + 25.4, yb_i + 7.62))

    # ---- interfaces: INA rows straight to the flag column ------------------------------------------------------
    for nm, y in i_rows.items():
        sk.wire((xir, y), (x_e, y))
        sk.hlabel(nm, x_e, y, 0)
    # ---- group boxes with DESIGN VALUES copied from the bench parents (under each symbol, inside its box) ---------
    bw = (xtr + 7.62) - (xt - 7.62) - 2 * GAP  # text width inside the TPS box; INA box is the same width
    yc_t = yb_t + 14.0  # below the GND symbol
    tps_lines = design_values(TPS_BLOCK, bw)
    tps_bot = r4(yc_t + LINE * len(tps_lines) + 2 * GAP)
    yc_i = yb_i + 14.0
    ina_lines = design_values(INA_BLOCK, bw)
    ina_bot = r4(yc_i + LINE * len(ina_lines) + 2 * GAP)
    sk.box(xt - 7.62, y0 - 10.16, xtr + 7.62, tps_bot, TPS_BLOCK)
    sk.text("\n".join(tps_lines), xt - 7.62 + GAP, yc_t)
    sk.text("\n".join(wrap(OPEN_ITEM, bw)), xt - 7.62, tps_bot + 2 * GAP)  # flagged, under the TPS box
    sk.box(xi - 7.62, y0 - 10.16, xir + 7.62, ina_bot, INA_BLOCK)
    sk.text("\n".join(ina_lines), xi - 7.62 + GAP, yc_i)
    # TPS rows: drop in the channel, run under INA (top pin takes the leftmost drop and the lowest row: no crossing)
    r_base = place.snap(ina_bot + 5.08)  # on the 1.27 mm grid; still >= 4.4 mm below the INA box
    order = ["FAULT_N", "PGOOD_N", "EN"]
    for k, nm in enumerate(order):
        x_d = r4(xtr + 12.7 + 5.08 * k)
        y_r = r4(r_base + 5.08 * (len(order) - 1 - k))
        sk.wire((xtr, t_rows[nm]), (x_d, t_rows[nm]), (x_d, y_r), (x_e, y_r))
        sk.hlabel(nm, x_e, y_r, 0)
    # ---- NOTES box above the TPS box: fixed text, no instance numbers --------------------------------------------
    notes = wrap(STR_NOTES, bw)
    nb_bot = r4(y0 - 10.16 - 5.08)
    nb_top = r4(nb_bot - (5.0 + LINE * len(notes) + GAP))  # 5.0: title band above the text
    sk.box(xt - 7.62, nb_top, xtr + 7.62, nb_bot, "NOTES")
    sk.text("\n".join(notes), xt - 7.62 + GAP, nb_top + 5.0)
    canon.save(sh)
    return stem


# ------------------------------------------------------------------------------------------------------------------
# Root sheet
# ------------------------------------------------------------------------------------------------------------------
def root_sheet(path):
    sk = Sk(path)
    sh = sk.sh
    sk.clear()
    title_block(sh, "FourStringSwitchMonitor",
                "Four switched, monitored strings from one VIN; 3.3 V and SPI from the host header")
    sheets = sheets_by_name(sh)
    names = sorted(sheets)
    assert len(names) == N_STRINGS, names

    xs, w = 101.6, 50.8
    y_first, pitch = 38.1, 55.88
    x_vb = r4(xs - 12.7)  # VIN bus
    x_lab = r4(xs + w + 15.24)
    x_jo = 215.9  # output jack pin column
    right_names = ["ALERT_N", "FAULT_N", "PGOOD_N", "EN", "SPI.CS", "SPI.CLK", "SPI.MOSI", "SPI.MISO"]
    rows = [7.62 + 5.08 + 3.81 * k for k in range(len(right_names))]  # offsets from the top of the symbol
    h = r4(rows[-1] + 3.81 + 1.27)
    spi_net = {"SPI.CLK": "SPI_CLK", "SPI.MOSI": "SPI_MOSI", "SPI.MISO": "SPI_MISO"}

    def net(nm, i):
        return spi_net.get(nm) or ("CS%d" % i if nm == "SPI.CS" else "%s%d" % (nm, i))

    jref = {}  # connector Zener name -> reference
    for s in sh.symbols():
        if sh.lib_symbol(s.lib_id).get("power") is None:
            path_prop = [p for p in s.node.nodes("property") if p.args()[0] == "Path"][0]
            jref[path_prop.args()[1].split(".")[0]] = s.ref
    gnd_syms, vin_syms, v33_syms = sk.by_value("GND"), sk.by_value("VIN"), sk.by_value("V3V3")
    gi = iter(gnd_syms)

    def gnd_at(x, y):
        ref = next(gi)
        sh.place_symbol(ref, r4(x), r4(y))

    yps = []
    for i, nm in enumerate(names, 1):
        y0 = r4(y_first + (i - 1) * pitch)
        yp = r4(y0 + 7.62)
        yps.append(yp)
        pins = {"BUS_IN": (xs, yp, 180), "BUS_OUT": (xs + w, yp, 0)}
        pins.update({n: (xs + w, y0 + off, 0) for n, off in zip(right_names, rows)})
        set_sheet(sheets[nm], xs, y0, w, h, pins, (xs, y0 - 1.9, "left bottom"), (xs, y0 + h + 1.9, "left top"))
        sk.wire((x_vb, yp), (xs, yp))
        for n, off in zip(right_names, rows):
            sk.wire((xs + w, y0 + off), (x_lab, y0 + off))
            sk.label(net(n, i), x_lab, y0 + off, 180)
        # output jack and its ground jack, one pair per string
        jo, jg = jref["J_OUT%d" % i], jref["J_GND%d" % i]
        sk.put(jo, "1", x_jo, yp, 0)
        sk.wire((xs + w, yp), (x_jo, yp))
        sk.label("VOUT%d" % i, x_jo - 25.4, yp, 180)
        yg = r4(yp + 17.78)
        sk.put(jg, "1", x_jo, yg, 0)
        sk.wire((x_jo, yg), (x_jo - 5.08, yg), (x_jo - 5.08, yg + 5.08))
        gnd_at(x_jo - 5.08, yg + 5.08)
        for ref, y, side in ((jo, yp, -1), (jg, yg, 1)):
            sk.field(ref, "Reference", x_jo + 3.81, y - 3.2, "left")
            sk.field(ref, "Value", x_jo + 3.81, y + 3.2, "left")
        sk.box(x_jo - 10.16, yp - 7.62, x_jo + 3.81 + tw("2.54mm 1 x 1 THT Vertical Male") + 3.81, yg + 12.7,
               "OUTPUT %d" % i)
    # ---- VIN bus and input jacks ---------------------------------------------------------------------------
    x_ji = 63.5  # input jack pin column (pins face right)
    y_vin = r4(yps[0] - 15.24)
    jv, jgi = jref["J_VIN"], jref["J_GND_IN"]
    sk.put(jv, "1", x_ji, y_vin, 180)
    sk.wire((x_ji, y_vin), (x_vb, y_vin))
    sk.wire((x_vb, y_vin), (x_vb, yps[-1]))
    sk.wire((x_vb, y_vin), (x_vb, y_vin - 7.62))
    sh.place_symbol(vin_syms[0], x_vb, r4(y_vin - 7.62))
    for extra in vin_syms[1:]:
        sh.remove_symbol(extra)
    sk.junction(x_vb, y_vin)
    for yp in yps[:-1]:
        sk.junction(x_vb, yp)
    y_gi = r4(y_vin + 20.32)
    sk.put(jgi, "1", x_ji, y_gi, 180)
    sk.wire((x_ji, y_gi), (x_ji + 5.08, y_gi), (x_ji + 5.08, y_gi + 5.08))
    gnd_at(x_ji + 5.08, y_gi + 5.08)
    for ref, y in ((jv, y_vin), (jgi, y_gi)):
        sk.field(ref, "Reference", x_ji - 3.81, y - 3.2, "left")  # justify is mirrored on a 180-degree part
        sk.field(ref, "Value", x_ji - 3.81, y + 3.2, "left")
    wv = tw("2.54mm 1 x 1 THT Vertical Male")
    sk.box(x_ji - 3.81 - wv - 3.81, y_vin - 7.62, x_ji + 10.16, y_gi + 12.7, "INPUT")
    # NOTES under the INPUT box, left of the VIN bus: fixed text, the only numbers are the spec's 28 V
    nx1, nx2 = r4(x_ji - 3.81 - wv - 3.81), r4(x_vb - 2.54)
    notes = wrap(ROOT_NOTES, nx2 - nx1 - 2 * GAP)
    ny1 = r4(y_gi + 12.7 + 5.08)
    sk.box(nx1, ny1, nx2, r4(ny1 + 5.0 + LINE * len(notes) + GAP), "NOTES")
    sk.text("\n".join(notes), nx1 + GAP, ny1 + 5.0)
    # ---- host header ---------------------------------------------------------------------------------------
    jh = jref["J_HOST"]
    x_hp = 330.2  # header pin column (pins face left)
    y_h1 = 104.14
    sk.put(jh, "1", x_hp, y_h1, 0)
    pts = sh.pin_points(jh)
    host_nets = ["V3V3", "GND", "SPI_CLK", "SPI_MOSI", "SPI_MISO"] + ["CS%d" % i for i in range(1, 5)] + \
        ["%s%d" % (n, i) for n in ("EN", "FAULT_N", "PGOOD_N", "ALERT_N") for i in range(1, 5)]
    assert len(host_nets) == 25
    x_far = r4(x_hp - 38.1)
    for k, nm in enumerate(host_nets, 1):
        px, py = pts[str(k)]
        if k == 1:
            sk.wire((px, py), (x_far, py))
            sh.place_symbol(v33_syms[0], x_far, py)
            continue
        if k == 2:
            sk.wire((px, py), (x_far, py))
            gnd_at(x_far, py)
            continue
        length = 25.4 if k % 2 else 12.7  # stagger: neighbouring labels never share a column
        sk.wire((px, py), (px - length, py))
        sk.label(nm, px - length, py, 0)
    sk.field(jh, "Reference", x_hp + 3.81, y_h1 - 8.0, "left")
    sk.field(jh, "Value", x_hp + 3.81, y_h1 - 5.0, "left")
    sk.box(x_hp - 5.08 + 2.54, y_h1 - 13.97, x_hp + 3.81 + tw("2.54mm 25 x 1 THT Vertical Male") + 3.81,
           y_h1 + 2.54 * 24 + 5.08, "HOST")
    canon.save(sh)


if __name__ == "__main__":
    eda = HERE / "eda"
    if "--eda" in sys.argv:
        eda = Path(sys.argv[sys.argv.index("--eda") + 1])
    for i in range(1, N_STRINGS + 1):
        string_sheet(str(eda / ("STR%d.kicad_sch" % i)))
    root_sheet(str(eda / "FourStringSwitchMonitor.kicad_sch"))
    print("arranged root and %d string sheets" % N_STRINGS)
