"""Shared Shapely-based architectural geometry extraction (walls, openings, columns, beams).

Used identically by validator, CAD renderer, and BOQ calculator so drawing and quantities never diverge.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from shapely.geometry import LineString, MultiLineString, Polygon, box
from shapely.ops import linemerge, unary_union

from .schemas import (
    ENCLOSED_ROOM_TYPES,
    DoorSpec,
    FloorSpec,
    ProjectSpec,
    RoomSpec,
    WindowSpec,
)


@dataclass(frozen=True)
class WallSegment:
    x1: float
    y1: float
    x2: float
    y2: float
    orientation: str  # "H" or "V"
    is_exterior: bool
    thickness_m: float

    @property
    def length_m(self) -> float:
        return abs(self.x2 - self.x1) + abs(self.y2 - self.y1)

    @property
    def coord(self) -> float:
        """Constant coordinate (y if H, x if V)."""
        return self.y1 if self.orientation == "H" else self.x1

    @property
    def span(self) -> tuple[float, float]:
        if self.orientation == "H":
            return (min(self.x1, self.x2), max(self.x1, self.x2))
        return (min(self.y1, self.y2), max(self.y1, self.y2))


@dataclass(frozen=True)
class FloorGeometry:
    floor: FloorSpec
    enclosed_union: object
    exterior_walls: list[WallSegment]
    interior_walls: list[WallSegment]
    active_columns: list[tuple[float, float]]
    beam_segments: list[tuple[float, float, float, float]]


def room_box(r: RoomSpec) -> Polygon:
    return box(r.x, r.y, r.x2, r.y2)


def _extract_orthogonal_segments(geom) -> list[tuple[float, float, float, float, str]]:
    """Decompose a Shapely boundary/line geometry into merged orthogonal (x1, y1, x2, y2, 'H'|'V') segments."""
    if geom.is_empty:
        return []
    raw_lines: list[LineString] = []

    def _collect(g):
        if g.is_empty:
            return
        gtype = g.geom_type
        if gtype == "LineString":
            coords = list(g.coords)
            for a, b in zip(coords[:-1], coords[1:]):
                if abs(a[0] - b[0]) > 1e-6 or abs(a[1] - b[1]) > 1e-6:
                    raw_lines.append(LineString([a, b]))
        elif gtype in ("MultiLineString", "GeometryCollection"):
            for sub in g.geoms:
                _collect(sub)
        elif gtype == "Polygon":
            _collect(g.exterior)
            for interior in g.interiors:
                _collect(interior)
        elif gtype == "MultiPolygon":
            for p in g.geoms:
                _collect(p)

    _collect(geom)
    if not raw_lines:
        return []

    merged = linemerge(MultiLineString(raw_lines))
    merged_list = list(merged.geoms) if merged.geom_type == "MultiLineString" else [merged]

    segments: list[tuple[float, float, float, float, str]] = []
    for line in merged_list:
        coords = list(line.coords)
        # Split into straight orthogonal runs
        i = 0
        while i < len(coords) - 1:
            x1, y1 = round(coords[i][0], 5), round(coords[i][1], 5)
            j = i + 1
            dx0 = round(coords[j][0] - x1, 5)
            dy0 = round(coords[j][1] - y1, 5)
            orient = "H" if abs(dy0) <= 1e-4 else "V"
            while j + 1 < len(coords):
                nx, ny = round(coords[j + 1][0], 5), round(coords[j + 1][1], 5)
                if orient == "H" and abs(ny - y1) <= 1e-4:
                    j += 1
                elif orient == "V" and abs(nx - x1) <= 1e-4:
                    j += 1
                else:
                    break
            x2, y2 = round(coords[j][0], 5), round(coords[j][1], 5)
            if orient == "H":
                segments.append((min(x1, x2), y1, max(x1, x2), y1, "H"))
            else:
                segments.append((x1, min(y1, y2), x1, max(y1, y2), "V"))
            i = j
    return segments


def _merge_collinear_segments(
    segs: Iterable[tuple[float, float, float, float, str]],
) -> list[tuple[float, float, float, float, str]]:
    """Merge overlapping or touching collinear H/V segments."""
    buckets: dict[tuple[str, float], list[tuple[float, float]]] = {}
    for x1, y1, x2, y2, orient in segs:
        if orient == "H":
            key = ("H", round(y1, 4))
            buckets.setdefault(key, []).append((min(x1, x2), max(x1, x2)))
        else:
            key = ("V", round(x1, 4))
            buckets.setdefault(key, []).append((min(y1, y2), max(y1, y2)))

    out: list[tuple[float, float, float, float, str]] = []
    for (orient, c), spans in sorted(buckets.items()):
        spans.sort()
        cur_s, cur_e = spans[0]
        for s, e in spans[1:]:
            if s <= cur_e + 1e-4:
                cur_e = max(cur_e, e)
            else:
                if cur_e - cur_s > 1e-3:
                    if orient == "H":
                        out.append((cur_s, c, cur_e, c, "H"))
                    else:
                        out.append((c, cur_s, c, cur_e, "V"))
                cur_s, cur_e = s, e
        if cur_e - cur_s > 1e-3:
            if orient == "H":
                out.append((cur_s, c, cur_e, c, "H"))
            else:
                out.append((c, cur_s, c, cur_e, "V"))
    return out


def extract_floor_geometry(project: ProjectSpec, floor: FloorSpec) -> FloorGeometry:
    """Extract exterior/interior walls, structural columns, and beams for a floor."""
    enclosed_rooms = [r for r in floor.rooms if r.room_type in ENCLOSED_ROOM_TYPES]
    if not enclosed_rooms:
        return FloorGeometry(floor, Polygon(), [], [], [], [])

    enclosed_polys = [room_box(r) for r in enclosed_rooms]
    enclosed_union = unary_union(enclosed_polys)

    # Exterior walls = perimeter of enclosed footprint (including courtyard/shaft walls)
    ext_raw = _extract_orthogonal_segments(enclosed_union.boundary)
    ext_merged = _merge_collinear_segments(ext_raw)
    ext_walls = [
        WallSegment(x1, y1, x2, y2, orient, True, project.meta.ext_wall_thickness_m)
        for x1, y1, x2, y2, orient in ext_merged
    ]

    # Interior walls = shared edges between enclosed rooms (excluding perimeter)
    int_segs: list[tuple[float, float, float, float, str]] = []
    for i in range(len(enclosed_polys)):
        for j in range(i + 1, len(enclosed_polys)):
            inter = enclosed_polys[i].intersection(enclosed_polys[j])
            if not inter.is_empty and inter.length > 0.05:
                int_segs.extend(_extract_orthogonal_segments(inter))
    int_merged = _merge_collinear_segments(int_segs)
    int_walls = [
        WallSegment(x1, y1, x2, y2, orient, False, project.meta.int_wall_thickness_m)
        for x1, y1, x2, y2, orient in int_merged
    ]

    # Active columns: grid intersections that touch or lie within 0.35m of enclosed or balcony slabs
    slab_rooms = [r for r in floor.rooms if r.room_type in ENCLOSED_ROOM_TYPES or r.room_type == "balcon"]
    slab_union = unary_union([room_box(r) for r in slab_rooms]) if slab_rooms else enclosed_union
    slab_buffered = slab_union.buffer(0.35)

    omitted = set(project.grid.omitted_columns)
    active_cols: list[tuple[float, float]] = []
    active_set: set[tuple[int, int]] = set()
    for ix, ax in enumerate(project.grid.axes_x):
        for iy, ay in enumerate(project.grid.axes_y):
            if (ix, iy) in omitted:
                continue
            from shapely.geometry import Point

            if slab_buffered.contains(Point(ax, ay)):
                active_cols.append((ax, ay))
                active_set.add((ix, iy))

    # Beams along grid lines connecting adjacent active columns passing over/near slab
    beam_segments: list[tuple[float, float, float, float]] = []
    for iy, ay in enumerate(project.grid.axes_y):
        xs_on_line = [
            project.grid.axes_x[ix]
            for ix in range(len(project.grid.axes_x))
            if (ix, iy) in active_set
        ]
        for a, b in zip(xs_on_line[:-1], xs_on_line[1:]):
            mid = LineString([(a, ay), (b, ay)])
            if slab_buffered.contains(mid) or slab_union.intersects(mid):
                beam_segments.append((a, ay, b, ay))

    for ix, ax in enumerate(project.grid.axes_x):
        ys_on_line = [
            project.grid.axes_y[iy]
            for iy in range(len(project.grid.axes_y))
            if (ix, iy) in active_set
        ]
        for a, b in zip(ys_on_line[:-1], ys_on_line[1:]):
            mid = LineString([(ax, a), (ax, b)])
            if slab_buffered.contains(mid) or slab_union.intersects(mid):
                beam_segments.append((ax, a, ax, b))

    return FloorGeometry(
        floor=floor,
        enclosed_union=enclosed_union,
        exterior_walls=ext_walls,
        interior_walls=int_walls,
        active_columns=active_cols,
        beam_segments=beam_segments,
    )


def split_wall_by_openings(
    wall: WallSegment,
    doors: list[DoorSpec],
    windows: list[WindowSpec],
    tol: float = 0.08,
) -> list[tuple[float, float]]:
    """Return remaining solid intervals [(s, e), ...] along the wall after subtracting openings."""
    s0, e0 = wall.span
    cuts: list[tuple[float, float]] = []

    for op in [*doors, *windows]:
        if op.orientation != wall.orientation:
            continue
        op_const = op.y if wall.orientation == "H" else op.x
        if abs(op_const - wall.coord) > tol:
            continue
        op_pos = op.x if wall.orientation == "H" else op.y
        c_s = max(s0, op_pos - op.width_m / 2.0)
        c_e = min(e0, op_pos + op.width_m / 2.0)
        if c_e > c_s + 1e-4:
            cuts.append((c_s, c_e))

    if not cuts:
        return [(s0, e0)]

    cuts.sort()
    solids: list[tuple[float, float]] = []
    cur = s0
    for c_s, c_e in cuts:
        if c_s > cur + 1e-3:
            solids.append((cur, c_s))
        cur = max(cur, c_e)
    if e0 > cur + 1e-3:
        solids.append((cur, e0))
    return solids
