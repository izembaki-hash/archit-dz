"""Architectural & Structural CAD Renderer (AutoCAD DXF + Print-grade SVG/PNG).

Generates:
- Layered AutoCAD .dxf (all floors side-by-side)
- Per-floor architectural plans (.svg + .png) with semantic SVG layer gids
- Per-floor structural framing plans (plan_coffrage)
- Site plan (plan_de_masse)
- Cross-section (coupe_aa)
- Front elevation (facade_principale)
"""

from __future__ import annotations

import math
import textwrap
from dataclasses import dataclass
from pathlib import Path

import ezdxf
from ezdxf.enums import TextEntityAlignment
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Arc, Circle, Polygon as MplPolygon, Rectangle
from matplotlib.lines import Line2D

from .geometry_utils import FloorGeometry, WallSegment, extract_floor_geometry, split_wall_by_openings
from .schemas import DoorSpec, FloorSpec, ProjectSpec, RoomSpec, StairSpec, WindowSpec
from .validator import ValidationReport


ZONE_FILL_COLORS: dict[str, str] = {
    "jour": "#FFF8E7",         # Warm cream for reception / living
    "nuit": "#EEF4FB",         # Calm soft blue for bedrooms
    "service": "#F0F7F1",      # Soft sage for kitchen / wet areas
    "circulation": "#F5F5F5",  # Neutral light gray
    "exterieur": "#F7FAF2",    # Courtyard / terrace tint
    "commerce": "#FDF2EC",     # Commercial space tint
}


@dataclass
class RenderedDrawings:
    dxf_path: Path
    floor_svgs: dict[int, Path]
    floor_pngs: dict[int, Path]
    coffrage_svgs: dict[int, Path]
    coffrage_pngs: dict[int, Path]
    plan_masse_svg: Path
    plan_masse_png: Path
    coupe_svg: Path
    coupe_png: Path
    facade_svg: Path
    facade_png: Path
    tank_detail_svg: Path | None = None
    tank_detail_png: Path | None = None
    forage_detail_svg: Path | None = None
    forage_detail_png: Path | None = None


def _floor_bounds(project: ProjectSpec, floor: FloorSpec) -> tuple[float, float, float, float]:
    """Bounding box (x0, y0, x1, y1) of the built volume of a floor (excl. open courtyards)."""
    xs: list[float] = []
    ys: list[float] = []
    x2s: list[float] = []
    y2s: list[float] = []
    for r in floor.rooms:
        if r.room_type in ("cour_houch", "puits_lumiere", "terrasse"):
            continue
        xs.append(r.x)
        ys.append(r.y)
        x2s.append(r.x2)
        y2s.append(r.y2)
    xs.extend(project.grid.axes_x)
    x2s.extend(project.grid.axes_x)
    ys.extend(project.grid.axes_y)
    y2s.extend(project.grid.axes_y)
    if not xs:
        return (0.0, 0.0, 10.0, 10.0)
    return (min(xs), min(ys), max(x2s), max(y2s))


def _project_bounds(project: ProjectSpec, include_balcony: bool = False) -> tuple[float, float, float, float]:
    """Bounding box of all above-ground floors (used by section, elevation and DXF)."""
    xs, ys, x2s, y2s = [], [], [], []
    for fl in project.floors:
        for r in fl.rooms:
            if r.room_type in ("cour_houch", "puits_lumiere", "terrasse"):
                continue
            if r.room_type == "balcon" and not include_balcony:
                continue
            xs.append(r.x)
            ys.append(r.y)
            x2s.append(r.x2)
            y2s.append(r.y2)
        for ax in project.grid.axes_x:
            xs.append(ax)
            x2s.append(ax)
        for ay in project.grid.axes_y:
            ys.append(ay)
            y2s.append(ay)
    if not xs:
        return (0.0, 0.0, 10.0, 10.0)
    return (min(xs), min(ys), max(x2s), max(y2s))


def _axis_label_x(idx: int) -> str:
    return chr(ord("A") + idx) if idx < 26 else f"A{idx}"


def _axis_label_y(idx: int) -> str:
    return str(idx + 1)


def _draw_door_matplotlib(ax, d: DoorSpec, gid: str = "layer-openings") -> None:
    w = d.width_m
    if d.kind == "garage":
        # Garage sectional door dashed track + panel bar
        if d.orientation == "H":
            p = Rectangle((d.x - w / 2, d.y - 0.08), w, 0.16, fc="#E2E8F0", ec="#1E293B", lw=1.2, hatch="///", zorder=6)
            p.set_gid(gid)
            ax.add_patch(p)
        else:
            p = Rectangle((d.x - 0.08, d.y - w / 2), 0.16, w, fc="#E2E8F0", ec="#1E293B", lw=1.2, hatch="///", zorder=6)
            p.set_gid(gid)
            ax.add_patch(p)
        return

    if d.swing == "sliding":
        if d.orientation == "H":
            l1 = Line2D([d.x - w / 2, d.x + 0.04], [d.y + 0.03, d.y + 0.03], color="#0F172A", lw=1.4, zorder=6)
            l2 = Line2D([d.x - 0.04, d.x + w / 2], [d.y - 0.03, d.y - 0.03], color="#0F172A", lw=1.4, zorder=6)
        else:
            l1 = Line2D([d.x + 0.03, d.x + 0.03], [d.y - w / 2, d.y + 0.04], color="#0F172A", lw=1.4, zorder=6)
            l2 = Line2D([d.x - 0.03, d.x - 0.03], [d.y - 0.04, d.y + w / 2], color="#0F172A", lw=1.4, zorder=6)
        l1.set_gid(gid)
        l2.set_gid(gid)
        ax.add_line(l1)
        ax.add_line(l2)
        return

    # Single hinged door with 90-degree arc
    if d.orientation == "H":
        hinge_x = d.x - w / 2 if "W" in d.swing else d.x + w / 2
        hinge_y = d.y
        dir_y = 1.0 if "N" in d.swing else -1.0
        dir_x = 1.0 if "W" in d.swing else -1.0
        leaf = Line2D([hinge_x, hinge_x], [hinge_y, hinge_y + dir_y * w], color="#0F172A", lw=1.3, zorder=6)
        leaf.set_gid(gid)
        ax.add_line(leaf)
        if dir_x > 0 and dir_y > 0:
            t1, t2 = 0, 90
        elif dir_x < 0 and dir_y > 0:
            t1, t2 = 90, 180
        elif dir_x < 0 and dir_y < 0:
            t1, t2 = 180, 270
        else:
            t1, t2 = 270, 360
        arc = Arc((hinge_x, hinge_y), 2 * w, 2 * w, angle=0, theta1=t1, theta2=t2, color="#64748B", lw=0.8, ls="--", zorder=5)
        arc.set_gid(gid)
        ax.add_patch(arc)
    else:
        hinge_x = d.x
        hinge_y = d.y - w / 2 if "S" in d.swing else d.y + w / 2
        dir_x = 1.0 if "E" in d.swing else -1.0
        dir_y = 1.0 if "S" in d.swing else -1.0
        leaf = Line2D([hinge_x, hinge_x + dir_x * w], [hinge_y, hinge_y], color="#0F172A", lw=1.3, zorder=6)
        leaf.set_gid(gid)
        ax.add_line(leaf)
        if dir_x > 0 and dir_y > 0:
            t1, t2 = 0, 90
        elif dir_x < 0 and dir_y > 0:
            t1, t2 = 90, 180
        elif dir_x < 0 and dir_y < 0:
            t1, t2 = 180, 270
        else:
            t1, t2 = 270, 360
        arc = Arc((hinge_x, hinge_y), 2 * w, 2 * w, angle=0, theta1=t1, theta2=t2, color="#64748B", lw=0.8, ls="--", zorder=5)
        arc.set_gid(gid)
        ax.add_patch(arc)


def _draw_window_matplotlib(ax, win: WindowSpec, wall_t: float = 0.30, gid: str = "layer-openings") -> None:
    w = win.width_m
    ht = wall_t / 2.0
    if win.orientation == "H":
        bg = Rectangle((win.x - w / 2, win.y - ht), w, wall_t, fc="#FFFFFF", ec="#334155", lw=0.8, zorder=5)
        bg.set_gid(gid)
        ax.add_patch(bg)
        for dy in (-0.03, 0.03):
            ln = Line2D([win.x - w / 2, win.x + w / 2], [win.y + dy, win.y + dy], color="#0284C7", lw=1.0, zorder=6)
            ln.set_gid(gid)
            ax.add_line(ln)
    else:
        bg = Rectangle((win.x - ht, win.y - w / 2), wall_t, w, fc="#FFFFFF", ec="#334155", lw=0.8, zorder=5)
        bg.set_gid(gid)
        ax.add_patch(bg)
        for dx in (-0.03, 0.03):
            ln = Line2D([win.x + dx, win.x + dx], [win.y - w / 2, win.y + w / 2], color="#0284C7", lw=1.0, zorder=6)
            ln.set_gid(gid)
            ax.add_line(ln)


