"""DataHUB Setup's icon, drawn in AMPM Viewer's icon style.

python apps/datahub_setup/icon/make_icon.py

writes datahub-setup.svg (the drawing, used from 48 px up), datahub-setup-32.svg
and datahub-setup-16.svg (the same icon on a 32 and a 16 px grid, every edge on
a pixel, so the small sizes stay sharp) next to this script, and packs them into
src/datahub_setup/assets/datahub-setup.ico (16, 32, 48, 64, 128, 256 px, as the
viewer's). Needs only PyQt6.

The icon: AMPM Viewer's icon set up. From the viewer's icon
(apps/ampm_viewer/src/ampm_viewer/assets/ampm.icns): the navy tile, its teal
slabs (76 px apart, a 28 px lip sticking out left, a slanted right side,
darker going down), the blue and yellow scan path, and the white glow where the
beam lands; the beam itself swapped for a gear in its white. Colours sampled
from that file.
"""
import math
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ICO = HERE.parent / "src" / "datahub_setup" / "assets" / "datahub-setup.ico"

BG = "#0f142a"
# (lip, front, side) per slab, top to bottom, as in the viewer icon
SLABS = [("#37c3d2", "#19a5b4", "#0591a0"),
         ("#28b2c3", "#0a94a5", "#008091"),
         ("#1ea0b4", "#12899c", "#006e82"),
         ("#148ca5", "#006e87", "#005a73"),
         ("#0f7891", "#005a73", "#00465f")]
YELLOW, BLUE, DASH = "#ffd43b", "#4b8bbe", "#e6f4fa"
WHITE = "#f2fbff"    # the beam's white
BEAM_CORE, BEAM_GLOW = "#c8f5ff", "#78d2ff"
PITCH, LIP, FRONT, D = 76, 28, 56, 28


def tile() -> str:
    return f'<rect width="1024" height="1024" rx="180" fill="{BG}"/>'


def slab(i: int, x0: float, x1: float, y0: float, colours=None,
         LIP=LIP, FRONT=FRONT, D=D) -> str:
    lip, front, side = colours or SLABS[i]
    return (f'<polygon points="{x0 - D},{y0} {x1},{y0} {x1},{y0 + LIP} {x0},{y0 + LIP}" fill="{opaque(lip, 0.9)}"/>'
            f'<rect x="{x0}" y="{y0 + LIP}" width="{x1 - x0}" height="{FRONT}" fill="{opaque(front, 0.9)}"/>'
            f'<polygon points="{x1},{y0} {x1 + D},{y0 + D} {x1 + D},{y0 + LIP + FRONT} {x1},{y0 + LIP + FRONT - D}" '
            f'fill="{opaque(side, 0.82)}"/>')


def opaque(colour: str, alpha: float) -> str:
    """The viewer's icon draws its slabs 0.9 (sides 0.82) opaque with nothing
    behind them, and its beam almost clear, so it changes with what it sits
    on (on a dark taskbar the beam turns grey). This icon is opaque, in the
    colours the viewer's icon shows on white."""
    c = [int(colour[k:k + 2], 16) for k in (1, 3, 5)]
    return "#" + "".join(f"{round(v * alpha + 255 * (1 - alpha)):02x}" for v in c)


def wave(xa, xb, yc, amp=16, period=128.0) -> str:
    """The scan path: two strands, blue under yellow, white dashes behind."""
    def path(phase):
        pts = []
        steps = int((xb - xa) / 4)
        for k in range(steps + 1):
            x = xa + (xb - xa) * k / steps
            pts.append(f"{x:.1f},{yc + amp * math.sin(2 * math.pi * (x - xa) / period + phase):.1f}")
        return "M" + " L".join(pts)
    parts = []
    strands = ((BLUE, path(math.pi)), (YELLOW, path(0.0)))
    for _colour, d in strands:                  # the white dashes under both strands
        parts.append(f'<path d="{d}" fill="none" stroke="{DASH}" stroke-width="24" '
                     f'stroke-dasharray="11 7" stroke-linecap="butt"/>')
    for colour, d in strands:
        parts.append(f'<path d="{d}" fill="none" stroke="{colour}" stroke-width="10" stroke-linecap="round"/>')
    end = xb
    parts.append(f'<circle cx="{end}" cy="{yc + amp * math.sin(2 * math.pi * (end - xa) / period)}" r="10" fill="{YELLOW}"/>')
    parts.append(f'<circle cx="{end}" cy="{yc + amp * math.sin(2 * math.pi * (end - xa) / period + math.pi)}" r="10" fill="{BLUE}"/>')
    return "".join(parts)


def glow(cx, cy, rx, ry) -> str:
    """Where the beam lands on the top slab, as in the viewer's icon."""
    return (f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="{WHITE}"/>'
            f'<ellipse cx="{cx}" cy="{cy}" rx="{rx * 0.5}" ry="{ry * 0.5}" fill="{BEAM_CORE}"/>')


def gear(cx, cy, r_out, r_in, teeth=8, hole=60) -> str:
    """A gear in the beam's white, a tooth straight up; a navy hole with a
    cyan centre. Each tooth: half the pitch wide at the root, a third at the
    tip; the root between teeth follows the circle."""
    pitch = 2 * math.pi / teeth
    pts = []
    for t in range(teeth):
        c = -math.pi / 2 + t * pitch
        for da, r in ((-0.25, r_in), (-0.16, r_out), (0.16, r_out), (0.25, r_in),
                      (0.375, r_in)):                       # (0.375: mid root)
            a = c + da * pitch
            pts.append(f"{cx + r * math.cos(a):.1f},{cy + r * math.sin(a):.1f}")
    return (f'<path fill-rule="evenodd" fill="{WHITE}" d="M{" L".join(pts)} Z '
            f'M{cx + hole},{cy} a{hole},{hole} 0 1 0 {-2 * hole},0 a{hole},{hole} 0 1 0 {2 * hole},0 Z"/>'
            f'<circle cx="{cx}" cy="{cy}" r="{hole * 0.5}" fill="{BEAM_CORE}"/>')