def _draw_stair_matplotlib(ax, st: StairSpec, gid: str = "layer-stairs") -> None:
    bg = Rectangle((st.x, st.y), st.w, st.h, fc="#F8FAFC", ec="#334155", lw=1.0, zorder=3)
    bg.set_gid(gid)
    ax.add_patch(bg)
    if st.kind == "deux_volees":
        # Split into 2 flights along longest dimension with clean central stairwell void
        if st.w >= st.h:
            half_steps = max(3, st.num_steps // 2)
            landing = min(max(0.95, st.flight_width_m), st.w * 0.32)
            flight_len = max(0.8, st.w - landing)
            dx = flight_len / half_steps
            mid_y = st.y + st.h / 2.0
            gap = min(0.14, max(0.05, (st.h - 2.0 * min(st.flight_width_m, st.h * 0.45)) * 0.5))
            # Central void / stringer lines
            for yy in (mid_y - gap, mid_y + gap):
                div = Line2D([st.x, st.x + flight_len], [yy, yy], color="#334155", lw=1.0, zorder=4)
                div.set_gid(gid)
                ax.add_line(div)
            # Landing edge
            land_ln = Line2D([st.x + flight_len, st.x + flight_len], [st.y, st.y + st.h], color="#334155", lw=0.9, zorder=4)
            land_ln.set_gid(gid)
            ax.add_line(land_ln)
            for i in range(1, half_steps):
                tx = st.x + i * dx
                l1 = Line2D([tx, tx], [st.y, mid_y - gap], color="#64748B", lw=0.7, zorder=4)
                l2 = Line2D([tx, tx], [mid_y + gap, st.y + st.h], color="#64748B", lw=0.7, zorder=4)
                l1.set_gid(gid)
                l2.set_gid(gid)
                ax.add_line(l1)
                ax.add_line(l2)
            # Arrows up/return
            ax.annotate(
                "",
                xy=(st.x + flight_len * 0.85, (st.y + mid_y - gap) * 0.5),
                xytext=(st.x + flight_len * 0.15, (st.y + mid_y - gap) * 0.5),
                arrowprops=dict(arrowstyle="->", color="#0F172A", lw=1.1),
                zorder=5,
            )
            ax.annotate(
                "",
                xy=(st.x + flight_len * 0.15, (mid_y + gap + st.y + st.h) * 0.5),
                xytext=(st.x + flight_len * 0.85, (mid_y + gap + st.y + st.h) * 0.5),
                arrowprops=dict(arrowstyle="->", color="#0F172A", lw=1.1),
                zorder=5,
            )
        else:
            half_steps = max(3, st.num_steps // 2)
            landing = min(max(0.95, st.flight_width_m), st.h * 0.32)
            flight_len = max(0.8, st.h - landing)
            dy = flight_len / half_steps
            mid_x = st.x + st.w / 2.0
            gap = min(0.14, max(0.05, (st.w - 2.0 * min(st.flight_width_m, st.w * 0.45)) * 0.5))
            for xx in (mid_x - gap, mid_x + gap):
                div = Line2D([xx, xx], [st.y, st.y + flight_len], color="#334155", lw=1.0, zorder=4)
                div.set_gid(gid)
                ax.add_line(div)
            land_ln = Line2D([st.x, st.x + st.w], [st.y + flight_len, st.y + flight_len], color="#334155", lw=0.9, zorder=4)
            land_ln.set_gid(gid)
            ax.add_line(land_ln)
            for i in range(1, half_steps):
                ty = st.y + i * dy
                l1 = Line2D([st.x, mid_x - gap], [ty, ty], color="#64748B", lw=0.7, zorder=4)
                l2 = Line2D([mid_x + gap, st.x + st.w], [ty, ty], color="#64748B", lw=0.7, zorder=4)
                l1.set_gid(gid)
                l2.set_gid(gid)
                ax.add_line(l1)
                ax.add_line(l2)
            ax.annotate(
                "",
                xy=((st.x + mid_x - gap) * 0.5, st.y + flight_len * 0.85),
                xytext=((st.x + mid_x - gap) * 0.5, st.y + flight_len * 0.15),
                arrowprops=dict(arrowstyle="->", color="#0F172A", lw=1.1),
                zorder=5,
            )
            ax.annotate(
                "",
                xy=((mid_x + gap + st.x + st.w) * 0.5, st.y + flight_len * 0.15),
                xytext=((mid_x + gap + st.x + st.w) * 0.5, st.y + flight_len * 0.85),
                arrowprops=dict(arrowstyle="->", color="#0F172A", lw=1.1),
                zorder=5,
            )
    else:
        n = st.num_steps
        if st.w >= st.h:
            dx = st.w / n
            for i in range(1, n):
                l1 = Line2D([st.x + i * dx, st.x + i * dx], [st.y, st.y + st.h], color="#64748B", lw=0.7, zorder=4)
                l1.set_gid(gid)
                ax.add_line(l1)
        else:
            dy = st.h / n
            for i in range(1, n):
                l1 = Line2D([st.x, st.x + st.w], [st.y + i * dy, st.y + i * dy], color="#64748B", lw=0.7, zorder=4)
                l1.set_gid(gid)
                ax.add_line(l1)


def _draw_room_furniture(ax, r: RoomSpec, gid: str = "layer-furniture") -> None:
    """Draw clean, scale-aware architectural furniture symbols inside rooms."""
    pad = 0.28
    ix, iy = r.x + pad, r.y + pad
    iw, ih = max(0.5, r.w - 2 * pad), max(0.5, r.h - 2 * pad)
    style = dict(fc="#FFFFFF", ec="#94A3B8", lw=0.75, zorder=2)

    if r.room_type in ("chambre", "suite_parentale"):
        # Double bed (1.60 x 2.00) or single bed depending on width
        bw = min(1.55, iw * 0.55)
        bh = min(1.95, ih * 0.65)
        bx = r.x + r.w * 0.5 - bw / 2
        by = r.y + r.h - 0.22 - bh
        bed = Rectangle((bx, by), bw, bh, **style)
        bed.set_gid(gid)
        ax.add_patch(bed)
        # Pillows
        pw = bw * 0.38
        for px in (bx + 0.08, bx + bw - pw - 0.08):
            pil = Rectangle((px, by + bh - 0.36), pw, 0.28, fc="#E2E8F0", ec="#94A3B8", lw=0.6, zorder=2)
            pil.set_gid(gid)
            ax.add_patch(pil)

    elif r.room_type in ("sejour", "salon_hotes"):
        # L-sofa + coffee table
        sw = min(2.40, iw * 0.70)
        sd = 0.80
        sx = ix + 0.1
        sy = iy + 0.1
        sofa1 = Rectangle((sx, sy), sw, sd, **style)
        sofa1.set_gid(gid)
        ax.add_patch(sofa1)
        table = Rectangle((sx + sw * 0.25, sy + sd + 0.28), min(1.1, sw * 0.55), 0.55, **style)
        table.set_gid(gid)
        ax.add_patch(table)

    elif r.room_type == "cuisine":
        # Counter strip along north/top wall with sink & stove circles
        depth = 0.60
        cnt = Rectangle((r.x + 0.18, r.y + r.h - 0.18 - depth), r.w - 0.36, depth, **style)
        cnt.set_gid(gid)
        ax.add_patch(cnt)
        sink = Rectangle((r.x + 0.35, r.y + r.h - 0.18 - depth + 0.08), 0.65, 0.42, fc="#E0F2FE", ec="#64748B", lw=0.6, zorder=2)
        sink.set_gid(gid)
        ax.add_patch(sink)
        # 4 burner dots
        cx0 = r.x + r.w - 0.65
        cy0 = r.y + r.h - 0.18 - depth / 2
        if cx0 > r.x + 1.2:
            for dx in (-0.12, 0.12):
                for dy in (-0.12, 0.12):
                    c = Circle((cx0 + dx, cy0 + dy), 0.07, fc="#CBD5E1", ec="#64748B", lw=0.6, zorder=2)
                    c.set_gid(gid)
                    ax.add_patch(c)

    elif r.room_type == "sdb":
        # Bathtub or shower tray + basin
        tub_w = min(1.55, iw)
        tub = Rectangle((r.x + 0.16, r.y + r.h - 0.16 - 0.72), tub_w, 0.72, fc="#E0F2FE", ec="#94A3B8", lw=0.75, zorder=2)
        tub.set_gid(gid)
        ax.add_patch(tub)
        basin = Circle((r.x + r.w - 0.40, r.y + 0.40), 0.20, fc="#E0F2FE", ec="#94A3B8", lw=0.7, zorder=2)
        basin.set_gid(gid)
        ax.add_patch(basin)

    elif r.room_type == "wc":
        wc_bowl = Circle((r.x + r.w * 0.5, r.y + r.h * 0.70), 0.18, fc="#FFFFFF", ec="#94A3B8", lw=0.75, zorder=2)
        wc_tank = Rectangle((r.x + r.w * 0.5 - 0.18, r.y + r.h * 0.85), 0.36, 0.12, **style)
        wc_bowl.set_gid(gid)
        wc_tank.set_gid(gid)
        ax.add_patch(wc_bowl)
        ax.add_patch(wc_tank)

    elif r.room_type == "garage":
        # Car footprint outline
        cw = min(1.85, iw * 0.72)
        cl = min(4.30, ih * 0.78)
        cx = r.x + (r.w - cw) / 2
        cy = r.y + (r.h - cl) / 2
        car = Rectangle((cx, cy), cw, cl, fc="none", ec="#94A3B8", lw=0.9, ls="--", zorder=2)
        car.set_gid(gid)
        ax.add_patch(car)


def _draw_dim_line(
    ax,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    text: str,
    offset: float = 0.0,
    gid: str = "layer-cotation",
    color: str = "#475569",
    fontsize: float = 7.0,
) -> None:
    """Draw architectural dimension line with 45-deg tick marks and centered measurement."""
    if abs(y1 - y2) < 1e-6:  # Horizontal
        yy = y1 + offset
        ln = Line2D([x1, x2], [yy, yy], color=color, lw=0.75, zorder=7)
        ln.set_gid(gid)
        ax.add_line(ln)
        for tx in (x1, x2):
            ext = Line2D([tx, tx], [y1, yy + (0.12 if offset >= 0 else -0.12)], color="#CBD5E1", lw=0.5, zorder=6)
            tick = Line2D([tx - 0.08, tx + 0.08], [yy - 0.08, yy + 0.08], color=color, lw=1.0, zorder=7)
            ext.set_gid(gid)
            tick.set_gid(gid)
            ax.add_line(ext)
            ax.add_line(tick)
        t = ax.text(
            (x1 + x2) / 2.0,
            yy + (0.12 if offset >= 0 else -0.22),
            text,
            ha="center",
            va="bottom" if offset >= 0 else "top",
            fontsize=fontsize,
            color=color,
            zorder=8,
        )
        t.set_gid(gid)
    else:  # Vertical
        xx = x1 + offset
        ln = Line2D([xx, xx], [y1, y2], color=color, lw=0.75, zorder=7)
        ln.set_gid(gid)
        ax.add_line(ln)
        for ty in (y1, y2):
            ext = Line2D([x1, xx + (0.12 if offset >= 0 else -0.12)], [ty, ty], color="#CBD5E1", lw=0.5, zorder=6)
            tick = Line2D([xx - 0.08, xx + 0.08], [ty - 0.08, ty + 0.08], color=color, lw=1.0, zorder=7)
            ext.set_gid(gid)
            tick.set_gid(gid)
            ax.add_line(ext)
            ax.add_line(tick)
        t = ax.text(
            xx + (0.14 if offset >= 0 else -0.14),
            (y1 + y2) / 2.0,
            text,
            ha="left" if offset >= 0 else "right",
            va="center",
            rotation=90,
            fontsize=fontsize,
            color=color,
            zorder=8,
        )
        t.set_gid(gid)


def _draw_north_arrow(ax, x: float, y: float, angle_deg: float = 0.0) -> None:
    rad = math.radians(angle_deg)
    dx = math.sin(rad) * 0.65
    dy = math.cos(rad) * 0.65
    c = Circle((x, y), 0.72, fc="#FFFFFF", ec="#0F172A", lw=1.0, zorder=8)
    c.set_gid("layer-cartouche")
    ax.add_patch(c)
    ax.annotate("", xy=(x + dx, y + dy), xytext=(x - dx * 0.5, y - dy * 0.5),
                arrowprops=dict(arrowstyle="-|>", color="#0F172A", lw=1.6), zorder=9)
    t = ax.text(x + dx * 1.3, y + dy * 1.3, "N", ha="center", va="center", fontsize=8.5, fontweight="bold", color="#0F172A", zorder=9)
    t.set_gid("layer-cartouche")


def _draw_level_marker(ax, x: float, y: float, text: str, gid: str = "layer-labels") -> None:
    """Draw standard architectural level target (circle with diagonal/quadrant fill + elevation)."""
    from matplotlib.patches import Wedge
    r = 0.22
    c = Circle((x, y), r, fc="#FFFFFF", ec="#0F172A", lw=0.8, zorder=7)
    w1 = Wedge((x, y), r, 0, 90, fc="#0F172A", ec="none", zorder=7)
    w2 = Wedge((x, y), r, 180, 270, fc="#0F172A", ec="none", zorder=7)
    for p in (c, w1, w2):
        p.set_gid(gid)
        ax.add_patch(p)
    t = ax.text(x + 0.30, y, text, ha="left", va="center", fontsize=6.2, fontweight="bold", color="#0F172A",
                bbox=dict(fc="#FFFFFF", ec="none", alpha=0.8, pad=0.08), zorder=8)
    t.set_gid(gid)


def _draw_cartouche(ax, project: ProjectSpec, report: ValidationReport, title: str, x_left: float, y_bottom: float, width: float) -> float:
    """Draw authentic Algerian CNOA architectural title block below the plan.

    The box height is sized in physical inches (relative to the current x-limits) so text never
    overflows on large-scale drawings such as the site plan. Returns the bottom y of the box.
    """
    left_full = f"{project.meta.project_name} ({project.meta.project_code})"
    right_full = f"{title} [1/100]"
    wrap_left = len(left_full) > 44
    wrap_right = len(right_full) > 38
    two_lines = wrap_left or wrap_right

    fig = ax.figure
    x_lim = ax.get_xlim()
    du_per_in = abs(x_lim[1] - x_lim[0]) / max(1e-6, fig.get_figwidth() * 0.88)
    top_in, bot_in = (0.60, 0.30) if two_lines else (0.40, 0.26)
    top_h = top_in * du_per_in
    bot_h = bot_in * du_per_in
    h_box = top_h + bot_h
    y0 = y_bottom - h_box - 1.95

    box = Rectangle((x_left, y0), width, h_box, fc="#F8FAFC", ec="#0F172A", lw=1.2, zorder=8)
    box.set_gid("layer-cartouche")
    ax.add_patch(box)

    mid_x = x_left + width * 0.54
    mid_y = y0 + bot_h
    l_v = Line2D([mid_x, mid_x], [y0, y0 + h_box], color="#334155", lw=0.9, zorder=9)
    l_h = Line2D([x_left, x_left + width], [mid_y, mid_y], color="#CBD5E1", lw=0.7, zorder=9)
    l_v.set_gid("layer-cartouche")
    l_h.set_gid("layer-cartouche")
    ax.add_line(l_v)
    ax.add_line(l_h)

    left_txt = left_full
    right_txt = right_full
    if two_lines:
        fs_t1 = 5.0 if wrap_left else (5.8 if len(left_full) > 34 else 6.2)
        fs_t3 = 5.1 if wrap_right else 5.9
        if wrap_left:
            left_txt = f"{project.meta.project_name}\n({project.meta.project_code})"
        if wrap_right:
            right_txt = f"{title}\n[1/100]"
    else:
        fs_t1 = 6.2 if len(left_full) <= 34 else 5.7
        fs_t3 = 6.0 if len(right_full) <= 30 else 5.5

    pad_x = 0.14 * du_per_in
    top_y = y0 + bot_h + top_h * 0.5
    bot_y = y0 + bot_h * 0.5
    t1 = ax.text(x_left + pad_x, top_y, left_txt, fontsize=fs_t1, fontweight="bold", color="#0F172A", va="center", zorder=9)
    client_display = project.meta.client_name.strip() or "________________________"
    t2 = ax.text(x_left + pad_x, bot_y, f"M.O: {client_display} | {report.wilaya_info['name_fr']} ({project.meta.commune})", fontsize=5.0, color="#334155", va="center", zorder=9)
    t3 = ax.text(mid_x + pad_x, top_y, right_txt, fontsize=fs_t3, fontweight="bold", color="#1E3A8A", va="center", zorder=9)
    t4 = ax.text(mid_x + pad_x, bot_y, f"CES: {report.ces_actual:.2f} | COS: {report.cos_actual:.2f} | SHOB: {report.total_shob_m2:.0f} m² | RPA {report.rpa2024_zone}", fontsize=5.0, color="#334155", va="center", zorder=9)
    for t in (t1, t2, t3, t4):
        t.set_gid("layer-cartouche")
    return y0


def render_floor_plan(
    project: ProjectSpec,
    report: ValidationReport,
    fgeom: FloorGeometry,
    out_svg: Path,
    out_png: Path,
) -> None:
    """Render an individual architectural floor plan to SVG and PNG."""
    floor = fgeom.floor
    pw, pd = project.plot.width_m, project.plot.depth_m
    bx0, by0, bx1, by1 = _floor_bounds(project, floor)
    bw, bh = bx1 - bx0, by1 - by0

    fig, ax = plt.subplots(figsize=(11, 9.5), dpi=180)
    ax.set_aspect("equal")
    ax.axis("off")

    # Building footprint frame (drawing is centred on the built volume, not the full plot)
    plot_rect = Rectangle((bx0, by0), bw, bh, fc="#FFFFFF", ec="#0F172A", lw=1.0, ls="-.", zorder=0)
    plot_rect.set_gid("layer-plot")
    ax.add_patch(plot_rect)
    site_txt = ax.text(
        bx0,
        by1 + 0.58,
        f"Terrain {pw:.2f}×{pd:.2f} m — Implantation X [{bx0:.2f}→{bx1:.2f}] / Y [{by0:.2f}→{by1:.2f}]",
        ha="left",
        va="bottom",
        fontsize=5.6,
        color="#475569",
        bbox=dict(fc="#FFFFFF", ec="none", alpha=0.85, pad=0.12),
        zorder=7,
    )
    site_txt.set_gid("layer-plot")

    # Rooms fills & labels
    for r in floor.rooms:
        fc = ZONE_FILL_COLORS.get(r.zone, "#FFFFFF")
        if r.room_type in ("cour_houch", "puits_lumiere"):
            fc = "#ECFDF5"
        elif r.room_type == "balcon":
            fc = "#FEFCE8"
        rect = Rectangle((r.x, r.y), r.w, r.h, fc=fc, ec="#E2E8F0", lw=0.4, zorder=1)
        rect.set_gid(f"layer-zones-{r.zone}")
        ax.add_patch(rect)

        _draw_room_furniture(ax, r)

        # Label scaled and wrapped to fit inside room width cleanly
        cx, cy = r.x + r.w / 2.0, r.y + r.h / 2.0
        # For stair rooms, shift room label away from the stair footprint / landing badge
        if r.room_type == "cage_escalier":
            st_in_r = [st for st in floor.stairs if st.x >= r.x - 0.2 and st.x + st.w <= r.x2 + 0.2 and st.y >= r.y - 0.2 and st.y + st.h <= r.y2 + 0.2]
            if st_in_r:
                st0 = st_in_r[0]
                if st0.y - r.y >= 1.3:
                    cy = (r.y + st0.y) * 0.5
                elif r.y2 - (st0.y + st0.h) >= 1.3:
                    cy = (st0.y + st0.h + r.y2) * 0.5
                elif st0.w >= st0.h:
                    landing = min(max(0.95, st0.flight_width_m), st0.w * 0.32)
                    cx = r.x + (r.w - landing) * 0.5
        scale_factor = min(1.0, 20.0 / max(bw, bh))
        base_fs = (6.3 if min(r.w, r.h) < 2.2 or r.w < 4.0 else 7.6) * max(0.74, scale_factor)
        wrap_chars = max(10, int(r.w * 3.8))
        name_lines = []
        for part in r.name_fr.split(" / "):
            name_lines.append(textwrap.fill(part, width=wrap_chars))
        name_txt = "\n".join(name_lines) if len(r.name_fr) > wrap_chars else r.name_fr
        lbl = ax.text(
            cx,
            cy,
            f"{name_txt}\n{r.area_m2:.1f} m²",
            ha="center",
            va="center",
            fontsize=base_fs,
            fontweight="bold",
            color="#0F172A",
            bbox=dict(boxstyle="round,pad=0.12", fc="#FFFFFF", ec="none", alpha=0.78),
            zorder=7,
        )
        lbl.set_gid("layer-labels")

    # Stairs + step count annotation (placed cleanly on landing or compact badge)
    for st in floor.stairs:
        _draw_stair_matplotlib(ax, st)
        h_cm = (floor.height_m * 100.0) / st.num_steps
        g_cm = 62.0 - 2.0 * h_cm
        if st.kind == "deux_volees":
            if st.w >= st.h:
                landing = min(max(0.95, st.flight_width_m), st.w * 0.32)
                lx = st.x + st.w - landing * 0.5
                ly = st.y + st.h * 0.5
                txt = f"{st.num_steps}m\n{h_cm:.1f}x{g_cm:.1f}"
            else:
                landing = min(max(0.95, st.flight_width_m), st.h * 0.32)
                lx = st.x + st.w * 0.5
                ly = st.y + st.h - landing * 0.5
                txt = f"{st.num_steps}m\n{h_cm:.1f}x{g_cm:.1f}" if st.w < 3.4 else f"{st.num_steps}m ({h_cm:.1f}x{g_cm:.1f})"
        else:
            lx, ly = st.x + st.w / 2.0, st.y + 0.25
            txt = f"{st.num_steps}m ({h_cm:.1f}x{g_cm:.1f})"
        st_lbl = ax.text(
            lx,
            ly,
            txt,
            ha="center",
            va="center",
            fontsize=5.0,
            color="#0F172A",
            bbox=dict(boxstyle="round,pad=0.10", fc="#FFFFFF", ec="#CBD5E1", lw=0.4, alpha=0.92),
            zorder=7,
        )
        st_lbl.set_gid("layer-labels")

    # Section cut line A-A chosen clear of horizontal walls/windows
    h_avoid = {round(w.coord, 2) for w in fgeom.exterior_walls + fgeom.interior_walls if w.orientation == "H"}
    h_avoid.update(round(win.y, 2) for win in floor.windows)
    cut_y = by0 + bh * 0.44
    for ratio in (0.43, 0.57, 0.38, 0.62, 0.32, 0.68):
        cand = by0 + bh * ratio
        if all(abs(cand - ay) > 0.75 for ay in h_avoid):
            cut_y = cand
            break
    cut_ln = Line2D([bx0 - 0.65, bx1 + 2.05], [cut_y, cut_y], color="#0F172A", lw=0.95, ls=(0, (8, 3, 2, 3)), zorder=6)
    cut_ln.set_gid("layer-axes")
    ax.add_line(cut_ln)
    for cx_end, ha_a in ((bx0 - 0.75, "right"), (bx1 + 2.12, "left")):
        ax.annotate("", xy=(cx_end, cut_y + 0.45), xytext=(cx_end, cut_y),
                    arrowprops=dict(arrowstyle="-|>", color="#0F172A", lw=1.2), zorder=7)
        ct = ax.text(cx_end, cut_y - 0.15, "A", ha=ha_a, va="top", fontsize=8.5, fontweight="bold", color="#0F172A", zorder=8)
        ct.set_gid("layer-axes")

    # Structural grid axes & bubbles
    for ix, ax_x in enumerate(project.grid.axes_x):
        ln = Line2D([ax_x, ax_x], [by0 - 0.95, by1 + 0.95], color="#EF4444", lw=0.55, ls="-.", alpha=0.55, zorder=2)
        ln.set_gid("layer-axes")
        ax.add_line(ln)
        c = Circle((ax_x, by1 + 1.25), 0.24, fc="#FEF2F2", ec="#DC2626", lw=0.8, zorder=7)
        c.set_gid("layer-axes")
        ax.add_patch(c)
        t = ax.text(ax_x, by1 + 1.25, _axis_label_x(ix), ha="center", va="center", fontsize=7.5, fontweight="bold", color="#DC2626", zorder=8)
        t.set_gid("layer-axes")

    for iy, ax_y in enumerate(project.grid.axes_y):
        ln = Line2D([bx0 - 0.95, bx1 + 0.95], [ax_y, ax_y], color="#EF4444", lw=0.55, ls="-.", alpha=0.55, zorder=2)
        ln.set_gid("layer-axes")
        ax.add_line(ln)
        c = Circle((bx0 - 1.25, ax_y), 0.24, fc="#FEF2F2", ec="#DC2626", lw=0.8, zorder=7)
        c.set_gid("layer-axes")
        ax.add_patch(c)
        t = ax.text(bx0 - 1.25, ax_y, _axis_label_y(iy), ha="center", va="center", fontsize=7.5, fontweight="bold", color="#DC2626", zorder=8)
        t.set_gid("layer-axes")

    # Walls (split around openings) — exterior double-paroi shows inner thermal cavity line
    def _draw_wall_list(walls: list[WallSegment], fill: str, edge: str, show_cavity: bool = False):
        for w in walls:
            ht = w.thickness_m / 2.0
            solids = split_wall_by_openings(w, floor.doors, floor.windows)
            for s, e in solids:
                if w.orientation == "H":
                    p = Rectangle((s, w.y1 - ht), e - s, w.thickness_m, fc=fill, ec=edge, lw=0.8, zorder=4)
                    p.set_gid("layer-walls")
                    ax.add_patch(p)
                    if show_cavity and (e - s) > 0.20:
                        cav = Line2D([s + 0.05, e - 0.05], [w.y1, w.y1], color="#E2E8F0", lw=0.75, ls="--", zorder=5)
                        cav.set_gid("layer-walls")
                        ax.add_line(cav)
                else:
                    p = Rectangle((w.x1 - ht, s), w.thickness_m, e - s, fc=fill, ec=edge, lw=0.8, zorder=4)
                    p.set_gid("layer-walls")
                    ax.add_patch(p)
                    if show_cavity and (e - s) > 0.20:
                        cav = Line2D([w.x1, w.x1], [s + 0.05, e - 0.05], color="#E2E8F0", lw=0.75, ls="--", zorder=5)
                        cav.set_gid("layer-walls")
                        ax.add_line(cav)

    _draw_wall_list(fgeom.interior_walls, "#CBD5E1", "#334155", show_cavity=False)
    _draw_wall_list(fgeom.exterior_walls, "#475569", "#0F172A", show_cavity=True)

    # Structural columns
    col_w_cm, col_h_cm = project.grid.column_size_cm or report.recommended_column_cm
    cw, ch = col_w_cm / 100.0, col_h_cm / 100.0
    for cx, cy in fgeom.active_columns:
        col_patch = Rectangle((cx - cw / 2, cy - ch / 2), cw, ch, fc="#0F172A", ec="#000000", lw=0.9, zorder=6)
        col_patch.set_gid("layer-structure")
        ax.add_patch(col_patch)

    # Doors & windows + subtle opening width tags on exterior face of exterior walls
    enc_xs = [r.x for r in floor.rooms if r.room_type != "balcon"]
    enc_x2s = [r.x2 for r in floor.rooms if r.room_type != "balcon"]
    enc_ys = [r.y for r in floor.rooms if r.room_type != "balcon"]
    enc_y2s = [r.y2 for r in floor.rooms if r.room_type != "balcon"]
    b_min_x = min(enc_xs) if enc_xs else bx0
    b_max_x = max(enc_x2s) if enc_x2s else bx1
    b_min_y = min(enc_ys) if enc_ys else by0
    b_max_y = max(enc_y2s) if enc_y2s else by1
    for d in floor.doors:
        _draw_door_matplotlib(ax, d)
    for win in floor.windows:
        _draw_window_matplotlib(ax, win, project.meta.ext_wall_thickness_m)
        if win.orientation == "H":
            on_south = abs(win.y - b_min_y) < 0.35
            dy_t = -0.24 if on_south else 0.24
            va_t = "top" if on_south else "bottom"
            wt = ax.text(win.x, win.y + dy_t, f"{win.width_m:.2f}x{win.height_m:.2f}", ha="center", va=va_t, fontsize=4.9, color="#0369A1", zorder=7)
        else:
            on_west = abs(win.x - b_min_x) < 0.35
            dx_t = -0.24 if on_west else 0.24
            ha_t = "right" if on_west else "left"
            wt = ax.text(win.x + dx_t, win.y, f"{win.width_m:.2f}x{win.height_m:.2f}", ha=ha_t, va="center", rotation=90, fontsize=4.9, color="#0369A1", zorder=7)
        wt.set_gid("layer-cotation")

    # Floor elevation target inside hall/central room (away from perimeter window tags)
    above_before = sum(f.height_m for f in project.floors if 0 <= f.level < floor.level)
    fl_elev = project.meta.ground_plinth_m + above_before if floor.level >= 0 else -abs(floor.level) * floor.height_m
    hall_r = next((r for r in floor.rooms if r.room_type in ("hall", "couloir")), floor.rooms[0] if floor.rooms else None)
    if hall_r:
        _draw_level_marker(ax, hall_r.x + hall_r.w * 0.30, hall_r.y + hall_r.h - 0.45, f"+{fl_elev:.2f}" if fl_elev >= 0 else f"{fl_elev:.2f}")
    if floor.level == 0:
        _draw_level_marker(ax, bx0 - 0.45, by0 - 1.62, "TN ±0.00")

    # Outer dimension chains (Bottom = Building width + X axes; Right = Building depth + Y axes)
    _draw_dim_line(ax, bx0, by0, bx1, by0, f"{bw:.2f} m", offset=-1.05)
    for a, b in zip(project.grid.axes_x[:-1], project.grid.axes_x[1:]):
        _draw_dim_line(ax, a, by0, b, by0, f"{b - a:.2f}", offset=-0.52, fontsize=6.5)

    _draw_dim_line(ax, bx1, by0, bx1, by1, f"{bh:.2f} m", offset=1.10)
    for a, b in zip(project.grid.axes_y[:-1], project.grid.axes_y[1:]):
        _draw_dim_line(ax, bx1, a, bx1, b, f"{b - a:.2f}", offset=0.55, fontsize=6.5)

    # Street indicator (placed cleanly between outer dim and cartouche)
    for side in project.plot.street_sides:
        if side == "south":
            st_txt = ax.text(bx0 + bw / 2, by0 - 2.15, "VOIE PUBLIQUE (SUD)", ha="center", va="center", fontsize=7.2, fontweight="bold", color="#475569")
            st_txt.set_gid("layer-plot")
        elif side == "north":
            st_txt = ax.text(bx0 + bw / 2, by1 + 1.85, "VOIE PUBLIQUE (NORD)", ha="center", va="center", fontsize=7.2, fontweight="bold", color="#475569")
            st_txt.set_gid("layer-plot")

    _draw_north_arrow(ax, bx1 + 1.9, by1 + 0.5, project.plot.north_angle_deg)
    ax.set_xlim(bx0 - 2.2, bx1 + 3.0)
    ax.set_ylim(by0 - 5.0, by1 + 2.1)
    _y0c = _draw_cartouche(ax, project, report, f"PLAN : {floor.name_fr.upper()}", bx0 - 1.4, by0 - 0.45, bw + 3.8)
    if _y0c - 0.3 < ax.get_ylim()[0]:
        ax.set_ylim(_y0c - 0.3, ax.get_ylim()[1])
    fig.tight_layout(pad=0.4)
    fig.savefig(out_svg, format="svg")
    fig.savefig(out_png, format="png", dpi=180)
    plt.close(fig)


def render_coffrage_plan(
    project: ProjectSpec,
    report: ValidationReport,
    fgeom: FloorGeometry,
    out_svg: Path,
    out_png: Path,
) -> None:
    """Render preliminary structural framing plan (Plan de Coffrage : Poteaux, Poutres, Sens Poutrelles)."""
    floor = fgeom.floor
    bx0, by0, bx1, by1 = _floor_bounds(project, floor)
    bw, bh = bx1 - bx0, by1 - by0

    fig, ax = plt.subplots(figsize=(10.5, 9), dpi=160)
    ax.set_aspect("equal")
    ax.axis("off")

    plot_rect = Rectangle((bx0, by0), bw, bh, fc="#FFFFFF", ec="#CBD5E1", lw=0.8, ls=":", zorder=0)
    ax.add_patch(plot_rect)

    # Slab fill
    for r in floor.rooms:
        if r.room_type in ("cour_houch", "puits_lumiere", "terrasse"):
            continue
        fc = "#EFF6FF" if r.room_type != "balcon" else "#FEF3C7"
        ax.add_patch(Rectangle((r.x, r.y), r.w, r.h, fc=fc, ec="#93C5FD", lw=0.6, zorder=1))

    # Axes
    for ix, ax_x in enumerate(project.grid.axes_x):
        ax.add_line(Line2D([ax_x, ax_x], [by0 - 0.6, by1 + 0.6], color="#94A3B8", lw=0.6, ls="-.", zorder=2))
        ax.add_patch(Circle((ax_x, by1 + 0.9), 0.22, fc="#FFFFFF", ec="#0F172A", lw=0.8, zorder=6))
        ax.text(ax_x, by1 + 0.9, _axis_label_x(ix), ha="center", va="center", fontsize=7.5, fontweight="bold", color="#0F172A", zorder=7)

    for iy, ax_y in enumerate(project.grid.axes_y):
        ax.add_line(Line2D([bx0 - 0.6, bx1 + 0.6], [ax_y, ax_y], color="#94A3B8", lw=0.6, ls="-.", zorder=2))
        ax.add_patch(Circle((bx0 - 0.9, ax_y), 0.22, fc="#FFFFFF", ec="#0F172A", lw=0.8, zorder=6))
        ax.text(bx0 - 0.9, ax_y, _axis_label_y(iy), ha="center", va="center", fontsize=7.5, fontweight="bold", color="#0F172A", zorder=7)

    # Beams: Poutrelles carry perpendicularly onto Poutre Principale (PP 30x40); parallel beams are Poutre Secondaire / Chaînage (PS 30x30)
    j_dir = project.grid.joist_direction
    for x1, y1, x2, y2 in fgeom.beam_segments:
        if abs(y1 - y2) < 1e-6:  # Horizontal beam (along X)
            is_pp = j_dir == "y"
            lbl_b = f"{'PP 30x40' if is_pp else 'PS 30x30'} ({x2-x1:.2f}m)"
            b_thick = 0.30 if is_pp else 0.25
            ec_b = "#1E3A8A" if is_pp else "#3B82F6"
            ax.add_patch(Rectangle((x1, y1 - b_thick / 2), x2 - x1, b_thick, fc="#DBEAFE", ec=ec_b, lw=1.1 if is_pp else 0.85, zorder=3))
            midx = (x1 + x2) / 2
            ax.text(midx, y1 + b_thick / 2 + 0.06, lbl_b, ha="center", va="bottom", fontsize=5.5, fontweight="bold" if is_pp else "normal", color="#1E40AF", zorder=5)
        else:  # Vertical beam (along Y)
            is_pp = j_dir == "x"
            lbl_b = f"{'PP 30x40' if is_pp else 'PS 30x30'} ({y2-y1:.2f}m)"
            b_thick = 0.30 if is_pp else 0.25
            ec_b = "#1E3A8A" if is_pp else "#3B82F6"
            ax.add_patch(Rectangle((x1 - b_thick / 2, y1), b_thick, y2 - y1, fc="#DBEAFE", ec=ec_b, lw=1.1 if is_pp else 0.85, zorder=3))
            midy = (y1 + y2) / 2
            ax.text(x1 - b_thick / 2 - 0.06, midy, lbl_b, ha="right", va="center", rotation=90, fontsize=5.5, fontweight="bold" if is_pp else "normal", color="#1E40AF", zorder=5)

    # Columns (label placed cleanly below-right so horizontal beam tags above never collide)
    col_w_cm, col_h_cm = project.grid.column_size_cm or report.recommended_column_cm
    cw, ch = col_w_cm / 100.0, col_h_cm / 100.0
    for idx, (cx, cy) in enumerate(fgeom.active_columns, 1):
        ax.add_patch(Rectangle((cx - cw / 2, cy - ch / 2), cw, ch, fc="#1E293B", ec="#000000", lw=1.0, zorder=6))
        ax.text(cx + cw / 2 + 0.08, cy - ch / 2 - 0.08, f"P{idx}", va="top", fontsize=5.6, fontweight="bold", color="#0F172A", zorder=7)

    # Joist span symbols inside every structural bay covered by enclosed slab
    from shapely.geometry import Point as ShpPoint
    slab_lbl = "16+4" if floor.slab_type == "corps_creux_16_4" else ("20+5" if floor.slab_type == "corps_creux_20_5" else "DP 15")
    for x0, x1 in zip(project.grid.axes_x[:-1], project.grid.axes_x[1:]):
        for y0, y1 in zip(project.grid.axes_y[:-1], project.grid.axes_y[1:]):
            mx, my = (x0 + x1) / 2, (y0 + y1) / 2
            if not fgeom.enclosed_union.contains(ShpPoint(mx, my)):
                continue
            if j_dir == "x":
                span_l = min(1.2, (x1 - x0) * 0.35)
                ax.annotate("", xy=(mx + span_l, my - 0.14), xytext=(mx - span_l, my - 0.14), arrowprops=dict(arrowstyle="<->", color="#B91C1C", lw=1.3), zorder=8)
            else:
                span_l = min(1.2, (y1 - y0) * 0.35)
                ax.annotate("", xy=(mx, my + span_l), xytext=(mx, my - span_l), arrowprops=dict(arrowstyle="<->", color="#B91C1C", lw=1.3), zorder=8)
            ax.text(mx, my + 0.20, f"CC {slab_lbl}", ha="center", va="bottom", fontsize=6.2, fontweight="bold", color="#B91C1C",
                    bbox=dict(fc="#FFFFFF", ec="#FCA5A5", pad=0.12, alpha=0.9), zorder=9)

    # Balcony dalle pleine label
    for r in floor.rooms:
        if r.room_type == "balcon":
            ax.text(r.x + r.w / 2, r.y + r.h / 2, "Dalle Pleine e=15", ha="center", va="center", fontsize=6.0, fontweight="bold", color="#92400E", zorder=8)

    ax.set_xlim(bx0 - 1.8, bx1 + 2.2)
    ax.set_ylim(by0 - 4.9, by1 + 1.8)
    _y0c = _draw_cartouche(ax, project, report, f"COFFRAGE : {floor.name_fr.upper()}", bx0 - 1.4, by0 - 0.35, bw + 3.2)
    if _y0c - 0.3 < ax.get_ylim()[0]:
        ax.set_ylim(_y0c - 0.3, ax.get_ylim()[1])
    fig.tight_layout(pad=0.4)
    fig.savefig(out_svg, format="svg")
    fig.savefig(out_png, format="png", dpi=160)
    plt.close(fig)


def render_plan_de_masse(
    project: ProjectSpec,
    report: ValidationReport,
    rdc_geom: FloorGeometry,
    out_svg: Path,
    out_png: Path,
) -> None:
    """Render Site Plan (Plan de Masse) with parcel, setbacks, street, tanks, VRD and urbanism summary."""
    pw, pd = project.plot.width_m, project.plot.depth_m
    sb = project.plot.setbacks

    fig, ax = plt.subplots(figsize=(12.5, 13.4), dpi=170)
    ax.set_aspect("equal")
    ax.axis("off")

    # Surrounding street south
    if "south" in project.plot.street_sides:
        ax.add_patch(Rectangle((-3.0, -3.2), pw + 6.0, 3.2, fc="#E2E8F0", ec="none", zorder=0))
        ax.add_line(Line2D([-3.0, pw + 3.0], [-1.6, -1.6], color="#FFFFFF", lw=1.5, ls="--", zorder=1))
        st_txt = ax.text(pw * 0.25, -2.25, "VOIE PUBLIQUE (SUD)", ha="center", va="center", fontsize=8.5, fontweight="bold", color="#334155", zorder=2)
        st_txt.set_gid("layer-plot")

    # Plot rectangle
    plot_patch = Rectangle((0, 0), pw, pd, fc="#F8FAFC", ec="#0F172A", lw=2.0, zorder=1)
    plot_patch.set_gid("layer-plot")
    ax.add_patch(plot_patch)

    # Buildable envelope (setbacks)
    env = Rectangle((sb.west, sb.south), pw - sb.west - sb.east, pd - sb.south - sb.north,
                    fc="none", ec="#64748B", lw=1.0, ls="--", zorder=2)
    env.set_gid("layer-plot")
    ax.add_patch(env)

    # Setback annotations
    if sb.south > 0:
        ax.text(pw / 2, sb.south * 0.42, f"Recul Sud {sb.south:.2f} m", ha="center", va="center", fontsize=6.6, color="#64748B", style="italic", zorder=3)
    if sb.north > 0:
        ax.text(pw / 2, pd - sb.north * 0.45, f"Recul Nord {sb.north:.2f} m", ha="center", va="center", fontsize=6.6, color="#64748B", style="italic", zorder=3)
    if sb.west > 0:
        ax.text(sb.west * 0.42, pd * 0.50, f"Recul Ouest {sb.west:.2f} m", ha="center", va="center", rotation=90, fontsize=6.6, color="#64748B", style="italic", zorder=3)
    if sb.east > 0:
        ax.text(pw - sb.east * 0.42, pd * 0.50, f"Recul Est {sb.east:.2f} m", ha="center", va="center", rotation=90, fontsize=6.6, color="#64748B", style="italic", zorder=3)

    # --- Perimeter closure wall (mur de clôture) -------------------------------
    wall_h = float(project.plot.perimeter_wall_height_m)
    wall_t = float(project.plot.perimeter_wall_thickness_m)
    gate_w = float(project.plot.perimeter_gate_width_m)
    if wall_h > 0.05:
        gate_cx = pw / 2.0
        gx0, gx1 = gate_cx - gate_w / 2.0, gate_cx + gate_w / 2.0
        t_vis = max(0.9, wall_t * 3.5)  # graphical exaggeration of the 0.20 m thickness
        wall_fc, wall_ec = "#FDE68A", "#78350F"
        wall_runs = [
            (0.0, 0.0, gx0, t_vis),                 # South run — west of the gate
            (gx1, 0.0, pw - gx1, t_vis),            # South run — east of the gate
            (0.0, pd - t_vis, pw, t_vis),            # North run
            (0.0, 0.0, t_vis, pd),                   # West run
            (pw - t_vis, 0.0, t_vis, pd),            # East run
        ]
        for (rx, ry, rw, rh) in wall_runs:
            p = Rectangle((rx, ry), rw, rh, fc=wall_fc, ec=wall_ec, lw=1.0, hatch="//", zorder=6)
            p.set_gid("layer-cloture")
            ax.add_patch(p)
        # Reinforced-concrete posts every 2.50 m (ticks on the inner face)
        post_sp = 2.5
        xx = post_sp
        while xx < pw - 0.01:
            if xx < gx0 - 0.35 or xx > gx1 + 0.35:
                ax.add_line(Line2D([xx, xx], [0.0, t_vis], color=wall_ec, lw=0.55, zorder=7))
                ax.add_line(Line2D([xx, xx], [pd - t_vis, pd], color=wall_ec, lw=0.55, zorder=7))
            xx += post_sp
        yy = post_sp
        while yy < pd - 0.01:
            ax.add_line(Line2D([0.0, t_vis], [yy, yy], color=wall_ec, lw=0.55, zorder=7))
            ax.add_line(Line2D([pw - t_vis, pw], [yy, yy], color=wall_ec, lw=0.55, zorder=7))
            yy += post_sp
        # Entrance gate: 2 RC posts + leaf swing arc
        for gxp in (gx0, gx1):
            gp = Rectangle((gxp - 0.28, -0.28), 0.56, 0.56, fc="#FFFFFF", ec="#0F172A", lw=1.1, zorder=8)
            gp.set_gid("layer-cloture")
            ax.add_patch(gp)
        leaf_r = gate_w / 2.0
        arc = Arc((gx0, 0.0), 2 * leaf_r, 2 * leaf_r, theta1=0, theta2=90, color="#0F172A", lw=0.9, ls="--", zorder=8)
        arc.set_gid("layer-cloture")
        ax.add_patch(arc)
        ax.text(
            gate_cx, -2.35, f"PORTAIL {gate_w:.2f} × {wall_h:.2f} m", ha="center", va="center",
            fontsize=5.6, fontweight="bold", color="#0F172A", zorder=8,
        )
        ax.text(
            pw * 0.67, pd - t_vis - 1.9,
            f"MUR DE CLÔTURE PÉRIPHÉRIQUE — h = {wall_h:.2f} m (épaisseur {wall_t * 100:.0f} cm)",
            ha="center", va="center", fontsize=6.2, fontweight="bold", color="#78350F", zorder=8,
            bbox=dict(fc="#FFFBEB", ec="#78350F", lw=0.6, pad=0.25),
        )

    # Building footprint from RDC rooms
    for r in rdc_geom.floor.rooms:
        if r.room_type in ("cour_houch", "puits_lumiere"):
            ax.add_patch(Rectangle((r.x, r.y), r.w, r.h, fc="#DCFCE7", ec="#16A34A", lw=0.8, zorder=3))
            ax.text(r.x + r.w / 2, r.y + r.h / 2, "COUR /\nHOUCH", ha="center", va="center", fontsize=7, color="#15803D")
        elif r.room_type != "terrasse":
            p = Rectangle((r.x, r.y), r.w, r.h, fc="#CBD5E1", ec="#475569", lw=0.55, zorder=3)
            p.set_gid("layer-walls")
            ax.add_patch(p)
            # Room name in tiny font when room is large enough
            if r.w >= 5.0 and r.h >= 4.0:
                ax.text(r.x + r.w / 2, r.y + r.h / 2 + 0.9, r.name_fr.split(" / ")[0],
                        ha="center", va="center", fontsize=4.4, color="#334155", zorder=4)

    # Building bounding outline + label + dimensions
    bxs = [r.x for r in rdc_geom.floor.rooms if r.room_type not in ("cour_houch", "puits_lumiere", "terrasse")]
    bx2s = [r.x2 for r in rdc_geom.floor.rooms if r.room_type not in ("cour_houch", "puits_lumiere", "terrasse")]
    bys = [r.y for r in rdc_geom.floor.rooms if r.room_type not in ("cour_houch", "puits_lumiere", "terrasse")]
    by2s = [r.y2 for r in rdc_geom.floor.rooms if r.room_type not in ("cour_houch", "puits_lumiere", "terrasse")]
    if bxs:
        bx0, bx1, by0, by1 = min(bxs), max(bx2s), min(bys), max(by2s)
        ax.add_patch(Rectangle((bx0, by0), bx1 - bx0, by1 - by0, fc="none", ec="#0F172A", lw=2.2, zorder=5))
        ax.text(
            (bx0 + bx1) / 2,
            (by0 + by1) / 2,
            f"SALLE DES FÊTES R+{max(0, len([f for f in project.floors if f.level >= 0]) - 1)}\n"
            f"Emprise : {report.footprint_area_m2:.2f} m²\n{bx1 - bx0:.2f} × {by1 - by0:.2f} m",
            ha="center", va="center", fontsize=8.0, fontweight="bold", color="#0F172A",
            bbox=dict(fc="#FFFFFF", ec="#0F172A", pad=0.35, alpha=0.94), zorder=7,
        )
        _draw_dim_line(ax, bx0, by0, bx1, by0, f"{bx1 - bx0:.2f} m", offset=-1.75, fontsize=6.6)
        _draw_dim_line(ax, bx0, by0, bx0, by1, f"{by1 - by0:.2f} m", offset=-1.75, fontsize=6.6)

    # Underground water tanks
    tanks = project.water_tanks
    tank_styles = {
        "incendie": ("#FECACA", "#B91C1C", "#7F1D1D", "CITERNE INCENDIE"),
        "aep": ("#BFDBFE", "#1D4ED8", "#1E3A8A", "CITERNE AEP"),
        "arrosage": ("#BBF7D0", "#15803D", "#14532D", "CITERNE ARROSAGE"),
        "technique": ("#E2E8F0", "#475569", "#1E293B", "CITERNE TECHNIQUE"),
    }
    tank_sorted = sorted(tanks, key=lambda t: t.y)
    for idx, t in enumerate(tank_sorted):
        fc_t, ec_t, td_c, title_t = tank_styles.get(t.purpose, tank_styles["technique"])
        rect_o = Rectangle((t.x, t.y), t.width_m, t.depth_m, fc=fc_t, ec=ec_t, lw=1.5, hatch="++", zorder=4)
        rect_o.set_gid("layer-tanks")
        ax.add_patch(rect_o)
        rect_i = Rectangle((t.x + t.wall_thickness_m, t.y + t.wall_thickness_m),
                           t.inner_w_m, t.inner_h_m, fc="none", ec=td_c, lw=1.0, ls="--", zorder=5)
        rect_i.set_gid("layer-tanks")
        ax.add_patch(rect_i)
        # Regard de visite (60x60 cm) on cover slab
        rg_x = t.x + t.width_m - 1.25
        rg_y = t.y + t.depth_m - 1.15
        rg = Rectangle((rg_x, rg_y), 0.70, 0.70, fc="#FFFFFF", ec="#0F172A", lw=0.9, zorder=6)
        rg.set_gid("layer-tanks")
        ax.add_patch(rg)
        ax.text(rg_x + 0.35, rg_y + 0.35, "R", ha="center", va="center", fontsize=5.0, fontweight="bold", color="#0F172A", zorder=7)
        # Label above the upper tank, below the lower tank (free courtyard space)
        lbl_txt = (
            f"{title_t} — {t.capacity_m3:.0f} m³\n"
            f"{t.inner_w_m:.2f}×{t.inner_h_m:.2f} m utiles ({t.width_m:.2f}×{t.depth_m:.2f} m HT)\n"
            f"H utile {t.useful_depth_m:.2f} m — BA hydrofuge ép. {t.wall_thickness_m*100:.0f} cm\n"
            f"Position : X {t.x:.2f}→{t.x2:.2f} / Y {t.y:.2f}→{t.y2:.2f}"
        )
        if idx == len(tank_sorted) - 1:
            ax.annotate(
                lbl_txt, xy=(t.x + t.width_m / 2, t.y2), xytext=(t.x + t.width_m / 2, t.y2 + 1.15),
                ha="center", va="bottom", fontsize=5.9, color=td_c, fontweight="bold",
                bbox=dict(fc="#FFFFFF", ec=ec_t, lw=0.7, pad=0.28, alpha=0.95),
                arrowprops=dict(arrowstyle="-", color=ec_t, lw=0.8), zorder=8,
            )
        else:
            ax.annotate(
                lbl_txt, xy=(t.x + t.width_m / 2, t.y), xytext=(t.x + t.width_m / 2, t.y - 1.15),
                ha="center", va="top", fontsize=5.9, color=td_c, fontweight="bold",
                bbox=dict(fc="#FFFFFF", ec=ec_t, lw=0.7, pad=0.28, alpha=0.95),
                arrowprops=dict(arrowstyle="-", color=ec_t, lw=0.8), zorder=8,
            )
    if len(tanks) == 2:
        t_lo, t_hi = tank_sorted[0], tank_sorted[1]
        gap = t_hi.y - t_lo.y2
        gx_t = max(t_lo.x2, t_hi.x2) + 1.0
        _draw_dim_line(ax, gx_t, t_lo.y2, gx_t, t_hi.y, f"{gap:.2f} m", offset=0.25, fontsize=5.8)

    # Artesian well (forage) + connection piping to the tanks
    if project.forage is not None:
        fg = project.forage
        fx, fy = fg.x, fg.y
        # Protection slab (dashed square)
        pr = fg.protection_radius_m
        ax.add_patch(Rectangle((fx - pr, fy - pr), 2 * pr, 2 * pr, fc="#FEF9C3", ec="#A16207", lw=0.9, ls="--", alpha=0.85, zorder=4))
        # Connection to each supplied tank (manifold then branches)
        xm = fx - 3.5
        supplied = [t for t in tanks if (not fg.tank_ids or t.id in fg.tank_ids)]
        ax.add_line(Line2D([fx, xm], [fy, fy], color="#1D4ED8", lw=1.5, ls="--", zorder=5))
        for t in supplied:
            ty = t.y + t.depth_m / 2
            ax.add_line(Line2D([xm, xm], [fy, ty], color="#1D4ED8", lw=1.4, ls="--", zorder=5))
            ax.annotate("", xy=(t.x2 + 0.05, ty), xytext=(xm, ty),
                        arrowprops=dict(arrowstyle="-|>", color="#1D4ED8", lw=1.4, ls="--"), zorder=6)
        ax.add_patch(Rectangle((xm - 0.28, fy - 0.28), 0.56, 0.56, fc="#DBEAFE", ec="#1D4ED8", lw=1.0, zorder=7))
        ax.text(xm, fy - 0.85, "Collecteur\n+ vannes", ha="center", va="top", fontsize=4.9, color="#1D4ED8", fontweight="bold", zorder=8)
        # Well symbol: protective casing + borehole
        ax.add_patch(Circle((fx, fy), 0.95, fc="#FEF08A", ec="#854D0E", lw=1.5, zorder=6))
        ax.add_patch(Circle((fx, fy), 0.45, fc="#FFFFFF", ec="#854D0E", lw=1.0, zorder=7))
        ax.plot([fx - 0.95, fx + 0.95], [fy, fy], color="#854D0E", lw=1.0, zorder=7)
        ax.plot([fx, fx], [fy - 0.95, fy + 0.95], color="#854D0E", lw=1.0, zorder=7)
        ax.annotate(
            f"FORAGE ARTÉSIEN {fg.id}\n"
            f"Ø {fg.drilling_diameter_mm} mm — {fg.drilling_depth_m:.0f} m — {fg.pump_flow_m3h:.1f} m³/h\n"
            f"Nappe ≈ {fg.water_table_depth_m:.0f} m — Pompe {fg.pump_power_kw:.1f} kW\n"
            f"Alimente {len(supplied)} citernes (remplissage {report.forage_fill_time_h:.1f} h)",
            xy=(fx, fy - pr), xytext=(fx, fy - pr - 12.5),
            ha="center", va="top", fontsize=5.4, color="#854D0E", fontweight="bold",
            bbox=dict(fc="#FFFFFF", ec="#A16207", lw=0.7, pad=0.28, alpha=0.95),
            arrowprops=dict(arrowstyle="-", color="#A16207", lw=0.8), zorder=8,
        )

    # VRD networks (south street -> building & tanks)
    if "south" in project.plot.street_sides and bxs:
        # EU/EV from building to public network
        x_eu = bx0 + (bx1 - bx0) * 0.72
        ax.add_line(Line2D([x_eu, x_eu], [-3.0, by0], color="#92400E", lw=1.6, ls="-.", zorder=5))
        ax.annotate("", xy=(x_eu, by0 + 0.2), xytext=(x_eu, by0 - 1.2),
                    arrowprops=dict(arrowstyle="-|>", color="#92400E", lw=1.2), zorder=6)
        for ry in (5.5, 20.0):
            ax.add_patch(Rectangle((x_eu - 0.5, ry - 0.5), 1.0, 1.0, fc="#FEF3C7", ec="#92400E", lw=0.9, zorder=6))
        eu_lbl = ax.text(x_eu + 0.9, 12.5, "Réseau EU/EV\n+ regards", fontsize=5.8, color="#92400E", fontweight="bold", va="center", zorder=7,
                         bbox=dict(fc="#FFFFFF", ec="none", alpha=0.8, pad=0.1))
        eu_lbl.set_gid("layer-vrd")

        # AEP supply to tanks + distribution to building
        if tanks:
            t_aep = next((t for t in tanks if t.purpose == "aep"), tanks[0])
            x_aep = t_aep.x + t_aep.width_m * 0.35
            ax.add_line(Line2D([x_aep, x_aep], [-3.0, t_aep.y], color="#1D4ED8", lw=1.6, ls="--", zorder=5))
            aep_lbl = ax.text(x_aep - 0.8, 18.0, "Conduite AEP\n(adduction)", fontsize=5.8, color="#1D4ED8", fontweight="bold",
                              ha="right", va="center", rotation=90, zorder=7,
                              bbox=dict(fc="#FFFFFF", ec="none", alpha=0.8, pad=0.1))
            aep_lbl.set_gid("layer-vrd")
            # Tank -> building east facade
            ax.annotate("", xy=(bx1 - 0.1, t_aep.y + t_aep.depth_m / 2), xytext=(t_aep.x, t_aep.y + t_aep.depth_m / 2),
                        arrowprops=dict(arrowstyle="-|>", color="#1D4ED8", lw=1.3, ls="--"), zorder=6)
            ax.text((bx1 + t_aep.x) / 2, t_aep.y + t_aep.depth_m / 2 + 0.55, "AEP bâtiment",
                    ha="center", va="bottom", fontsize=5.0, color="#1D4ED8", zorder=7)
        if any(t.purpose == "incendie" for t in tanks):
            t_inc = next(t for t in tanks if t.purpose == "incendie")
            ax.annotate("", xy=(bx1 - 0.1, t_inc.y + t_inc.depth_m / 2), xytext=(t_inc.x, t_inc.y + t_inc.depth_m / 2),
                        arrowprops=dict(arrowstyle="-|>", color="#B91C1C", lw=1.3, ls="--"), zorder=6)
            ax.text((bx1 + t_inc.x) / 2, t_inc.y + t_inc.depth_m / 2 + 0.55, "Incendie",
                    ha="center", va="bottom", fontsize=5.0, color="#B91C1C", zorder=7)
        if len(tanks) >= 2:
            t_lo, t_hi = tank_sorted[0], tank_sorted[1]
            xj = t_lo.x + t_lo.width_m * 0.65
            ax.add_line(Line2D([xj, xj], [t_lo.y2, t_hi.y], color="#7C3AED", lw=1.2, ls=":", zorder=5))
            ax.text(xj + 0.35, (t_lo.y2 + t_hi.y) / 2, "By-pass", fontsize=5.0, color="#6D28D9", va="center", zorder=7)

        # Sonelgaz cabinet near street
        ax.add_patch(Rectangle((bx0 - 2.5, -0.15), 2.0, 0.85, fc="#FDE047", ec="#0F172A", lw=0.8, zorder=6))
        ax.text(bx0 - 1.5, -0.85, "Coffret Sonelgaz", ha="center", va="top", fontsize=5.4, color="#854D0E", fontweight="bold", zorder=7)

    # Legend box (top-left free courtyard area)
    extra_rows = (2 if project.forage is not None else 0) + (1 if wall_h > 0.05 else 0)
    leg_x, leg_y, leg_w = 2.2, pd - 23.5 - extra_rows * 2.25, 31.5
    leg_h = 21.0 + extra_rows * 2.25
    ax.add_patch(Rectangle((leg_x, leg_y), leg_w, leg_h, fc="#FFFFFF", ec="#475569", lw=0.9, alpha=0.96, zorder=8))
    ax.text(leg_x + 1.0, leg_y + leg_h - 1.6, "LÉGENDE", fontsize=7.2, fontweight="bold", color="#0F172A", va="center", zorder=9)
    legend_rows = [
        ("rect", "#CBD5E1", "#0F172A", "Emprise bâtie RDC (salle des fêtes)"),
        ("rect", "#FECACA", "#B91C1C", "Citerne incendie enterrée (100 m³)"),
        ("rect", "#BFDBFE", "#1D4ED8", "Citerne AEP enterrée (100 m³)"),
        ("line", "#1D4ED8", "--", "Réseau AEP / adduction"),
        ("line", "#B91C1C", "--", "Réseau incendie"),
        ("line", "#92400E", "-.", "Réseau EU/EV + regards"),
        ("square", "#FFFFFF", "#0F172A", "R = Regard de visite 60×60 + tampon"),
        ("line", "#64748B", "--", "Limite de zone constructible (reculs)"),
    ]
    if project.forage is not None:
        legend_rows.extend([
            ("well", "#FEF08A", "#854D0E", "Forage artésien équipé (pompe immergée)"),
            ("line", "#1D4ED8", "--", "Conduite forage → citernes + collecteur"),
        ])
    if wall_h > 0.05:
        legend_rows.append(
            ("rect", "#FDE68A", "#78350F", f"Mur de clôture h = {wall_h:.2f} m (poteaux BA / 2.50 m)")
        )
    for i, (kind, c1, c2, label) in enumerate(legend_rows):
        yy = leg_y + leg_h - 3.6 - i * 2.25
        if kind == "rect":
            ax.add_patch(Rectangle((leg_x + 1.0, yy - 0.65), 2.4, 1.3, fc=c1, ec=c2, lw=0.8, zorder=9))
        elif kind == "line":
            ax.add_line(Line2D([leg_x + 1.0, leg_x + 3.4], [yy, yy], color=c1, lw=1.4, ls=c2, zorder=9))
        elif kind == "well":
            ax.add_patch(Circle((leg_x + 2.2, yy), 0.62, fc=c1, ec=c2, lw=0.9, zorder=9))
            ax.plot([leg_x + 1.9, leg_x + 2.5], [yy, yy], color=c2, lw=0.7, zorder=10)
            ax.plot([leg_x + 2.2, leg_x + 2.2], [yy - 0.3, yy + 0.3], color=c2, lw=0.7, zorder=10)
        else:
            ax.add_patch(Rectangle((leg_x + 1.55, yy - 0.55), 1.1, 1.1, fc=c1, ec=c2, lw=0.8, zorder=9))
        ax.text(leg_x + 4.2, yy, label, fontsize=5.9, va="center", color="#1E293B", zorder=9)

    # Dimensions (plot) & north arrow
    _draw_dim_line(ax, 0, pd, pw, pd, f"Largeur terrain = {pw:.2f} m", offset=1.05, fontsize=7.0)
    _draw_dim_line(ax, pw, 0, pw, pd, f"Profondeur terrain = {pd:.2f} m", offset=1.15, fontsize=7.0)
    _draw_north_arrow(ax, pd - 6.0 if False else pw - 6.0, pd - 6.0, project.plot.north_angle_deg)

    # Urbanism summary strip above cartouche
    summary = (
        f"Terrain : {report.plot_area_m2:.0f} m² ({pw:.0f}×{pd:.0f} m)  |  Emprise : {report.footprint_area_m2:.1f} m²  |  "
        f"SHOB : {report.total_shob_m2:.0f} m²  |  CES : {report.ces_actual:.3f} ≤ {project.plot.ces_max:.2f}  |  "
        f"COS : {report.cos_actual:.3f} ≤ {project.plot.cos_max:.2f}  |  H : {report.total_height_m:.2f} m ≤ {project.plot.max_height_m:.1f} m  |  "
        f"Citernes : {report.water_tank_count} × 100 m³ = {report.water_tank_capacity_m3:.0f} m³"
        + (
            f"  |  Forage : {project.forage.drilling_depth_m:.0f} m – {project.forage.pump_flow_m3h:.1f} m³/h"
            if project.forage is not None
            else ""
        )
        + (
            f"  |  Clôture : h {wall_h:.2f} m – {2 * (pw + pd) - gate_w:.0f} ml / {(2 * (pw + pd) - gate_w) * wall_h:.0f} m²"
            if wall_h > 0.05
            else ""
        )
    )
    ax.text(pw / 2, -4.35, summary, ha="center", va="center", fontsize=5.6, color="#1E293B", zorder=9,
            bbox=dict(fc="#FFFFFF", ec="#CBD5E1", lw=0.6, pad=0.25))

    ax.set_xlim(-4.0, pw + 4.5)
    ax.set_ylim(-9.6, pd + 3.6)
    _y0c = _draw_cartouche(ax, project, report, f"PLAN DE MASSE — {pw:.0f}×{pd:.0f} m", -1.4, -5.15, pw + 3.2)
    if _y0c - 0.35 < ax.get_ylim()[0]:
        ax.set_ylim(_y0c - 0.35, ax.get_ylim()[1])
    fig.tight_layout(pad=0.4)
    fig.savefig(out_svg, format="svg")
    fig.savefig(out_png, format="png", dpi=170)
    plt.close(fig)


def render_tank_detail(
    project: ProjectSpec,
    report: ValidationReport,
    out_svg: Path,
    out_png: Path,
) -> bool:
    """Render detailed plan + typical cross-section of underground RC water tanks. Returns False if no tank."""
    tanks = project.water_tanks
    if not tanks:
        return False

    fig = plt.figure(figsize=(14.0, 8.2), dpi=170)
    gs = fig.add_gridspec(1, 2, width_ratios=[1.10, 1.0], wspace=0.05)
    ax_plan = fig.add_subplot(gs[0, 0])
    ax_sec = fig.add_subplot(gs[0, 1])
    for ax in (ax_plan, ax_sec):
        ax.set_aspect("equal")
        ax.axis("off")

    # ---------- LEFT: PLAN VIEW ----------
    t0 = tanks[0]
    min_x = min(t.x for t in tanks)
    max_x = max(t.x2 for t in tanks)
    min_y = min(t.y for t in tanks)
    max_y = max(t.y2 for t in tanks)
    pad = 4.0
    tank_styles = {
        "incendie": ("#FECACA", "#B91C1C", "#7F1D1D", "Citerne incendie"),
        "aep": ("#BFDBFE", "#1D4ED8", "#1E3A8A", "Citerne AEP"),
        "arrosage": ("#BBF7D0", "#15803D", "#14532D", "Citerne arrosage"),
        "technique": ("#E2E8F0", "#475569", "#1E293B", "Citerne technique"),
    }
    ax_plan.set_title("PLAN DES CITERNES (VUE EN PLAN)", fontsize=9.5, fontweight="bold", color="#0F172A", pad=10)

    for t in sorted(tanks, key=lambda z: z.y):
        fc_t, ec_t, td_c, title_t = tank_styles.get(t.purpose, tank_styles["technique"])
        ax_plan.add_patch(Rectangle((t.x, t.y), t.width_m, t.depth_m, fc=fc_t, ec=ec_t, lw=1.6, hatch="++", zorder=3))
        ax_plan.add_patch(Rectangle((t.x + t.wall_thickness_m, t.y + t.wall_thickness_m), t.inner_w_m, t.inner_h_m,
                                    fc="none", ec=td_c, lw=1.1, ls="--", zorder=4))
        # Regard
        rg_x = t.x + t.width_m - 1.25
        rg_y = t.y + t.depth_m - 1.15
        ax_plan.add_patch(Rectangle((rg_x, rg_y), 0.70, 0.70, fc="#FFFFFF", ec="#0F172A", lw=1.0, zorder=6))
        ax_plan.text(rg_x + 0.35, rg_y + 0.35, "R", ha="center", va="center", fontsize=5.2, fontweight="bold", zorder=7)
        # Leader to regard
        ax_plan.annotate("Regard 60×60\n+ tampon fonte", xy=(rg_x, rg_y + 0.35), xytext=(t.x - 0.55, rg_y + 0.35),
                         fontsize=5.2, color="#0F172A", ha="right", va="center",
                         arrowprops=dict(arrowstyle="-", color="#475569", lw=0.7), zorder=7)
        # Tank label inside
        ax_plan.text(t.x + t.width_m / 2, t.y + t.depth_m / 2 + 0.55,
                     f"{title_t}\n{t.capacity_m3:.0f} m³ utiles\n{t.inner_w_m:.2f}×{t.inner_h_m:.2f} m int.",
                     ha="center", va="center", fontsize=6.4, fontweight="bold", color=td_c,
                     bbox=dict(fc="#FFFFFF", ec=ec_t, lw=0.6, pad=0.25, alpha=0.93), zorder=7)
        # Tank ID tag above the top-left corner (outside the structure, no hatch collision)
        ax_plan.text(t.x, t.y2 + 0.22, f"{t.id}  ({t.purpose.upper()})", fontsize=5.4, fontweight="bold", color=td_c, va="bottom", ha="left", zorder=7)
        # Dimensions per tank
        _draw_dim_line(ax_plan, t.x, t.y, t.x2, t.y, f"{t.width_m:.2f} m", offset=-1.05, fontsize=6.2)
        _draw_dim_line(ax_plan, t.x2, t.y, t.x2, t.y2, f"{t.depth_m:.2f} m", offset=1.15, fontsize=6.2)

    if len(tanks) == 2:
        t_lo, t_hi = sorted(tanks, key=lambda z: z.y)
        gap = t_hi.y - t_lo.y2
        _draw_dim_line(ax_plan, t_lo.x2 + 1.8, t_lo.y2, t_lo.x2 + 1.8, t_hi.y, f"Espace libre {gap:.2f} m", offset=0.45, fontsize=5.8)

    # Artesian well + connection to tanks (if present)
    if project.forage is not None:
        fg = project.forage
        fx, fy = fg.x, fg.y
        pr = fg.protection_radius_m
        ax_plan.add_patch(Rectangle((fx - pr, fy - pr), 2 * pr, 2 * pr, fc="#FEF9C3", ec="#A16207", lw=0.9, ls="--", alpha=0.85, zorder=4))
        xm = fx - 3.5
        ax_plan.add_line(Line2D([fx, xm], [fy, fy], color="#1D4ED8", lw=1.5, ls="--", zorder=5))
        for t in tanks:
            if fg.tank_ids and t.id not in fg.tank_ids:
                continue
            ty = t.y + t.depth_m / 2
            ax_plan.add_line(Line2D([xm, xm], [fy, ty], color="#1D4ED8", lw=1.4, ls="--", zorder=5))
            ax_plan.annotate("", xy=(t.x2 + 0.05, ty), xytext=(xm, ty),
                             arrowprops=dict(arrowstyle="-|>", color="#1D4ED8", lw=1.4, ls="--"), zorder=6)
            ax_plan.text(xm + 0.25, (fy + ty) / 2, f"{t.capacity_m3:.0f} m³", fontsize=5.0, color="#1D4ED8", va="center", zorder=7,
                         bbox=dict(fc="#FFFFFF", ec="none", alpha=0.75, pad=0.08))
        ax_plan.add_patch(Rectangle((xm - 0.28, fy - 0.28), 0.56, 0.56, fc="#DBEAFE", ec="#1D4ED8", lw=1.0, zorder=7))
        ax_plan.add_patch(Circle((fx, fy), 0.95, fc="#FEF08A", ec="#854D0E", lw=1.5, zorder=6))
        ax_plan.add_patch(Circle((fx, fy), 0.45, fc="#FFFFFF", ec="#854D0E", lw=1.0, zorder=7))
        ax_plan.plot([fx - 0.95, fx + 0.95], [fy, fy], color="#854D0E", lw=1.0, zorder=7)
        ax_plan.plot([fx, fx], [fy - 0.95, fy + 0.95], color="#854D0E", lw=1.0, zorder=7)
        ax_plan.text(
            fx + 1.4, fy, f"Forage {fg.id}\n{fg.drilling_depth_m:.0f} m — {fg.pump_flow_m3h:.1f} m³/h",
            ha="left", va="center", fontsize=5.4, color="#854D0E", fontweight="bold",
            bbox=dict(fc="#FFFFFF", ec="#A16207", lw=0.6, pad=0.22, alpha=0.95), zorder=8,
        )

    # Building east wall strip (true position from project bounds)
    _, _, bldg_east, _ = _project_bounds(project)
    wall_face = min(bldg_east, min_x - 0.5)
    ax_plan.add_patch(Rectangle((wall_face - 0.5, min_y - 2.0), 0.5, (max_y - min_y) + 4.0, fc="#CBD5E1", ec="#334155", lw=0.8, hatch="///", zorder=2))
    ax_plan.text(wall_face - 0.25, max_y + 2.6, "Façade Est\nbâtiment RDC", ha="center", va="bottom", fontsize=5.4, color="#334155")
    dist_b = min_x - wall_face
    if dist_b > 0.2:
        ax_plan.annotate("", xy=(min_x, max_y + 1.2), xytext=(wall_face, max_y + 1.2),
                         arrowprops=dict(arrowstyle="<->", color="#64748B", lw=0.8), zorder=7)
        ax_plan.text((wall_face + min_x) / 2, max_y + 1.55, f"{dist_b:.2f} m", ha="center", va="bottom", fontsize=5.4, color="#64748B")

    # Ground/network note
    ax_plan.text((min_x + max_x) / 2, min_y - 3.5,
                 "Citernes enterrées en béton armé hydrofuge — dalles de couverture sous remblai 0.30 m",
                 ha="center", va="center", fontsize=5.8, color="#475569")
    ax_plan.set_xlim(wall_face - 2.8, max(max_x + 4.8, (project.forage.x + 7.2) if project.forage is not None else 0.0))
    ax_plan.set_ylim(min_y - 4.6, max_y + 4.2)

    # ---------- RIGHT: TYPICAL CROSS-SECTION ----------
    t = t0
    ax_sec.set_title("COUPE TYPE D'UNE CITERNE (SCHÉMATIQUE)", fontsize=9.5, fontweight="bold", color="#0F172A", pad=10)
    wt = t.wall_thickness_m
    st = t.slab_thickness_m
    ud = t.useful_depth_m
    fb = t.freeboard_m
    cv = t.cover_m
    W = t.width_m
    # vertical coordinates (ground = 0)
    z_top_cover = -cv
    z_under_cover = z_top_cover - st
    z_water = z_under_cover - fb
    z_radier_top = z_water - ud
    z_radier_bot = z_radier_top - st
    total_depth = -z_radier_bot

    # Soil & backfill
    ax_sec.add_patch(Rectangle((-2.5, z_radier_bot - 1.0), W + 5.5, total_depth + 1.0 + cv, fc="#F5F5F4", ec="none", zorder=0))
    # Backfill hatch surrounding structure up to ground
    back_fill_c = "#E7E5E4"
    ax_sec.add_patch(Rectangle((-0.9, z_radier_bot), 0.9, total_depth, fc=back_fill_c, ec="none", hatch="...", zorder=1))
    ax_sec.add_patch(Rectangle((W, z_radier_bot), 0.9, total_depth, fc=back_fill_c, ec="none", hatch="...", zorder=1))
    ax_sec.add_patch(Rectangle((0, z_top_cover), W, cv, fc="#D6D3D1", ec="#78716C", lw=0.7, hatch="...", zorder=1))
    # Water
    ax_sec.add_patch(Rectangle((wt, z_radier_top), W - 2 * wt, ud, fc="#BAE6FD", ec="#0284C7", lw=0.8, alpha=0.85, zorder=2))
    ax_sec.add_line(Line2D([wt, W - wt], [z_water, z_water], color="#0369A1", lw=1.1, ls="--", zorder=3))
    # Freeboard zone
    ax_sec.add_patch(Rectangle((wt, z_water), W - 2 * wt, fb, fc="#F0F9FF", ec="none", alpha=0.6, zorder=1))
    # Radier
    ax_sec.add_patch(Rectangle((0, z_radier_bot), W, st, fc="#94A3B8", ec="#0F172A", lw=1.2, hatch="///", zorder=4))
    # Walls
    ax_sec.add_patch(Rectangle((0, z_radier_top), wt, (z_under_cover - z_radier_top), fc="#94A3B8", ec="#0F172A", lw=1.2, hatch="///", zorder=4))
    ax_sec.add_patch(Rectangle((W - wt, z_radier_top), wt, (z_under_cover - z_radier_top), fc="#94A3B8", ec="#0F172A", lw=1.2, hatch="///", zorder=4))
    # Cover slab
    ax_sec.add_patch(Rectangle((0, z_under_cover), W, st, fc="#94A3B8", ec="#0F172A", lw=1.2, hatch="///", zorder=4))
    # Waterproofing inner lining (thick blue line)
    ax_sec.plot([wt, wt, W - wt, W - wt], [z_radier_top + 0.02, z_under_cover + 0.02, z_under_cover + 0.02, z_radier_top + 0.02],
                color="#1D4ED8", lw=1.8, zorder=5)
    ax_sec.plot([wt, W - wt], [z_radier_top - 0.03, z_radier_top - 0.03], color="#1D4ED8", lw=1.8, zorder=5)
    # Regard + tampon
    rg_w = 0.70
    rg_x = W - 1.35
    ax_sec.add_patch(Rectangle((rg_x, z_under_cover), rg_w, st + cv, fc="#FFFFFF", ec="#0F172A", lw=1.0, zorder=6))
    ax_sec.add_patch(Rectangle((rg_x - 0.12, 0.02), rg_w + 0.24, 0.10, fc="#334155", ec="#0F172A", lw=0.8, zorder=7))
    # Ladder rungs
    ax_sec.plot([rg_x + 0.10, rg_x + 0.10], [z_under_cover - 1.2, 0.0], color="#475569", lw=0.8, zorder=6)
    for k in range(6):
        zz = z_under_cover - 0.25 - k * 0.33
        ax_sec.plot([rg_x + 0.10, rg_x + 0.32], [zz, zz], color="#475569", lw=0.7, zorder=6)
    ax_sec.annotate("Regard 60×60\n+ tampon fonte", xy=(rg_x + rg_w / 2, 0.12), xytext=(W + 0.25, 1.60),
                    fontsize=5.6, color="#0F172A", ha="left", va="center",
                    arrowprops=dict(arrowstyle="-", color="#475569", lw=0.7), zorder=8)

    # Ground line & level markers
    ax_sec.add_line(Line2D([-1.4, W + 2.4], [0, 0], color="#15803D", lw=1.5, zorder=8))
    ax_sec.text(-1.3, 0.18, "TN ±0.00", fontsize=6.0, color="#15803D", fontweight="bold", va="bottom", zorder=9)
    ax_sec.text(rg_x - 0.10, z_water - 0.12, "Niveau d'eau max", fontsize=5.1, color="#0369A1", ha="right", va="top", zorder=9)
    ax_sec.text(wt + 0.18, z_radier_top + 0.10, "Fond intérieur étanche", fontsize=5.0, color="#1E3A8A", ha="left", va="bottom", zorder=9)

    # Dimensions
    _draw_dim_line(ax_sec, 0, z_radier_bot, W, z_radier_bot, f"Largeur hors-tout = {W:.2f} m", offset=-2.15, fontsize=6.2)
    _draw_dim_line(ax_sec, -0.95, z_radier_bot, -0.95, 0.0, f"Profondeur totale = {total_depth:.2f} m", offset=-0.45, fontsize=6.0)
    _draw_dim_line(ax_sec, W + 1.55, z_radier_top, W + 1.55, z_water, f"H utile = {ud:.2f} m", offset=0.35, fontsize=5.8)
    _draw_dim_line(ax_sec, W + 0.75, z_water, W + 0.75, z_under_cover, f"Revanche {fb:.2f}", offset=0.25, fontsize=5.4)
    ax_sec.annotate(f"Remblai {cv:.2f} m", xy=(1.25, -cv / 2), xytext=(0.55, 0.40),
                    fontsize=5.4, color="#57534E", ha="left", va="bottom",
                    arrowprops=dict(arrowstyle="-|>", color="#78716C", lw=0.7), zorder=9)
    # Slab & wall callouts
    ax_sec.annotate(f"Dalle de couverture BA\nép. {st*100:.0f} cm", xy=(W * 0.45, z_under_cover + st / 2), xytext=(W * 0.32, z_top_cover + 1.45),
                    fontsize=5.6, color="#0F172A", ha="center", va="bottom",
                    arrowprops=dict(arrowstyle="-|>", color="#475569", lw=0.7), zorder=9)
    ax_sec.annotate(f"Voile BA hydrofuge\nép. {wt*100:.0f} cm", xy=(wt + 0.02, z_radier_top + ud * 0.80), xytext=(wt + 0.35, z_radier_top + ud * 0.82),
                    fontsize=5.3, color="#0F172A", ha="left", va="center",
                    arrowprops=dict(arrowstyle="-|>", color="#475569", lw=0.7), zorder=9)
    ax_sec.annotate(f"Radier BA\nép. {st*100:.0f} cm", xy=(W * 0.30, z_radier_bot + st / 2), xytext=(W * 0.30, z_radier_bot - 0.80),
                    fontsize=5.6, color="#0F172A", ha="center", va="top",
                    arrowprops=dict(arrowstyle="-|>", color="#475569", lw=0.7), zorder=9)
    ax_sec.annotate("Étanchéité intérieure\nhydrofuge + résine", xy=(W - wt - 0.02, z_radier_top - 0.02),
                    xytext=(W + 0.30, z_radier_bot - 0.55), fontsize=5.4, color="#1D4ED8", ha="left", va="center",
                    arrowprops=dict(arrowstyle="-|>", color="#1D4ED8", lw=0.7), zorder=9)
    ax_sec.text(W / 2, z_radier_top + ud / 2, f"RÉSERVE D'EAU\n{t.capacity_m3:.0f} m³",
                ha="center", va="center", fontsize=8.0, fontweight="bold", color="#0C4A6E", zorder=6)

    ax_sec.set_xlim(-2.6, W + 4.8)
    ax_sec.set_ylim(z_radier_bot - 2.95, 2.2)

    # Footer synthesis
    specs = "  |  ".join(
        f"{tk.id} ({tk.purpose}) : {tk.inner_w_m:.2f}×{tk.inner_h_m:.2f}×{tk.useful_depth_m:.2f} m = {tk.capacity_m3:.0f} m³ — X {tk.x:.1f}→{tk.x2:.1f} / Y {tk.y:.1f}→{tk.y2:.1f}"
        for tk in tanks
    )
    forage_footer = (
        f"\nForage {project.forage.id} : Ø {project.forage.drilling_diameter_mm} mm, profondeur {project.forage.drilling_depth_m:.0f} m, "
        f"pompe {project.forage.pump_power_kw:.1f} kW / {project.forage.pump_flow_m3h:.1f} m³/h — alimente les citernes (remplissage {report.forage_fill_time_h:.1f} h)"
        if project.forage is not None
        else ""
    )
    fig.text(0.5, 0.018,
             f"{project.meta.project_name} ({project.meta.project_code}) — {report.water_tank_count} citernes enterrées BA hydrofuge, capacité totale {report.water_tank_capacity_m3:.0f} m³\n{specs}{forage_footer}",
             ha="center", va="bottom", fontsize=6.0, color="#334155")
    fig.subplots_adjust(left=0.02, right=0.98, top=0.93, bottom=0.10, wspace=0.05)
    fig.savefig(out_svg, format="svg")
    fig.savefig(out_png, format="png", dpi=170)
    plt.close(fig)
    return True


def render_forage_detail(
    project: ProjectSpec,
    report: ValidationReport,
    out_svg: Path,
    out_png: Path,
) -> bool:
    """Render artesian well schematic section + hydraulic connection to tanks. Returns False if no forage."""
    fg = project.forage
    if fg is None:
        return False

    fig = plt.figure(figsize=(14.2, 8.0), dpi=170)
    gs = fig.add_gridspec(1, 2, width_ratios=[1.0, 1.22], wspace=0.06)
    ax = fig.add_subplot(gs[0, 0])
    axh = fig.add_subplot(gs[0, 1])
    ax.axis("off")
    axh.axis("off")

    # ---------- LEFT: BOREHOLE SECTION (vertical scale compressed) ----------
    ax.set_title(
        f"COUPE SCHÉMATIQUE DU FORAGE ARTÉSIEN {fg.id}\n(échelle verticale comprimée)",
        fontsize=9.4, fontweight="bold", color="#0F172A", pad=10,
    )
    ax.set_xlim(-0.8, 10.2)
    ax.set_ylim(-fg.drilling_depth_m - 10.0, 13.5)
    ax.set_aspect("auto")

    def _zy(z: float) -> float:
        return -z  # depth positive -> plot negative

    # Soil layers
    ax.add_patch(Rectangle((-0.8, _zy(fg.drilling_depth_m) - 4.0), 11.2, fg.drilling_depth_m + 12.5, fc="#F5F5F4", ec="none", zorder=0))
    # Aquifer band
    ax.add_patch(Rectangle((-0.8, _zy(fg.drilling_depth_m)), 11.2, fg.drilling_depth_m - fg.water_table_depth_m,
                           fc="#E0F2FE", ec="none", alpha=0.8, zorder=1))
    ax.text(6.3, _zy(fg.water_table_depth_m + 5.5),
            "NAPPE CAPTÉE", fontsize=5.8, color="#0369A1", fontweight="bold", ha="left", va="center", zorder=6)
    # Ground line
    ax.add_line(Line2D([-0.8, 10.2], [0, 0], color="#15803D", lw=1.6, zorder=8))
    ax.text(-0.65, 0.45, "TN ±0.00", fontsize=6.0, color="#15803D", fontweight="bold", va="bottom", zorder=9)

    cx = 3.2  # borehole axis (in local x units)
    # Drilled hole
    ax.add_patch(Rectangle((cx - 0.55, _zy(fg.drilling_depth_m)), 1.10, fg.drilling_depth_m, fc="#E7E5E4", ec="#57534E", lw=1.0, zorder=2))
    # Gravel pack
    ax.add_patch(Rectangle((cx - 0.45, _zy(fg.drilling_depth_m)), 0.90, fg.drilling_depth_m, fc="#FDE68A", ec="none", zorder=3))
    # Cement seal top 0..10 m
    seal_bottom = min(10.0, fg.water_table_depth_m - 5.0)
    ax.add_patch(Rectangle((cx - 0.45, _zy(seal_bottom)), 0.90, seal_bottom, fc="#94A3B8", ec="#475569", lw=0.7, hatch="///", zorder=4))
    # PVC casing
    ax.add_patch(Rectangle((cx - 0.24, _zy(fg.drilling_depth_m)), 0.48, fg.drilling_depth_m, fc="#FFFFFF", ec="#1D4ED8", lw=1.2, zorder=5))
    # Screen slots
    y_scr_top = _zy(fg.screen_top_m)
    y_scr_bot = _zy(fg.screen_bottom_m)
    ax.add_patch(Rectangle((cx - 0.24, y_scr_bot), 0.48, y_scr_top - y_scr_bot, fc="#DBEAFE", ec="#1D4ED8", lw=1.0, hatch="---", zorder=5))
    # Bottom plug
    ax.add_patch(Rectangle((cx - 0.24, _zy(fg.drilling_depth_m)), 0.48, 1.5, fc="#64748B", ec="#334155", lw=0.6, zorder=6))
    # Water table
    wt_y = _zy(fg.water_table_depth_m)
    ax.add_line(Line2D([-0.6, 10.1], [wt_y, wt_y], color="#0284C7", lw=1.1, ls="--", zorder=7))
    ax.add_patch(MplPolygon([(0.0, wt_y), (0.55, wt_y), (0.275, wt_y - 0.9)], closed=True, fc="#0284C7", ec="none", zorder=8))
    ax.text(5.15, wt_y + 0.9, f"Niveau statique estimé ≈ {fg.water_table_depth_m:.0f} m", fontsize=5.8, color="#0369A1", fontweight="bold", ha="left", va="bottom", zorder=9)
    # Pump + riser
    pump_top = min(fg.screen_bottom_m + 2.0, fg.drilling_depth_m - 3.0)
    pump_bot = pump_top + 4.0
    ax.add_patch(Rectangle((cx - 0.18, _zy(pump_bot)), 0.36, 4.0, fc="#0F172A", ec="#020617", lw=0.8, zorder=7))
    ax.add_line(Line2D([cx, cx], [_zy(pump_top), 1.0], color="#334155", lw=1.8, zorder=6))
    ax.add_line(Line2D([cx + 0.17, cx + 0.34], [_zy(pump_top), 0.6], color="#DC2626", lw=0.8, ls=":", zorder=6))
    ax.text(cx + 0.55, _zy((pump_top + pump_bot) / 2), "Pompe immergée inox\n"
            f"{fg.pump_power_kw:.1f} kW — {fg.pump_flow_m3h:.1f} m³/h\nHMT {fg.pump_head_m:.0f} mCE\n(≈ {pump_top:.0f} m)",
            fontsize=5.7, color="#0F172A", va="center", ha="left", zorder=9,
            bbox=dict(fc="#FFFFFF", ec="#475569", lw=0.5, pad=0.25, alpha=0.95))
    # Headworks: protection slab & cap
    ax.add_patch(Rectangle((cx - 2.0, 0.0), 4.0, 0.45, fc="#CBD5E1", ec="#334155", lw=0.9, hatch="///", zorder=6))
    ax.add_patch(Rectangle((cx - 0.65, 0.45), 1.30, 0.55, fc="#64748B", ec="#0F172A", lw=0.8, zorder=7))
    ax.add_patch(Rectangle((cx - 0.18, 0.45), 0.36, 0.55, fc="#F8FAFC", ec="#0F172A", lw=0.4, zorder=8))
    ax.annotate(
        f"Dalle BA {2*fg.protection_radius_m:.0f}×{2*fg.protection_radius_m:.0f} m + capot métallique cadenassé",
        xy=(cx - 1.3, 0.45), xytext=(cx - 2.0, 3.6),
        fontsize=5.6, color="#334155", ha="left", va="center",
        arrowprops=dict(arrowstyle="-|>", color="#475569", lw=0.7), zorder=9,
    )
    # Discharge pipe at head
    ax.annotate("", xy=(cx + 2.9, 0.95), xytext=(cx, 0.95),
                arrowprops=dict(arrowstyle="-|>", color="#1D4ED8", lw=1.6), zorder=8)
    ax.text(cx + 3.0, 1.25, "Départ PEHD Ø63\nvers collecteur citernes", fontsize=5.5, color="#1D4ED8", fontweight="bold", va="bottom", zorder=9)

    # Callouts (all on the right-hand side, vertically spaced)
    ax.annotate("Cimentation annulaire\n(0 → 10 m)",
                xy=(cx + 0.45, -seal_bottom / 2), xytext=(5.15, -4.2),
                fontsize=5.6, color="#334155", ha="left", va="center",
                arrowprops=dict(arrowstyle="-|>", color="#475569", lw=0.7), zorder=9)
    ax.annotate("Massif filtrant\ngravier 3/8", xy=(cx + 0.45, -17), xytext=(5.15, -17),
                fontsize=5.6, color="#92400E", ha="left", va="center",
                arrowprops=dict(arrowstyle="-|>", color="#A16207", lw=0.7), zorder=9)
    ax.annotate(f"Forage Ø {fg.drilling_diameter_mm} mm\nTubage PVC Ø {fg.casing_diameter_mm} mm",
                xy=(cx + 0.24, -28), xytext=(5.15, -29),
                fontsize=5.6, color="#1E3A8A", ha="left", va="center",
                arrowprops=dict(arrowstyle="-|>", color="#475569", lw=0.7), zorder=9)
    ax.annotate(f"Crépines {fg.screen_top_m:.0f} → {fg.screen_bottom_m:.0f} m", xy=(cx + 0.24, -58), xytext=(5.15, -58),
                fontsize=5.6, color="#1D4ED8", ha="left", va="center",
                arrowprops=dict(arrowstyle="-|>", color="#1D4ED8", lw=0.7), zorder=9)
    # Depth dimension
    ax.annotate("", xy=(0.25, _zy(fg.drilling_depth_m)), xytext=(0.25, 0.0),
                arrowprops=dict(arrowstyle="<->", color="#0F172A", lw=0.9), zorder=9)
    ax.text(0.10, _zy(fg.drilling_depth_m) / 2 - 1.0, f"Profondeur\n{fg.drilling_depth_m:.0f} m", fontsize=5.8, color="#0F172A",
            rotation=90, ha="right", va="center", zorder=9)

    # ---------- RIGHT: HYDRAULIC SCHEMATIC ----------
    axh.set_xlim(0, 13.0)
    axh.set_ylim(0, 13.2)
    axh.set_title("SCHÉMA HYDRAULIQUE — FORAGE → CITERNES", fontsize=9.4, fontweight="bold", color="#0F172A", pad=10)

    tank_lookup = {t.id: t for t in project.water_tanks}
    conn_ids = fg.tank_ids or [t.id for t in project.water_tanks]
    conn_tanks = [tank_lookup[tid] for tid in conn_ids if tid in tank_lookup]
    conn_cap = sum(t.capacity_m3 for t in conn_tanks)

    # Well node
    axh.add_patch(Circle((1.55, 6.6), 0.72, fc="#FEF08A", ec="#854D0E", lw=1.6, zorder=5))
    axh.add_patch(Circle((1.55, 6.6), 0.34, fc="#FFFFFF", ec="#854D0E", lw=1.0, zorder=6))
    axh.plot([1.55, 1.55], [5.88, 7.32], color="#854D0E", lw=1.0, zorder=6)
    axh.plot([0.83, 2.27], [6.6, 6.6], color="#854D0E", lw=1.0, zorder=6)
    axh.text(1.55, 7.55, f"FORAGE {fg.id}", ha="center", va="bottom", fontsize=7.0, fontweight="bold", color="#854D0E")
    axh.text(1.55, 5.55, f"{fg.drilling_depth_m:.0f} m — Ø {fg.drilling_diameter_mm} mm\nPompe {fg.pump_power_kw:.1f} kW / {fg.pump_flow_m3h:.1f} m³/h",
             ha="center", va="top", fontsize=5.9, color="#334155")
    # Pump indicator
    axh.add_patch(Rectangle((1.36, 6.40), 0.38, 0.40, fc="#0F172A", ec="#020617", lw=0.6, zorder=7))

    # Electrical cabinet
    axh.add_patch(Rectangle((0.45, 1.0), 2.2, 1.15, fc="#E2E8F0", ec="#334155", lw=1.0, zorder=5))
    axh.text(1.55, 1.575, "Armoire électrique\n+ sondes de niveau", ha="center", va="center", fontsize=5.8, color="#0F172A", zorder=6)
    axh.annotate("", xy=(1.20, 5.75), xytext=(1.20, 2.20),
                 arrowprops=dict(arrowstyle="<->", color="#DC2626", lw=0.9, ls="--"), zorder=4)
    axh.text(1.08, 3.95, "Alimentation\n+ protection\nmanque d'eau", ha="right", va="center", fontsize=5.2, color="#B91C1C")
    axh.text(3.95, 8.35, f"Tranchée + câble 4×4 mm² : {fg.electrical_cable_length_m:.0f} m", fontsize=5.4, color="#64748B", ha="right", va="center")

    # Manifold and piping
    mx, my = 4.15, 6.6
    axh.add_line(Line2D([2.27, mx], [my, my], color="#1D4ED8", lw=2.0, zorder=3))
    axh.add_patch(Rectangle((mx - 0.22, my - 0.22), 0.44, 0.44, fc="#DBEAFE", ec="#1D4ED8", lw=1.0, zorder=5))
    axh.text(mx, my + 0.45, "Collecteur", ha="center", va="bottom", fontsize=5.6, color="#1D4ED8", fontweight="bold")
    # Flow meter on main
    axh.add_patch(Circle((3.15, my), 0.22, fc="#FFFFFF", ec="#1D4ED8", lw=0.9, zorder=6))
    axh.text(3.15, my - 0.42, "Compteur", ha="center", va="top", fontsize=5.1, color="#1D4ED8")

    def _valve(x: float, y: float, color: str = "#1D4ED8", horizontal: bool = True) -> None:
        s = 0.16
        if horizontal:
            axh.add_patch(MplPolygon([(x - s, y - s), (x - s, y + s), (x, y)], closed=True, fc="#FFFFFF", ec=color, lw=0.8, zorder=7))
            axh.add_patch(MplPolygon([(x + s, y - s), (x + s, y + s), (x, y)], closed=True, fc="#FFFFFF", ec=color, lw=0.8, zorder=7))
        else:
            axh.add_patch(MplPolygon([(x - s, y - s), (x + s, y - s), (x, y)], closed=True, fc="#FFFFFF", ec=color, lw=0.8, zorder=7))
            axh.add_patch(MplPolygon([(x - s, y + s), (x + s, y + s), (x, y)], closed=True, fc="#FFFFFF", ec=color, lw=0.8, zorder=7))

    # Tank positions
    tank_positions = {"incendie": (10.25, 9.0, "#FECACA", "#B91C1C"), "aep": (10.25, 3.6, "#BFDBFE", "#1D4ED8")}
    for t in conn_tanks:
        tx, ty, fc_t, ec_t = tank_positions.get(t.purpose, (10.25, 6.3, "#E2E8F0", "#475569"))
        axh.add_patch(Rectangle((tx - 1.65, ty - 1.10), 3.30, 2.20, fc=fc_t, ec=ec_t, lw=1.4, hatch="++", zorder=4))
        axh.add_patch(Rectangle((tx - 1.45, ty - 0.90), 3.0 - 0.4, 1.80, fc="none", ec=ec_t, lw=0.8, ls="--", zorder=5))
        short = "INCENDIE" if t.purpose == "incendie" else ("AEP" if t.purpose == "aep" else t.purpose.upper())
        axh.text(tx + 0.20, ty + 0.18, f"CITERNE {short}\n{t.capacity_m3:.0f} m³", ha="center", va="center",
                 fontsize=6.8, fontweight="bold", color=ec_t, zorder=9,
                 bbox=dict(fc="#FFFFFF", ec="none", pad=0.22, alpha=0.94))
        # float valve inside tank (near top)
        axh.add_patch(Circle((tx - 1.15, ty + 0.55), 0.14, fc="#FFFFFF", ec=ec_t, lw=0.8, zorder=8))
        axh.plot([tx - 1.15, tx - 0.85], [ty + 0.55, ty + 0.72], color=ec_t, lw=0.7, zorder=8)
        # Inlet label below the tank
        axh.text(tx, ty - 1.38, "Robinet à flotteur (arrêt niveau max)", ha="center", va="top", fontsize=5.1, color=ec_t, zorder=9,
                 bbox=dict(fc="#FFFFFF", ec="none", alpha=0.88, pad=0.08))
        # Pipe from manifold to tank
        inlet_y = ty
        axh.add_line(Line2D([mx, mx], [my, inlet_y], color="#1D4ED8", lw=1.8, zorder=2))
        axh.add_line(Line2D([mx, tx - 1.65], [inlet_y, inlet_y], color="#1D4ED8", lw=1.8, zorder=2))
        _valve(mx, (my + inlet_y) / 2, horizontal=False)
        _valve(6.20, inlet_y, horizontal=True)
        axh.add_patch(Circle((tx - 1.65, inlet_y), 0.07, fc="#1D4ED8", ec="#1D4ED8", zorder=6))
        axh.text(6.30, inlet_y + 0.16, f"PEHD Ø63 PN16 → {t.capacity_m3:.0f} m³", fontsize=5.2, color="#1D4ED8", ha="left", va="bottom")
        # outlet to building
        if t.purpose == "incendie":
            axh.annotate("", xy=(tx + 2.0, ty - 0.2), xytext=(tx + 1.65, ty - 0.2),
                         arrowprops=dict(arrowstyle="-|>", color=ec_t, lw=1.3), zorder=6)
            axh.text(tx + 2.05, ty - 0.2, "Réseau\nincendie", fontsize=5.2, color=ec_t, va="center", ha="left", fontweight="bold")
        else:
            axh.annotate("", xy=(tx + 2.0, ty + 0.2), xytext=(tx + 1.65, ty + 0.2),
                         arrowprops=dict(arrowstyle="-|>", color=ec_t, lw=1.3), zorder=6)
            axh.text(tx + 2.05, ty + 0.2, "Bâtiment\n(AEP)", fontsize=5.2, color=ec_t, va="center", ha="left", fontweight="bold")

    # Bypass between tanks
    if len(conn_tanks) >= 2:
        axh.add_line(Line2D([12.45, 12.45], [8.2, 4.3], color="#7C3AED", lw=1.2, ls=":", zorder=3))
        ant = dict(arrowstyle="-|>", color="#7C3AED", lw=1.0, ls=":")
        axh.annotate("", xy=(12.45, 9.0 - 0.9), xytext=(12.45, 8.2), arrowprops=ant, zorder=5)
        axh.annotate("", xy=(12.45, 3.6 + 0.9), xytext=(12.45, 4.3), arrowprops=ant, zorder=5)
        axh.text(12.55, 6.25, "By-pass", fontsize=5.3, color="#6D28D9", rotation=90, ha="center", va="center", fontweight="bold")

    # Chlorination injection on AEP line
    if fg.disinfection:
        axh.add_patch(Rectangle((4.25, 2.75), 1.45, 0.9, fc="#DCFCE7", ec="#15803D", lw=1.0, zorder=6))
        axh.text(4.975, 3.20, "Chloration\npompe doseuse", ha="center", va="center", fontsize=5.3, color="#14532D", fontweight="bold", zorder=7)
        axh.annotate("", xy=(5.70, 3.6), xytext=(5.70, 3.20), arrowprops=dict(arrowstyle="-|>", color="#15803D", lw=1.0), zorder=7)
        axh.text(5.80, 2.83, "Injection AEP", fontsize=5.0, color="#15803D", ha="left", va="top")

    # Bottom summary band
    axh.text(6.5, 0.35,
             f"Remplissage automatique des {len(conn_tanks)} citernes ({conn_cap:.0f} m³) par robinets à flotteur — "
             f"durée théorique {report.forage_fill_time_h:.1f} h à {fg.pump_flow_m3h:.1f} m³/h — "
             f"réseau public ADE conservé en secours",
             ha="center", va="center", fontsize=5.9, color="#1E293B",
             bbox=dict(fc="#F8FAFC", ec="#CBD5E1", lw=0.6, pad=0.35))

    fig.text(0.5, 0.018,
             f"{project.meta.project_name} ({project.meta.project_code}) — Forage artésien {fg.id} : Ø {fg.drilling_diameter_mm} mm, "
             f"{fg.drilling_depth_m:.0f} m, tubage PVC Ø {fg.casing_diameter_mm} mm, pompe {fg.pump_power_kw:.1f} kW / {fg.pump_flow_m3h:.1f} m³/h / HMT {fg.pump_head_m:.0f} m — "
             f"Nappe estimée {fg.water_table_depth_m:.0f} m — X {fg.x:.2f} / Y {fg.y:.2f} — Zone de protection R {fg.protection_radius_m:.1f} m",
             ha="center", va="bottom", fontsize=5.9, color="#334155")
    fig.subplots_adjust(left=0.025, right=0.975, top=0.92, bottom=0.10, wspace=0.05)
    fig.savefig(out_svg, format="svg")
    fig.savefig(out_png, format="png", dpi=170)
    plt.close(fig)
    return True


def render_coupe_aa(
    project: ProjectSpec,
    report: ValidationReport,
    out_svg: Path,
    out_png: Path,
) -> None:
    """Render schematic architectural/structural Cross-Section A-A."""
    b_left, _, b_right, _ = _project_bounds(project)
    b_width = max(4.0, b_right - b_left)

    fig, ax = plt.subplots(figsize=(10.5, 6.5), dpi=160)
    ax.set_aspect("equal")
    ax.axis("off")

    # Ground line & foundation
    fd = project.meta.foundation_depth_m
    plinth = project.meta.ground_plinth_m
    ax.add_line(Line2D([b_left - 1.5, b_right + 0.3], [0.0, 0.0], color="#15803D", lw=1.6, zorder=4))
    ax.add_patch(Rectangle((b_left - 2.5, -fd - 0.5), b_width + 6.0, fd + 0.5, fc="#F5F5F4", ec="none", zorder=0))

    # Footings under grid X axes
    for ax_x in project.grid.axes_x:
        if b_left - 0.3 <= ax_x <= b_right + 0.3:
            ax.add_patch(Rectangle((ax_x - 0.65, -fd), 1.30, 0.40, fc="#64748B", ec="#0F172A", lw=0.9, zorder=2))
            ax.add_patch(Rectangle((ax_x - 0.15, -fd + 0.40), 0.30, fd - 0.40 + plinth, fc="#94A3B8", ec="#0F172A", lw=0.8, zorder=2))
    # Longrine + Soubassement plinth
    ax.add_patch(Rectangle((b_left, -0.35), b_width, 0.35, fc="#94A3B8", ec="#0F172A", lw=0.9, zorder=3))
    if plinth > 0.01:
        ax.add_patch(Rectangle((b_left, 0.0), b_width, plinth, fc="#CBD5E1", ec="#0F172A", lw=0.9, zorder=3))
        ax.text(b_right + 0.45, -0.12, "TN ±0.00 m", va="top", fontsize=6.6, color="#15803D", fontweight="bold")

    # Floors stacked above plinth
    cur_z = plinth
    above = [f for f in project.floors if f.level >= 0]
    for f in above:
        h = f.height_m
        slab_t = 0.25 if f.slab_type == "corps_creux_20_5" else 0.20
        # Exterior cut walls
        ax.add_patch(Rectangle((b_left, cur_z), 0.30, h - slab_t, fc="#475569", ec="#0F172A", lw=0.9, zorder=3))
        ax.add_patch(Rectangle((b_right - 0.30, cur_z), 0.30, h - slab_t, fc="#475569", ec="#0F172A", lw=0.9, zorder=3))
        # Interior space & label
        ax.add_patch(Rectangle((b_left + 0.30, cur_z), b_width - 0.60, h - slab_t, fc="#FFFFFF", ec="none", zorder=2))
        # Internal partition cut walls aligned to interior axes_x
        for ax_x in project.grid.axes_x[1:-1]:
            if b_left + 0.5 < ax_x < b_right - 0.5:
                ax.add_patch(Rectangle((ax_x - 0.05, cur_z), 0.10, h - slab_t, fc="#CBD5E1", ec="#334155", lw=0.6, zorder=3))
        ax.text((b_left + b_right) / 2, cur_z + (h - slab_t) / 2, f"{f.name_fr}\n(HSP = {h - slab_t:.2f} m)",
                ha="center", va="center", fontsize=8, fontweight="bold", color="#334155",
                bbox=dict(fc="#FFFFFF", ec="none", alpha=0.85, pad=0.2), zorder=5)
        # Slab
        ax.add_patch(Rectangle((b_left, cur_z + h - slab_t), b_width, slab_t, fc="#64748B", ec="#0F172A", lw=1.0, hatch="///", zorder=4))
        # Level marker
        ax.text(b_right + 0.45, cur_z, f"+{cur_z:.2f} m", va="center", fontsize=7.5, color="#1D4ED8", fontweight="bold")
        cur_z += h

    # Roof terrace waterproofing & slope layer + Acrotere / Parapet wall
    ax.add_patch(Rectangle((b_left + 0.15, cur_z), b_width - 0.30, 0.12, fc="#FDE68A", ec="#B45309", lw=0.7, zorder=4))
    ax.add_patch(Rectangle((b_left, cur_z), 0.15, 0.60, fc="#475569", ec="#0F172A", lw=0.9, zorder=4))
    ax.add_patch(Rectangle((b_right - 0.15, cur_z), 0.15, 0.60, fc="#475569", ec="#0F172A", lw=0.9, zorder=4))
    ax.text(b_right + 0.45, cur_z, f"+{cur_z:.2f} m (Terrasse)", va="center", fontsize=7.5, color="#1D4ED8", fontweight="bold")
    ax.text(b_right + 0.45, cur_z + 0.60, f"+{cur_z + 0.60:.2f} m (Acrotère)", va="center", fontsize=7.5, color="#0F172A")

    _draw_dim_line(ax, b_left - 0.6, 0.0, b_left - 0.6, cur_z + 0.60, f"H. Totale = {cur_z + 0.60:.2f} m", offset=-0.35)
    # Draw Ancrage dimension line without rotated text colliding with TN ±0.00
    anc_x = b_left - 0.95
    ax.add_line(Line2D([anc_x, anc_x], [-fd, 0.0], color="#64748B", lw=0.75, zorder=7))
    for ty in (-fd, 0.0):
        ax.add_line(Line2D([b_left - 0.65, anc_x - 0.12], [ty, ty], color="#CBD5E1", lw=0.5, zorder=6))
        ax.add_line(Line2D([anc_x - 0.08, anc_x + 0.08], [ty - 0.08, ty + 0.08], color="#64748B", lw=1.0, zorder=7))
    ax.text(anc_x - 0.18, -fd * 0.5, f"Ancrage\n-{fd:.2f} m", ha="right", va="center", fontsize=6.2, color="#475569", zorder=8)
    ax.set_xlim(b_left - 2.4, b_right + 3.6)
    ax.set_ylim(-fd - 4.9, cur_z + 1.5)
    _y0c = _draw_cartouche(ax, project, report, "COUPE SCHÉMATIQUE A-A", b_left - 1.4, -fd - 0.5, b_width + 3.8)
    if _y0c - 0.3 < ax.get_ylim()[0]:
        ax.set_ylim(_y0c - 0.3, ax.get_ylim()[1])
    fig.tight_layout(pad=0.4)
    fig.savefig(out_svg, format="svg")
    fig.savefig(out_png, format="png", dpi=160)
    plt.close(fig)


def render_facade_principale(
    project: ProjectSpec,
    report: ValidationReport,
    out_svg: Path,
    out_png: Path,
) -> None:
    """Render Front Elevation (Façade Principale - South street side) projected from actual openings."""
    fx0, _, fx1, _ = _project_bounds(project)
    above = [f for f in project.floors if f.level >= 0]

    fig, ax = plt.subplots(figsize=(10.5, 6.2), dpi=160)
    ax.set_aspect("equal")
    ax.axis("off")

    # Ground line + Soubassement plinth
    ax.add_line(Line2D([fx0 - 1.0, fx1 + 1.0], [0.0, 0.0], color="#0F172A", lw=1.8, zorder=5))
    plinth = project.meta.ground_plinth_m

    cur_z = plinth
    xs0 = [r.x for r in above[0].rooms if r.room_type not in ("cour_houch", "puits_lumiere", "terrasse")]
    x2s0 = [r.x2 for r in above[0].rooms if r.room_type not in ("cour_houch", "puits_lumiere", "terrasse")]
    if plinth > 0.01 and xs0:
        ax.add_patch(Rectangle((min(xs0), 0.0), max(x2s0) - min(xs0), plinth, fc="#CBD5E1", ec="#0F172A", lw=1.0, zorder=2))

    for f in above:
        h = f.height_m
        xs = [r.x for r in f.rooms if r.room_type not in ("cour_houch", "puits_lumiere", "terrasse")]
        x2s = [r.x2 for r in f.rooms if r.room_type not in ("cour_houch", "puits_lumiere", "terrasse")]
        if not xs:
            cur_z += h
            continue
        f_min_x, f_max_x = min(xs), max(x2s)
        wall_fc = "#F8FAFC" if f.level > 0 else "#F1F5F9"
        ax.add_patch(Rectangle((f_min_x, cur_z), f_max_x - f_min_x, h, fc=wall_fc, ec="#0F172A", lw=1.1, zorder=1))
        ax.add_line(Line2D([f_min_x, f_max_x], [cur_z + h - 0.20, cur_z + h - 0.20], color="#CBD5E1", lw=0.8, zorder=2))

        min_y = min(r.y for r in f.rooms if r.room_type not in ("cour_houch", "puits_lumiere", "terrasse", "balcon"))
        for win in f.windows:
            if win.orientation == "H" and abs(win.y - min_y) <= 0.35:
                ax.add_patch(Rectangle((win.x - win.width_m / 2, cur_z + win.sill_height_m), win.width_m, win.height_m,
                                       fc="#BAE6FD", ec="#0F172A", lw=1.0, zorder=3))
                # Roller shutter box (caisson volet roulant) + sill
                ax.add_patch(Rectangle((win.x - win.width_m / 2, cur_z + win.sill_height_m + win.height_m), win.width_m, 0.22,
                                       fc="#E2E8F0", ec="#334155", lw=0.7, zorder=3))
                ax.add_line(Line2D([win.x, win.x], [cur_z + win.sill_height_m, cur_z + win.sill_height_m + win.height_m],
                                   color="#0F172A", lw=0.7, zorder=4))

        for d in f.doors:
            if d.orientation == "H" and abs(d.y - min_y) <= 0.35 and d.kind in ("entree", "garage", "balcon"):
                if d.kind == "garage":
                    dh = 2.50
                elif d.kind == "entree" and f.height_m >= 4.5 and d.width_m >= 1.8:
                    dh = 2.70
                else:
                    dh = 2.20
                fc_d = "#94A3B8" if d.kind == "garage" else ("#BAE6FD" if d.kind == "balcon" else "#78350F")
                # Garage door starts at ground 0.00; entry door sits at cur_z with front steps
                z_base = 0.0 if d.kind == "garage" else cur_z
                ax.add_patch(Rectangle((d.x - d.width_m / 2, z_base), d.width_m, dh, fc=fc_d, ec="#0F172A", lw=1.0, zorder=3))
                if d.kind == "balcon":
                    ax.add_line(Line2D([d.x, d.x], [z_base, z_base + dh], color="#0F172A", lw=0.8, zorder=4))
                elif d.kind == "entree" and d.width_m >= 1.6:
                    ax.add_line(Line2D([d.x, d.x], [z_base, z_base + dh], color="#FDE68A", lw=0.8, zorder=4))
                if d.kind == "entree" and f.level == 0 and plinth > 0.05:
                    # 2 entry steps
                    ax.add_patch(Rectangle((d.x - d.width_m / 2 - 0.15, 0.0), d.width_m + 0.30, plinth * 0.5, fc="#94A3B8", ec="#0F172A", lw=0.7, zorder=4))
                    ax.add_patch(Rectangle((d.x - d.width_m / 2 - 0.05, plinth * 0.5), d.width_m + 0.10, plinth * 0.5, fc="#CBD5E1", ec="#0F172A", lw=0.7, zorder=4))

        # Balconies railing with vertical bars (garde-corps barreaudé)
        for r in f.rooms:
            if r.room_type == "balcon" and r.y <= min_y + 0.5:
                ax.add_patch(Rectangle((r.x, cur_z), r.w, 1.05, fc="#E0F2FE", ec="#0F172A", lw=1.0, alpha=0.45, zorder=5))
                n_bars = max(4, int(r.w / 0.25))
                for bi in range(1, n_bars):
                    bx = r.x + bi * (r.w / n_bars)
                    ax.add_line(Line2D([bx, bx], [cur_z, cur_z + 1.05], color="#334155", lw=0.6, zorder=6))

        ax.text(f_max_x + 0.35, cur_z, f"+{cur_z:.2f} m", va="center", fontsize=7.0, color="#1D4ED8", fontweight="bold")
        cur_z += h

    # Acrotere cornice + couvertine
    if xs0:
        ax.add_patch(Rectangle((min(xs0), cur_z), max(x2s0) - min(xs0), 0.60, fc="#E2E8F0", ec="#0F172A", lw=1.1, zorder=2))
        ax.add_patch(Rectangle((min(xs0) - 0.06, cur_z + 0.55), max(x2s0) - min(xs0) + 0.12, 0.08, fc="#64748B", ec="#0F172A", lw=0.8, zorder=3))
        ax.text(max(x2s0) + 0.35, cur_z + 0.60, f"+{cur_z + 0.60:.2f} m", va="center", fontsize=7.0, color="#0F172A", fontweight="bold")

    ax.set_xlim(fx0 - 1.4, fx1 + 2.5)
    ax.set_ylim(-4.4, cur_z + 1.3)
    _y0c = _draw_cartouche(ax, project, report, "FAÇADE PRINCIPALE (SUD)", fx0 - 1.0, 0.0, (fx1 - fx0) + 2.8)
    if _y0c - 0.3 < ax.get_ylim()[0]:
        ax.set_ylim(_y0c - 0.3, ax.get_ylim()[1])
    fig.tight_layout(pad=0.4)
    fig.savefig(out_svg, format="svg")
    fig.savefig(out_png, format="png", dpi=160)
    plt.close(fig)


def render_dxf(project: ProjectSpec, report: ValidationReport, geoms: list[FloorGeometry], out_dxf: Path) -> None:
    """Export complete multi-floor layered AutoCAD DXF drawing + site block with water tanks."""
    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.M
    msp = doc.modelspace()

    layers = [
        ("01_TERRAIN_LIMITES", 3),   # Green
        ("02_AXES_TRAME", 1),        # Red
        ("03_POTEAUX", 7),           # White/Black
        ("04_MURS_EXT", 4),          # Cyan
        ("05_MURS_INT", 5),          # Blue
        ("06_OUVERTURES", 2),        # Yellow
        ("07_ESCALIERS", 6),         # Magenta
        ("08_COTATIONS", 8),         # Dark Gray
        ("09_TEXTES", 7),            # White/Black
        ("10_CITERNES_EAU", 5),      # Blue
        ("11_FORAGE_EAU", 30),       # Orange
        ("12_MUR_CLOTURE", 32),      # Green
    ]
    for name, color in layers:
        if name not in doc.layers:
            doc.layers.add(name, color=color)

    pw, pd = project.plot.width_m, project.plot.depth_m
    col_w_cm, col_h_cm = project.grid.column_size_cm or report.recommended_column_cm
    cw, ch = col_w_cm / 100.0, col_h_cm / 100.0

    bounds_list = [_floor_bounds(project, g.floor) for g in geoms]
    block_w = max((b[2] - b[0] for b in bounds_list), default=20.0)
    block_w = max(block_w, 12.0)
    cursor_x = 0.0

    for idx, fgeom in enumerate(geoms):
        floor = fgeom.floor
        bx0, by0, bx1, by1 = bounds_list[idx]
        bw_i, bh_i = bx1 - bx0, by1 - by0
        ox = cursor_x - bx0
        oy = -by0

        # Building footprint frame (drawing is centred on the built volume)
        msp.add_lwpolyline(
            [(ox + bx0, oy + by0), (ox + bx1, oy + by0), (ox + bx1, oy + by1), (ox + bx0, oy + by1)],
            close=True,
            dxfattribs={"layer": "01_TERRAIN_LIMITES"},
        )

        # Axes
        for ix, ax_x in enumerate(project.grid.axes_x):
            msp.add_line((ox + ax_x, oy + by0 - 0.8), (ox + ax_x, oy + by1 + 0.8), dxfattribs={"layer": "02_AXES_TRAME"})
            msp.add_text(_axis_label_x(ix), height=0.25, dxfattribs={"layer": "02_AXES_TRAME"}).set_placement(
                (ox + ax_x, oy + by1 + 1.05), align=TextEntityAlignment.MIDDLE_CENTER
            )
        for iy, ax_y in enumerate(project.grid.axes_y):
            msp.add_line((ox + bx0 - 0.8, oy + ax_y), (ox + bx1 + 0.8, oy + ax_y), dxfattribs={"layer": "02_AXES_TRAME"})
            msp.add_text(_axis_label_y(iy), height=0.25, dxfattribs={"layer": "02_AXES_TRAME"}).set_placement(
                (ox + bx0 - 1.05, oy + ax_y), align=TextEntityAlignment.MIDDLE_CENTER
            )

        # Walls
        for w_list, layer_name in ((fgeom.exterior_walls, "04_MURS_EXT"), (fgeom.interior_walls, "05_MURS_INT")):
            for w in w_list:
                ht = w.thickness_m / 2.0
                for s, e in split_wall_by_openings(w, floor.doors, floor.windows):
                    if w.orientation == "H":
                        pts = [(ox + s, oy + w.y1 - ht), (ox + e, oy + w.y1 - ht), (ox + e, oy + w.y1 + ht), (ox + s, oy + w.y1 + ht)]
                    else:
                        pts = [(ox + w.x1 - ht, oy + s), (ox + w.x1 + ht, oy + s), (ox + w.x1 + ht, oy + e), (ox + w.x1 - ht, oy + e)]
                    msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": layer_name})

        # Columns
        for cx, cy in fgeom.active_columns:
            pts = [
                (ox + cx - cw / 2, oy + cy - ch / 2),
                (ox + cx + cw / 2, oy + cy - ch / 2),
                (ox + cx + cw / 2, oy + cy + ch / 2),
                (ox + cx - cw / 2, oy + cy + ch / 2),
            ]
            msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": "03_POTEAUX"})

        # Windows & doors
        for win in floor.windows:
            hw = win.width_m / 2.0
            if win.orientation == "H":
                msp.add_line((ox + win.x - hw, oy + win.y), (ox + win.x + hw, oy + win.y), dxfattribs={"layer": "06_OUVERTURES"})
            else:
                msp.add_line((ox + win.x, oy + win.y - hw), (ox + win.x, oy + win.y + hw), dxfattribs={"layer": "06_OUVERTURES"})

        for d in floor.doors:
            hw = d.width_m / 2.0
            if d.orientation == "H":
                msp.add_line((ox + d.x - hw, oy + d.y), (ox + d.x + hw, oy + d.y), dxfattribs={"layer": "06_OUVERTURES"})
            else:
                msp.add_line((ox + d.x, oy + d.y - hw), (ox + d.x, oy + d.y + hw), dxfattribs={"layer": "06_OUVERTURES"})

        # Stairs
        for st in floor.stairs:
            st_pts = [
                (ox + st.x, oy + st.y),
                (ox + st.x + st.w, oy + st.y),
                (ox + st.x + st.w, oy + st.y + st.h),
                (ox + st.x, oy + st.y + st.h),
            ]
            msp.add_lwpolyline(st_pts, close=True, dxfattribs={"layer": "07_ESCALIERS"})
            if st.kind == "deux_volees":
                half_steps = max(3, st.num_steps // 2)
                if st.w >= st.h:
                    landing = min(max(0.95, st.flight_width_m), st.w * 0.32)
                    flight_len = max(0.8, st.w - landing)
                    dx = flight_len / half_steps
                    mid_y = st.y + st.h / 2.0
                    msp.add_line((ox + st.x, oy + mid_y), (ox + st.x + flight_len, oy + mid_y), dxfattribs={"layer": "07_ESCALIERS"})
                    msp.add_line((ox + st.x + flight_len, oy + st.y), (ox + st.x + flight_len, oy + st.y + st.h), dxfattribs={"layer": "07_ESCALIERS"})
                    for i in range(1, half_steps):
                        tx = st.x + i * dx
                        msp.add_line((ox + tx, oy + st.y), (ox + tx, oy + st.y + st.h), dxfattribs={"layer": "07_ESCALIERS"})
                else:
                    landing = min(max(0.95, st.flight_width_m), st.h * 0.32)
                    flight_len = max(0.8, st.h - landing)
                    dy = flight_len / half_steps
                    mid_x = st.x + st.w / 2.0
                    msp.add_line((ox + mid_x, oy + st.y), (ox + mid_x, oy + st.y + flight_len), dxfattribs={"layer": "07_ESCALIERS"})
                    msp.add_line((ox + st.x, oy + st.y + flight_len), (ox + st.x + st.w, oy + st.y + flight_len), dxfattribs={"layer": "07_ESCALIERS"})
                    for i in range(1, half_steps):
                        ty = st.y + i * dy
                        msp.add_line((ox + st.x, oy + ty), (ox + st.x + st.w, oy + ty), dxfattribs={"layer": "07_ESCALIERS"})
            else:
                n = st.num_steps
                if st.w >= st.h:
                    dx = st.w / n
                    for i in range(1, n):
                        msp.add_line((ox + st.x + i * dx, oy + st.y), (ox + st.x + i * dx, oy + st.y + st.h), dxfattribs={"layer": "07_ESCALIERS"})
                else:
                    dy = st.h / n
                    for i in range(1, n):
                        msp.add_line((ox + st.x, oy + st.y + i * dy), (ox + st.x + st.w, oy + st.y + i * dy), dxfattribs={"layer": "07_ESCALIERS"})

        # Room labels & block title
        for r in floor.rooms:
            msp.add_text(
                f"{r.name_fr} ({r.area_m2:.1f} m2)",
                height=0.22,
                dxfattribs={"layer": "09_TEXTES"},
            ).set_placement((ox + r.x + r.w / 2, oy + r.y + r.h / 2), align=TextEntityAlignment.MIDDLE_CENTER)

        msp.add_text(
            f"{project.meta.project_name} - {floor.name_fr}",
            height=0.38,
            dxfattribs={"layer": "09_TEXTES"},
        ).set_placement((ox + bx0 + bw_i / 2, oy + by0 - 1.3), align=TextEntityAlignment.MIDDLE_CENTER)

        cursor_x += block_w + 8.0

    # ---- Site block (plan de masse) after floor blocks ----
    sx = cursor_x
    msp.add_lwpolyline(
        [(sx, 0), (sx + pw, 0), (sx + pw, pd), (sx, pd)],
        close=True,
        dxfattribs={"layer": "01_TERRAIN_LIMITES"},
    )
    # Setback envelope
    sb = project.plot.setbacks
    msp.add_lwpolyline(
        [(sx + sb.west, sb.south), (sx + pw - sb.east, sb.south), (sx + pw - sb.east, pd - sb.north), (sx + sb.west, pd - sb.north)],
        close=True,
        dxfattribs={"layer": "01_TERRAIN_LIMITES"},
    )
    # Building footprint (RDC outline + rooms)
    rdc_geom = next((g for g in geoms if g.floor.level == 0), geoms[0])
    rb = _floor_bounds(project, rdc_geom.floor)
    msp.add_lwpolyline(
        [(sx + rb[0], rb[1]), (sx + rb[2], rb[1]), (sx + rb[2], rb[3]), (sx + rb[0], rb[3])],
        close=True,
        dxfattribs={"layer": "04_MURS_EXT"},
    )
    for r in rdc_geom.floor.rooms:
        msp.add_lwpolyline(
            [(sx + r.x, r.y), (sx + r.x2, r.y), (sx + r.x2, r.y2), (sx + r.x, r.y2)],
            close=True,
            dxfattribs={"layer": "05_MURS_INT"},
        )
    msp.add_text(
        f"SALLE DES FETES R+1 - Emprise {report.footprint_area_m2:.2f} m2 ({rb[2]-rb[0]:.2f} x {rb[3]-rb[1]:.2f} m)",
        height=0.45,
        dxfattribs={"layer": "09_TEXTES"},
    ).set_placement((sx + (rb[0] + rb[2]) / 2, (rb[1] + rb[3]) / 2), align=TextEntityAlignment.MIDDLE_CENTER)

    # Water tanks
    for t in project.water_tanks:
        msp.add_lwpolyline(
            [(sx + t.x, t.y), (sx + t.x2, t.y), (sx + t.x2, t.y2), (sx + t.x, t.y2)],
            close=True,
            dxfattribs={"layer": "10_CITERNES_EAU"},
        )
        msp.add_lwpolyline(
            [(sx + t.x + t.wall_thickness_m, t.y + t.wall_thickness_m),
             (sx + t.x2 - t.wall_thickness_m, t.y + t.wall_thickness_m),
             (sx + t.x2 - t.wall_thickness_m, t.y2 - t.wall_thickness_m),
             (sx + t.x + t.wall_thickness_m, t.y2 - t.wall_thickness_m)],
            close=True,
            dxfattribs={"layer": "10_CITERNES_EAU"},
        )
        msp.add_lwpolyline(
            [(sx + t.x2 - 1.25, t.y2 - 1.15), (sx + t.x2 - 0.55, t.y2 - 1.15),
             (sx + t.x2 - 0.55, t.y2 - 0.45), (sx + t.x2 - 1.25, t.y2 - 0.45)],
            close=True,
            dxfattribs={"layer": "10_CITERNES_EAU"},
        )
        msp.add_text(
            f"CITERNE {t.purpose.upper()} {t.capacity_m3:.0f} m3 ({t.width_m:.2f}x{t.depth_m:.2f} m)",
            height=0.42,
            dxfattribs={"layer": "10_CITERNES_EAU"},
        ).set_placement((sx + (t.x + t.x2) / 2, t.y2 + 1.0), align=TextEntityAlignment.MIDDLE_CENTER)

    # Artesian well + piping to tanks
    if project.forage is not None:
        fg = project.forage
        fx, fy = fg.x, fg.y
        pr = fg.protection_radius_m
        msp.add_lwpolyline(
            [(sx + fx - pr, fy - pr), (sx + fx + pr, fy - pr), (sx + fx + pr, fy + pr), (sx + fx - pr, fy + pr)],
            close=True,
            dxfattribs={"layer": "11_FORAGE_EAU"},
        )
        msp.add_circle((sx + fx, fy), 0.95, dxfattribs={"layer": "11_FORAGE_EAU"})
        msp.add_circle((sx + fx, fy), 0.45, dxfattribs={"layer": "11_FORAGE_EAU"})
        msp.add_line((sx + fx - 0.95, fy), (sx + fx + 0.95, fy), dxfattribs={"layer": "11_FORAGE_EAU"})
        msp.add_line((sx + fx, fy - 0.95), (sx + fx, fy + 0.95), dxfattribs={"layer": "11_FORAGE_EAU"})
        xm = fx - 3.5
        msp.add_lwpolyline([(sx + fx, fy), (sx + xm, fy)], dxfattribs={"layer": "11_FORAGE_EAU"})
        for t in project.water_tanks:
            if fg.tank_ids and t.id not in fg.tank_ids:
                continue
            ty_mid = t.y + t.depth_m / 2
            msp.add_lwpolyline([(sx + xm, fy), (sx + xm, ty_mid), (sx + t.x2, ty_mid)], dxfattribs={"layer": "11_FORAGE_EAU"})
        msp.add_text(
            f"FORAGE ARTESIEN {fg.id} - Ø{fg.drilling_diameter_mm} mm - {fg.drilling_depth_m:.0f} m - {fg.pump_flow_m3h:.1f} m3/h - pompe {fg.pump_power_kw:.1f} kW",
            height=0.40,
            dxfattribs={"layer": "11_FORAGE_EAU"},
        ).set_placement((sx + fx + 1.4, fy + 0.4), align=TextEntityAlignment.MIDDLE_LEFT)

    # Perimeter closure wall (mur de clôture)
    wall_h = float(project.plot.perimeter_wall_height_m)
    if wall_h > 0.05:
        wall_t = float(project.plot.perimeter_wall_thickness_m)
        gate_w = float(project.plot.perimeter_gate_width_m)
        gx0, gx1 = pw / 2.0 - gate_w / 2.0, pw / 2.0 + gate_w / 2.0
        wall_runs = [
            [(sx, 0.0), (sx + gx0, 0.0)],
            [(sx + gx1, 0.0), (sx + pw, 0.0)],
            [(sx, pd), (sx + pw, pd)],
            [(sx, 0.0), (sx, pd)],
            [(sx + pw, 0.0), (sx + pw, pd)],
        ]
        for run in wall_runs:
            msp.add_lwpolyline(run, dxfattribs={"layer": "12_MUR_CLOTURE"})
        # Gate posts + opening
        for gxp in (gx0, gx1):
            msp.add_lwpolyline(
                [(sx + gxp - 0.25, -0.25), (sx + gxp + 0.25, -0.25),
                 (sx + gxp + 0.25, 0.25), (sx + gxp - 0.25, 0.25)],
                close=True,
                dxfattribs={"layer": "12_MUR_CLOTURE"},
            )
        msp.add_text(
            f"MUR DE CLOTURE h={wall_h:.2f} m - ep. {wall_t * 100:.0f} cm - lineaire {2 * (pw + pd) - gate_w:.2f} ml - portail {gate_w:.2f} m",
            height=0.55,
            dxfattribs={"layer": "12_MUR_CLOTURE"},
        ).set_placement((sx + pw * 0.67, pd - 2.0), align=TextEntityAlignment.MIDDLE_CENTER)

    msp.add_text(
        f"PLAN DE MASSE - Terrain {pw:.0f}x{pd:.0f} m ({report.plot_area_m2:.0f} m2) - {report.water_tank_count} citernes / {report.water_tank_capacity_m3:.0f} m3",
        height=0.70,
        dxfattribs={"layer": "09_TEXTES"},
    ).set_placement((sx + pw / 2, -3.0), align=TextEntityAlignment.MIDDLE_CENTER)

    doc.saveas(out_dxf)


def render_all_drawings(project: ProjectSpec, report: ValidationReport, out_dir: Path) -> RenderedDrawings:
    """Render complete architectural & structural drawing set into out_dir."""
    out_dir.mkdir(parents=True, exist_ok=True)
    geoms = [extract_floor_geometry(project, f) for f in project.floors]

    floor_svgs: dict[int, Path] = {}
    floor_pngs: dict[int, Path] = {}
    coffrage_svgs: dict[int, Path] = {}
    coffrage_pngs: dict[int, Path] = {}

    for fgeom in geoms:
        lv = fgeom.floor.level
        slug = "rdc" if lv == 0 else (f"ss_{abs(lv)}" if lv < 0 else f"etage_{lv}")
        f_svg = out_dir / f"plan_{slug}.svg"
        f_png = out_dir / f"plan_{slug}.png"
        render_floor_plan(project, report, fgeom, f_svg, f_png)
        floor_svgs[lv] = f_svg
        floor_pngs[lv] = f_png

        c_svg = out_dir / f"coffrage_{slug}.svg"
        c_png = out_dir / f"coffrage_{slug}.png"
        render_coffrage_plan(project, report, fgeom, c_svg, c_png)
        coffrage_svgs[lv] = c_svg
        coffrage_pngs[lv] = c_png

    rdc_geom = next((g for g in geoms if g.floor.level == 0), geoms[0])
    pm_svg = out_dir / "plan_de_masse.svg"
    pm_png = out_dir / "plan_de_masse.png"
    render_plan_de_masse(project, report, rdc_geom, pm_svg, pm_png)

    cp_svg = out_dir / "coupe_aa.svg"
    cp_png = out_dir / "coupe_aa.png"
    render_coupe_aa(project, report, cp_svg, cp_png)

    fc_svg = out_dir / "facade_principale.svg"
    fc_png = out_dir / "facade_principale.png"
    render_facade_principale(project, report, fc_svg, fc_png)

    tank_svg: Path | None = None
    tank_png: Path | None = None
    if project.water_tanks:
        tank_svg = out_dir / "detail_citernes.svg"
        tank_png = out_dir / "detail_citernes.png"
        if not render_tank_detail(project, report, tank_svg, tank_png):
            tank_svg, tank_png = None, None

    forage_svg: Path | None = None
    forage_png: Path | None = None
    if project.forage is not None:
        forage_svg = out_dir / "detail_forage.svg"
        forage_png = out_dir / "detail_forage.png"
        if not render_forage_detail(project, report, forage_svg, forage_png):
            forage_svg, forage_png = None, None

    dxf_path = out_dir / f"{project.meta.project_code}_plans.dxf"
    render_dxf(project, report, geoms, dxf_path)

    return RenderedDrawings(
        dxf_path=dxf_path,
        floor_svgs=floor_svgs,
        floor_pngs=floor_pngs,
        coffrage_svgs=coffrage_svgs,
        coffrage_pngs=coffrage_pngs,
        plan_masse_svg=pm_svg,
        plan_masse_png=pm_png,
        coupe_svg=cp_svg,
        coupe_png=cp_png,
        facade_svg=fc_svg,
        facade_png=fc_png,
        tank_detail_svg=tank_svg,
        tank_detail_png=tank_png,
        forage_detail_svg=forage_svg,
        forage_detail_png=forage_png,
    )