def svg(body: str) -> str:
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">{tile()}{body}</svg>\n'


def gear_icon() -> str:
    """1024 px drawing (used from 48 px up): the viewer's slabs and scan path
    as they are, its beam swapped for a gear set down where the beam lands."""
    x0, x1, top = 280, 772, 446                # the viewer's block, 40 px lower
    cx = 532                                    # the viewer's beam axis
    slabs = "".join(slab(i, x0, x1, top + PITCH * i) for i in range(5))
    scan = wave(x0 + 50, x1 - 20, top + 2 * PITCH + LIP + FRONT / 2 - 10)
    return svg(slabs + scan + glow(cx, top + 2, 120, 26) + gear(cx, 270, 168, 128, hole=58))


# The small sizes, pixel by pixel: '#' the gear, 'o' its cyan centre.
GEAR_32 = """\
.....###.....
..##.###.##..
..#########..
.###########.
..###...###..
####.....####
####..o..####
####.....####
..###...###..
.###########.
..#########..
..##.###.##..
.....###.....
"""
GEAR_16 = """\
#.###.#
.#####.
###.###
##.o.##
###.###
.#####.
#.###.#
"""


def pixel_icon(n: int) -> str:
    """The same icon drawn on an n x n pixel grid (n = 16 or 32), every edge
    on a pixel, so it stays sharp at that size."""
    def R(x, y, w, h, fill):
        return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{fill}"/>'

    def mask(text, x0, y0):
        out = ""
        for y, row in enumerate(text.splitlines()):
            for x, c in enumerate(row):
                if c in "#o":
                    out += R(x0 + x, y0 + y, 1, 1, WHITE if c == "#" else BEAM_CORE)
        return out

    body = ""
    if n == 32:
        tops, lip_x, front_x, w, side_x, fronts = (16, 20, 24), 6, 7, 19, 26, (3, 3, 3)
        for i, t in enumerate(tops):
            lip, front, side = SLABS[2 * i]
            body += (R(lip_x, t, side_x - lip_x, 1, opaque(lip, 0.9))
                     + R(front_x, t + 1, w, fronts[i], opaque(front, 0.9))
                     + R(side_x, t, 1, fronts[i] + 1, opaque(side, 0.82)))
        body += R(10, 22, 5, 1, YELLOW) + R(15, 22, 3, 1, BLUE) + R(18, 22, 5, 1, YELLOW)
        body += R(12, 16, 9, 1, WHITE) + R(15, 16, 3, 1, BEAM_CORE)     # where the beam lands
        body += mask(GEAR_32, 10, 3)
        tile_ = f'<rect width="32" height="32" rx="6" fill="{BG}"/>'
    else:
        for i, t in enumerate((8, 11)):
            lip, front, side = SLABS[2 * i]
            body += (R(2, t, 11, 1, opaque(lip, 0.9)) + R(3, t + 1, 10, 2, opaque(front, 0.9))
                     + R(13, t, 1, 3, opaque(side, 0.82)))
        body += R(3, 14, 10, 1, opaque(SLABS[4][1], 0.9)) + R(13, 14, 1, 1, opaque(SLABS[4][2], 0.82))
        body += mask(GEAR_16, 5, 1)
        tile_ = f'<rect width="16" height="16" rx="3" fill="{BG}"/>'
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" '
            f'shape-rendering="crispEdges">{tile_}{body}</svg>\n')


def render(svg_text: str, px: int) -> bytes:
    """``svg_text`` as a ``px`` square PNG, by Qt's SVG renderer."""
    from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, Qt
    from PyQt6.QtGui import QImage, QPainter
    from PyQt6.QtSvg import QSvgRenderer

    img = QImage(px, px, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    painter = QPainter(img)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(svg_text.encode("utf-8"))).render(painter)
    painter.end()
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(data)


def pack_ico(pngs: dict[int, bytes]) -> bytes:
    """A .ico of PNG images (Windows Vista on reads PNG entries at every size)."""
    sizes = sorted(pngs)
    out = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    for px in sizes:
        out += struct.pack("<BBBBHHII", px % 256, px % 256, 0, 0, 1, 32, len(pngs[px]), offset)
        offset += len(pngs[px])
    return out + b"".join(pngs[px] for px in sizes)


def main() -> None:
    from PyQt6.QtGui import QGuiApplication

    app = QGuiApplication(sys.argv[:1])  # noqa: F841 - QImage text and SVG need one
    drawings = {"datahub-setup.svg": gear_icon(), "datahub-setup-32.svg": pixel_icon(32),
                "datahub-setup-16.svg": pixel_icon(16)}
    for name, text in drawings.items():
        (HERE / name).write_text(text, encoding="utf-8")
    pngs = {16: render(drawings["datahub-setup-16.svg"], 16),
            32: render(drawings["datahub-setup-32.svg"], 32)}
    for px in (48, 64, 128, 256):
        pngs[px] = render(drawings["datahub-setup.svg"], px)
    ICO.write_bytes(pack_ico(pngs))
    print(f"wrote {', '.join(drawings)} and {ICO.name} ({', '.join(map(str, sorted(pngs)))} px)")


if __name__ == "__main__":
    main()
