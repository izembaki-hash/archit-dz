"""Regulatory, geometric, and preliminary structural validator (Algerian CNOA / RPA 2024 / CBA 93 / DTR)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from shapely.geometry import Point, box as shapely_box
from shapely.ops import unary_union

from .algeria_data import get_wilaya
from .geometry_utils import extract_floor_geometry, room_box
from .schemas import (
    ENCLOSED_ROOM_TYPES,
    HABITABLE_DAYLIGHT_REQUIRED,
    ProjectSpec,
    RoomSpec,
)


@dataclass
class AuditIssue:
    severity: str  # "ERROR", "WARNING", "INFO"
    code: str
    message_fr: str
    message_ar: str
    floor_level: int | None = None


@dataclass
class ValidationReport:
    is_valid: bool
    wilaya_info: dict[str, Any]
    rpa2024_zone: str
    climate_zone: str
    plot_area_m2: float
    footprint_area_m2: float
    total_shob_m2: float
    total_habitable_m2: float
    ces_actual: float
    cos_actual: float
    total_height_m: float
    recommended_column_cm: tuple[int, int]
    water_tank_count: int = 0
    water_tank_capacity_m3: float = 0.0
    forage_count: int = 0
    forage_depth_m: float = 0.0
    forage_flow_m3h: float = 0.0
    forage_pump_kw: float = 0.0
    forage_fill_time_h: float = 0.0
    forage_connected_tanks: int = 0
    perimeter_wall_height_m: float = 0.0
    perimeter_wall_thickness_m: float = 0.0
    perimeter_wall_length_m: float = 0.0
    perimeter_wall_area_m2: float = 0.0
    perimeter_gate_width_m: float = 0.0
    issues: list[AuditIssue] = field(default_factory=list)

    @property
    def errors(self) -> list[AuditIssue]:
        return [i for i in self.issues if i.severity == "ERROR"]

    @property
    def warnings(self) -> list[AuditIssue]:
        return [i for i in self.issues if i.severity == "WARNING"]


MIN_ROOM_SPECS: dict[str, tuple[float, float]] = {
    # room_type: (min_area_m2, min_side_m)
    "sejour": (15.0, 3.10),
    "salon_hotes": (12.0, 2.90),
    "chambre": (9.0, 2.50),
    "suite_parentale": (12.0, 2.80),
    "cuisine": (6.5, 2.00),
    "sechoir": (2.0, 1.00),
    "sdb": (2.8, 1.40),
    "wc": (1.0, 0.85),
    "couloir": (1.0, 1.05),
    "garage": (13.5, 2.65),
}


def compute_recommended_column_cm(
    num_above_ground: int, rpa_zone: str, max_floor_height_m: float = 3.20
) -> tuple[int, int]:
    """Preliminary column sizing per RPA 2024 / CBA 93 rules of thumb."""
    high_seismic = rpa_zone in {"III", "IV", "V", "VI"}
    if num_above_ground <= 1:
        base = (30, 30) if high_seismic else (25, 25)
    elif num_above_ground == 2:
        base = (30, 30)
    elif num_above_ground == 3:
        base = (35, 35) if high_seismic else (30, 30)
    elif num_above_ground == 4:
        base = (40, 40) if high_seismic else (35, 35)
    else:
        base = (45, 45) if high_seismic else (40, 40)

    if max_floor_height_m >= 4.5:
        min_tall = 40 if (high_seismic or num_above_ground >= 3) else 35
        return (max(base[0], min_tall), max(base[1], min_tall))
    return base


def validate_project(project: ProjectSpec) -> ValidationReport:
    """Run full architectural, urbanistic, geometric, and seismic validation."""
    issues: list[AuditIssue] = []

    wilaya_info = get_wilaya(project.meta.wilaya)
    rpa_zone = project.meta.rpa2024_zone or wilaya_info["typical_rpa2024_zone"]
    climate_zone = project.meta.climate_zone or wilaya_info["climate_zone"]

    if project.meta.rpa2024_zone is None:
        issues.append(
            AuditIssue(
                "INFO",
                "RPA_AUTO",
                f"Zone sismique déduite par défaut ({rpa_zone}) pour {wilaya_info['name_fr']}. Vérifier l'Annexe A du RPA 2024 pour la commune '{project.meta.commune}'.",
                f"تم اعتماد المنطقة الزلزالية الافتراضية ({rpa_zone}) لولاية {wilaya_info['name_ar']}. يُرجى التحقق من الملحق A لمعيار RPA 2024 للبلدية.",
            )
        )

    if project.meta.soil_class == "S5":
        issues.append(
            AuditIssue(
                "WARNING",
                "RPA_SOIL_S5",
                "Sol classé S5 (RPA 2024 : site instable ou liquéfiable). Étude géotechnique approfondie et fondations spéciales obligatoires.",
                "التربة مصنفة S5 حسب RPA 2024 (تربة غير مستقرة). دراسة جيوتقنية معمقة وأساسات خاصة إلزامية.",
            )
        )

    # Urbanism metrics: Plot, CES, COS, Height, Setbacks
    plot_area = round(project.plot.width_m * project.plot.depth_m, 2)
    rdc_floor = next((f for f in project.floors if f.level == 0), project.floors[0])
    footprint_area = rdc_floor.enclosed_area_m2
    above_ground_floors = [f for f in project.floors if f.level >= 0]
    total_shob = round(sum(f.enclosed_area_m2 for f in above_ground_floors), 2)
    # Surface habitable (hors garage, débarras, et déduction ~12% pour épaisseur murs/cloisons)
    hab_raw = sum(
        r.area_m2
        for f in above_ground_floors
        for r in f.rooms
        if r.room_type in ENCLOSED_ROOM_TYPES - {"garage", "debarras"}
    )
    total_habitable = round(hab_raw * 0.88, 2)

    ces_actual = round(footprint_area / plot_area, 3) if plot_area > 0 else 0.0
    cos_actual = round(total_shob / plot_area, 3) if plot_area > 0 else 0.0

    # Height: plinth + sum of above-ground floor heights + 0.60m parapet/acrotere
    total_height = round(project.meta.ground_plinth_m + sum(f.height_m for f in above_ground_floors) + 0.60, 2)

    if ces_actual > project.plot.ces_max + 1e-6:
        issues.append(
            AuditIssue(
                "ERROR",
                "CES_EXCEEDED",
                f"CES dépassé : {ces_actual:.3f} > max autorisé {project.plot.ces_max:.3f} (emprise {footprint_area} m² / terrain {plot_area} m²).",
                f"تجاوز معامل شغل الأرضية CES: {ces_actual:.3f} أكبر من المسموح {project.plot.ces_max:.3f}.",
            )
        )

    if cos_actual > project.plot.cos_max + 1e-6:
        issues.append(
            AuditIssue(
                "ERROR",
                "COS_EXCEEDED",
                f"COS dépassé : {cos_actual:.3f} > max autorisé {project.plot.cos_max:.3f} (SHOB {total_shob} m² / terrain {plot_area} m²).",
                f"تجاوز معامل استغلال الأرض COS: {cos_actual:.3f} أكبر من المسموح {project.plot.cos_max:.3f}.",
            )
        )

    if total_height > project.plot.max_height_m + 1e-6:
        issues.append(
            AuditIssue(
                "ERROR",
                "HEIGHT_EXCEEDED",
                f"Hauteur totale {total_height} m dépasse le gabarit POS autorisé ({project.plot.max_height_m} m).",
                f"الارتفاع الكلي {total_height} م يتجاوز الحد القانوني ({project.plot.max_height_m} م).",
            )
        )

    # Structural column sizing & spans
    num_above = len(above_ground_floors)
    max_floor_h = max((f.height_m for f in above_ground_floors), default=3.20)
    rec_col = compute_recommended_column_cm(num_above, rpa_zone, max_floor_h)
    actual_col = project.grid.column_size_cm or rec_col
    if actual_col[0] < rec_col[0] or actual_col[1] < rec_col[1]:
        issues.append(
            AuditIssue(
                "ERROR",
                "COLUMN_UNDERSIZED",
                f"Section poteaux {actual_col[0]}x{actual_col[1]} cm insuffisante pour R+{max(0, num_above - 1)} en zone {rpa_zone} (min recommandé {rec_col[0]}x{rec_col[1]} cm).",
                f"مقطع الأعمدة {actual_col[0]}x{actual_col[1]} سم غير كافٍ لـ R+{max(0, num_above - 1)} في المنطقة الزلزالية {rpa_zone}.",
            )
        )

    if num_above >= 4 and rpa_zone in {"III", "IV", "V", "VI"}:
        issues.append(
            AuditIssue(
                "WARNING",
                "RPA_VOILES_REQUIRED",
                f"Bâtiment R+{num_above - 1} en zone sismique {rpa_zone} : système de contreventement mixte (portiques + voiles en béton armé) exigé par le RPA 2024.",
                f"بناية R+{num_above - 1} في المنطقة {rpa_zone}: نظام تثبيت مختلط بجدران مسلحة (Voiles) مطلوب وفق RPA 2024.",
            )
        )

    max_span_x = max(b - a for a, b in zip(project.grid.axes_x[:-1], project.grid.axes_x[1:]))
    max_span_y = max(b - a for a, b in zip(project.grid.axes_y[:-1], project.grid.axes_y[1:]))
    max_span = round(max(max_span_x, max_span_y), 2)
    if max_span > 7.5:
        issues.append(
            AuditIssue(
                "ERROR",
                "SPAN_TOO_LARGE",
                f"Portée maximale de trame {max_span} m > 7.50 m : nécessite un dimensionnement spécial (dalle pleine ou précontrainte).",
                f"أكبر بحر إنشائي {max_span} م يتجاوز 7.50 م ويتطلب دراسة إنشائية خاصة.",
            )
        )
    elif max_span > 5.0 and not all(
        f.slab_type in ("corps_creux_20_5", "dalle_pleine") for f in above_ground_floors
    ):
        issues.append(
            AuditIssue(
                "WARNING",
                "SPAN_HEAVY_SLAB",
                f"Portée maximale {max_span} m > 5.00 m : privilégier un plancher corps creux 20+5 cm.",
                f"البحر الإنشائي {max_span} م يتجاوز 5.00 م: يُنصح ببلاطة 20+5 سم.",
            )
        )

    # Buildable envelope bounds
    sb = project.plot.setbacks
    min_bx = sb.west
    max_bx = project.plot.width_m - sb.east
    min_by = sb.south
    max_by = project.plot.depth_m - sb.north

    # RDC enclosed footprint union (used for underground tank clash checks)
    rdc_enclosed_union = None
    rdc_enclosed_polys = [
        room_box(r)
        for r in rdc_floor.rooms
        if r.room_type in ENCLOSED_ROOM_TYPES
    ]
    if rdc_enclosed_polys:
        rdc_enclosed_union = unary_union(rdc_enclosed_polys)

    # Per-floor checks
    for floor in project.floors:
        lv = floor.level
        # 1. Plot & setback containment
        for r in floor.rooms:
            if r.room_type in {"cour_houch", "terrasse"}:
                # Courtyard/terrace still must lie within the plot
                if r.x < -1e-4 or r.y < -1e-4 or r.x2 > project.plot.width_m + 1e-4 or r.y2 > project.plot.depth_m + 1e-4:
                    issues.append(
                        AuditIssue(
                            "ERROR",
                            "OUT_OF_PLOT",
                            f"Pièce '{r.name_fr}' dépasse les limites du terrain.",
                            f"الفضاء '{r.name_ar or r.name_fr}' يتجاوز حدود قطعة الأرض.",
                            lv,
                        )
                    )
                continue

            if r.room_type == "balcon":
                # Balconies may overhang front/street setback up to 1.20m if outside plot boundary is respected
                if r.x < -1e-4 or r.y < -1e-4 or r.x2 > project.plot.width_m + 1e-4 or r.y2 > project.plot.depth_m + 1e-4:
                    issues.append(
                        AuditIssue(
                            "ERROR",
                            "BALCON_OUT_OF_PLOT",
                            f"Balcon '{r.name_fr}' sort des limites de la parcelle.",
                            f"الشرفة '{r.name_fr}' تخرج عن حدود القطعة.",
                            lv,
                        )
                    )
                continue

            if r.x < min_bx - 1e-4 or r.x2 > max_bx + 1e-4 or r.y < min_by - 1e-4 or r.y2 > max_by + 1e-4:
                issues.append(
                    AuditIssue(
                        "ERROR",
                        "SETBACK_VIOLATION",
                        f"Pièce '{r.name_fr}' viole les reculs réglementaires (zone constructible X:[{min_bx:.2f},{max_bx:.2f}], Y:[{min_by:.2f},{max_by:.2f}]).",
                        f"الغرفة '{r.name_ar or r.name_fr}' تخالف الارتدادات القانونية.",
                        lv,
                    )
                )

        # 2. Room overlaps
        polys = [(r, room_box(r)) for r in floor.rooms]
        for i in range(len(polys)):
            r1, p1 = polys[i]
            for j in range(i + 1, len(polys)):
                r2, p2 = polys[j]
                inter = p1.intersection(p2)
                if not inter.is_empty and inter.area > 0.01:
                    issues.append(
                        AuditIssue(
                            "ERROR",
                            "ROOM_OVERLAP",
                            f"Chevauchement détecté entre '{r1.name_fr}' et '{r2.name_fr}' ({inter.area:.2f} m²).",
                            f"تداخل هندسي بين '{r1.name_fr}' و '{r2.name_fr}' بمساحة {inter.area:.2f} م².",
                            lv,
                        )
                    )

        # 3. Minimum room dimensions & areas
        for r in floor.rooms:
            if r.room_type in MIN_ROOM_SPECS:
                min_a, min_s = MIN_ROOM_SPECS[r.room_type]
                if r.area_m2 + 1e-4 < min_a:
                    issues.append(
                        AuditIssue(
                            "WARNING",
                            "MIN_AREA",
                            f"'{r.name_fr}' ({r.area_m2} m²) inférieure au minimum recommandé ({min_a} m²).",
                            f"مساحة '{r.name_ar or r.name_fr}' ({r.area_m2} م²) أقل من الموصى به ({min_a} م²).",
                            lv,
                        )
                    )
                if min(r.w, r.h) + 1e-4 < min_s:
                    issues.append(
                        AuditIssue(
                            "WARNING",
                            "MIN_WIDTH",
                            f"Largeur minimale de '{r.name_fr}' ({min(r.w, r.h):.2f} m) < {min_s:.2f} m.",
                            f"أصغر بُعد لـ '{r.name_ar or r.name_fr}' ({min(r.w, r.h):.2f} م) أقل من {min_s:.2f} م.",
                            lv,
                        )
                    )
            if r.room_type == "puits_lumiere" and (min(r.w, r.h) < 1.80 or r.area_m2 < 3.60):
                issues.append(
                    AuditIssue(
                        "WARNING",
                        "SMALL_LIGHTWELL",
                        f"Puits de lumière '{r.name_fr}' ({r.w}x{r.h} m) trop étroit (recommandé >= 2.00 x 2.00 m pour ventilation/éclairage efficace).",
                        f"المنور '{r.name_fr}' ضيق جداً (يفضل >= 2.00 × 2.00 م للتهوية والإضاءة).",
                        lv,
                    )
                )

        # 4. Extract walls & validate doors/windows placement + daylighting
        fgeom = extract_floor_geometry(project, floor)
        all_walls = fgeom.exterior_walls + fgeom.interior_walls

        def _find_host_wall(op_x: float, op_y: float, op_w: float, orient: str):
            for w in all_walls:
                if w.orientation != orient:
                    continue
                const = op_y if orient == "H" else op_x
                pos = op_x if orient == "H" else op_y
                if abs(const - w.coord) <= 0.08:
                    s, e = w.span
                    if pos - op_w / 2.0 >= s - 0.05 and pos + op_w / 2.0 <= e + 0.05:
                        return w
            return None

        for d in floor.doors:
            if _find_host_wall(d.x, d.y, d.width_m, d.orientation) is None:
                issues.append(
                    AuditIssue(
                        "ERROR",
                        "DOOR_OFF_WALL",
                        f"Porte '{d.id}' en ({d.x}, {d.y}) n'est alignée sur aucun mur porteur/cloison.",
                        f"الباب '{d.id}' عند ({d.x}, {d.y}) لا يقع على أي جدار.",
                        lv,
                    )
                )

        for win in floor.windows:
            host = _find_host_wall(win.x, win.y, win.width_m, win.orientation)
            if host is None:
                issues.append(
                    AuditIssue(
                        "ERROR",
                        "WINDOW_OFF_WALL",
                        f"Fenêtre '{win.id}' en ({win.x}, {win.y}) n'est alignée sur aucun mur.",
                        f"النافذة '{win.id}' عند ({win.x}, {win.y}) لا تقع على أي جدار.",
                        lv,
                    )
                )
            elif not host.is_exterior:
                issues.append(
                    AuditIssue(
                        "ERROR",
                        "WINDOW_INTERIOR_WALL",
                        f"Fenêtre '{win.id}' placée sur une cloison intérieure au lieu d'une façade ou d'un houch.",
                        f"النافذة '{win.id}' موضوعة على جدار داخلي بدلاً من واجهة خارجية أو حوش.",
                        lv,
                    )
                )

        # Daylighting check for habitable rooms + kitchen
        ext_wall_windows = [
            w for w in floor.windows if (_find_host_wall(w.x, w.y, w.width_m, w.orientation) is not None)
        ]
        balcony_doors = [d for d in floor.doors if d.kind == "balcon"]
        for r in floor.rooms:
            if r.room_type not in HABITABLE_DAYLIGHT_REQUIRED:
                continue
            rbox = room_box(r).buffer(0.10)
            has_light = any(rbox.contains(Point(w.x, w.y)) for w in ext_wall_windows) or any(
                rbox.contains(Point(d.x, d.y)) for d in balcony_doors
            )
            if not has_light:
                issues.append(
                    AuditIssue(
                        "WARNING",
                        "NO_DAYLIGHT",
                        f"Pièce '{r.name_fr}' sans fenêtre extérieure ni porte-fenêtre (non conforme DTR C3.31 éclairage/ventilation naturelle).",
                        f"الغرفة '{r.name_ar or r.name_fr}' بدون نافذة خارجية (مخالف لـ DTR C3.31 للإنارة والتهوية).",
                        lv,
                    )
                )

        # 5. Staircase Blondel check
        for st in floor.stairs:
            h_cm = (floor.height_m * 100.0) / st.num_steps
            if not (14.5 <= h_cm <= 19.0):
                issues.append(
                    AuditIssue(
                        "ERROR",
                        "STAIR_STEP_HEIGHT",
                        f"Escalier '{st.id}' : hauteur de marche {h_cm:.1f} cm hors plage confortable (15-18.5 cm) pour hauteur d'étage {floor.height_m} m.",
                        f"الدرج '{st.id}': ارتفاع الدرجة {h_cm:.1f} سم خارج المجال المريح (15-18.5 سم).",
                        lv,
                    )
                )
            # Optimal tread using Blondel 2h + g = 62 cm
            g_cm = 62.0 - 2.0 * h_cm
            blondel = 2.0 * h_cm + g_cm
            if not (59.0 <= blondel <= 65.0):
                issues.append(
                    AuditIssue(
                        "WARNING",
                        "STAIR_BLONDEL",
                        f"Escalier '{st.id}' : vérifier la formule de Blondel (2h+g = {blondel:.1f} cm).",
                        f"الدرج '{st.id}': تحقق من صيغة بلونديل.",
                        lv,
                    )
                )
            if st.flight_width_m < 0.95:
                issues.append(
                    AuditIssue(
                        "WARNING",
                        "STAIR_NARROW",
                        f"Escalier '{st.id}' largeur d'emmarchement {st.flight_width_m:.2f} m < 1.00 m.",
                        f"عرض الدرج '{st.id}' ({st.flight_width_m:.2f} م) ضيق.",
                        lv,
                    )
                )

        # Check slab type vs span
        if max_span > 5.0 and floor.slab_type == "corps_creux_16_4":
            issues.append(
                AuditIssue(
                    "WARNING",
                    "SLAB_16_4_SPAN",
                    f"Plancher '{floor.name_fr}' en 16+4 avec portée de {max_span} m : passer en 20+5 recommandé.",
                    f"بلاطة '{floor.name_fr}' من نوع 16+4 مع بحر {max_span} م: يُفضل الترقية إلى 20+5.",
                    lv,
                )
            )

    # 6. Underground water tanks (citernes) checks
    tank_boxes = []
    for t in project.water_tanks:
        if (
            t.x < -1e-4
            or t.y < -1e-4
            or t.x2 > project.plot.width_m + 1e-4
            or t.y2 > project.plot.depth_m + 1e-4
        ):
            issues.append(
                AuditIssue(
                    "ERROR",
                    "TANK_OUT_OF_PLOT",
                    f"Citerne '{t.id}' dépasse les limites du terrain (X:[{t.x:.2f},{t.x2:.2f}], Y:[{t.y:.2f},{t.y2:.2f}] ; terrain {project.plot.width_m:.2f}×{project.plot.depth_m:.2f} m).",
                    f"الخزان '{t.id}' يتجاوز حدود قطعة الأرض.",
                )
            )
        if t.inner_w_m < 1.0 or t.inner_h_m < 1.0 or t.capacity_m3 <= 0:
            issues.append(
                AuditIssue(
                    "ERROR",
                    "TANK_DIMENSIONS",
                    f"Citerne '{t.id}' : dimensions intérieures utiles insuffisantes ({t.inner_w_m:.2f}×{t.inner_h_m:.2f} m, H utile {t.useful_depth_m:.2f} m).",
                    f"الخزان '{t.id}': الأبعاد الداخلية غير كافية.",
                )
            )
        tbox = shapely_box(t.x, t.y, t.x2, t.y2)
        tank_boxes.append((t, tbox))
        if rdc_enclosed_union is not None and not rdc_enclosed_union.is_empty:
            inter = tbox.intersection(rdc_enclosed_union)
            if not inter.is_empty and inter.area > 0.01:
                issues.append(
                    AuditIssue(
                        "ERROR",
                        "TANK_BUILDING_OVERLAP",
                        f"Citerne '{t.id}' chevauche l'emprise du bâtiment RDC ({inter.area:.2f} m²).",
                        f"الخزان '{t.id}' يتداخل مع مسقط مبنى الطابق الأرضي ({inter.area:.2f} م²).",
                    )
                )

    for i in range(len(tank_boxes)):
        t1, b1 = tank_boxes[i]
        for j in range(i + 1, len(tank_boxes)):
            t2, b2 = tank_boxes[j]
            inter = b1.intersection(b2)
            if not inter.is_empty and inter.area > 0.01:
                issues.append(
                    AuditIssue(
                        "ERROR",
                        "TANK_OVERLAP",
                        f"Citernes '{t1.id}' et '{t2.id}' se chevauchent ({inter.area:.2f} m²).",
                        f"الخزانان '{t1.id}' و '{t2.id}' متداخلان ({inter.area:.2f} م²).",
                    )
                )
            else:
                gap_edges = [
                    max(t2.x - t1.x2, t1.x - t2.x2, 0.0),
                    max(t2.y - t1.y2, t1.y - t2.y2, 0.0),
                ]
                # Distance between axis-aligned rectangles: if separated in X use X gap, else Y gap
                dx_gap = max(t2.x - t1.x2, t1.x - t2.x2)
                dy_gap = max(t2.y - t1.y2, t1.y - t2.y2)
                if dx_gap > 0 and dy_gap > 0:
                    gap = (dx_gap * dx_gap + dy_gap * dy_gap) ** 0.5
                else:
                    gap = max(dx_gap, dy_gap)
                if gap < 1.0 - 1e-6:
                    issues.append(
                        AuditIssue(
                            "WARNING",
                            "TANK_SPACING",
                            f"Entraxe libre entre citernes '{t1.id}' et '{t2.id}' = {gap:.2f} m < 1.00 m (espace de fouille/coffrage insuffisant).",
                            f"المسافة بين الخزانين '{t1.id}' و '{t2.id}' ({gap:.2f} م) أقل من 1.00 م.",
                        )
                    )

    # 6bis. Artesian well (forage) checks
    forage_count = 0
    forage_depth = 0.0
    forage_flow = 0.0
    forage_pump_kw = 0.0
    forage_fill_time = 0.0
    forage_connected = 0
    fg = project.forage
    if fg is not None:
        forage_count = 1
        forage_depth = fg.drilling_depth_m
        forage_flow = fg.pump_flow_m3h
        forage_pump_kw = fg.pump_power_kw
        plot_box = shapely_box(0.0, 0.0, project.plot.width_m, project.plot.depth_m)
        fg_pt = Point(fg.x, fg.y)
        prot = fg_pt.buffer(fg.protection_radius_m, resolution=16)
        if not plot_box.covers(prot):
            issues.append(
                AuditIssue(
                    "ERROR",
                    "FORAGE_OUT_OF_PLOT",
                    f"Forage '{fg.id}' ({fg.x:.2f}, {fg.y:.2f}) ou sa zone de protection R={fg.protection_radius_m:.2f} m sort des limites du terrain.",
                    f"البئر '{fg.id}' أو منطقة حمايته تخرج عن حدود قطعة الأرض.",
                )
            )
        if rdc_enclosed_union is not None and not rdc_enclosed_union.is_empty:
            dist_bldg = fg_pt.distance(rdc_enclosed_union)
            if dist_bldg < max(3.0, fg.protection_radius_m):
                issues.append(
                    AuditIssue(
                        "ERROR",
                        "FORAGE_BUILDING_CLEARANCE",
                        f"Forage '{fg.id}' trop proche du bâtiment ({dist_bldg:.2f} m < {max(3.0, fg.protection_radius_m):.2f} m).",
                        f"البئر '{fg.id}' قريب جداً من المبنى ({dist_bldg:.2f} م).",
                    )
                )
        for t, tbox in tank_boxes:
            if not prot.intersects(tbox):
                dist_t = fg_pt.distance(tbox)
                if dist_t < max(2.0, fg.protection_radius_m):
                    issues.append(
                        AuditIssue(
                            "ERROR",
                            "FORAGE_TANK_CLEARANCE",
                            f"Forage '{fg.id}' trop proche de la citerne '{t.id}' ({dist_t:.2f} m < {max(2.0, fg.protection_radius_m):.2f} m).",
                            f"البئر '{fg.id}' قريب جداً من الخزان '{t.id}' ({dist_t:.2f} م).",
                        )
                    )
            else:
                issues.append(
                    AuditIssue(
                        "ERROR",
                        "FORAGE_TANK_OVERLAP",
                        f"La zone de protection du forage '{fg.id}' chevauche la citerne '{t.id}'.",
                        f"منطقة حماية البئر '{fg.id}' تتداخل مع الخزان '{t.id}'.",
                    )
                )
        tank_map = {t.id: t for t in project.water_tanks}
        if fg.tank_ids:
            unknown = [tid for tid in fg.tank_ids if tid not in tank_map]
            if unknown:
                issues.append(
                    AuditIssue(
                        "ERROR",
                        "FORAGE_UNKNOWN_TANK",
                        f"Forage '{fg.id}' : citerne(s) inconnue(s) {', '.join(unknown)}.",
                        f"البئر '{fg.id}': خزان غير معروف {', '.join(unknown)}.",
                    )
                )
            connected = [tank_map[tid] for tid in fg.tank_ids if tid in tank_map]
        else:
            connected = list(project.water_tanks)
            if not connected:
                issues.append(
                    AuditIssue(
                        "WARNING",
                        "FORAGE_NO_TANK",
                        f"Forage '{fg.id}' sans citerne à alimenter : prévoir au moins une citerne de stockage.",
                        f"البئر '{fg.id}' غير موصول بأي خزان.",
                    )
                )
        forage_connected = len(connected)
        total_conn_cap = sum(t.capacity_m3 for t in connected)
        if fg.pump_flow_m3h > 0:
            forage_fill_time = round(total_conn_cap / fg.pump_flow_m3h, 1)
            if forage_fill_time > 48.0:
                issues.append(
                    AuditIssue(
                        "WARNING",
                        "FORAGE_SLOW_FILL",
                        f"Remplissage des citernes ({total_conn_cap:.0f} m³) en {forage_fill_time:.1f} h avec {fg.pump_flow_m3h:.1f} m³/h (> 48 h).",
                        f"مدة ملء الخزانات ({total_conn_cap:.0f} م³) هي {forage_fill_time:.1f} ساعة (> 48 سا).",
                    )
                )
        if fg.water_table_depth_m >= fg.drilling_depth_m - 5.0:
            issues.append(
                AuditIssue(
                    "ERROR",
                    "FORAGE_DEPTH_INSUFFICIENT",
                    f"Forage '{fg.id}' : profondeur {fg.drilling_depth_m:.1f} m insuffisante pour nappe à {fg.water_table_depth_m:.1f} m (marge mini 5 m).",
                    f"عمق البئر '{fg.id}' ({fg.drilling_depth_m:.1f} م) غير كافٍ لمستوى الماء ({fg.water_table_depth_m:.1f} م).",
                )
            )
        if fg.pump_head_m < fg.water_table_depth_m + 10.0:
            issues.append(
                AuditIssue(
                    "WARNING",
                    "FORAGE_PUMP_HEAD",
                    f"Forage '{fg.id}' : HMT {fg.pump_head_m:.1f} m < nappe {fg.water_table_depth_m:.1f} m + 10 m de pertes/refoulement.",
                    f"البئر '{fg.id}': علو الضخ {fg.pump_head_m:.1f} م غير كافٍ.",
                )
            )

    # --- Perimeter closure wall (mur de clôture) -------------------------------
    wall_h = float(project.plot.perimeter_wall_height_m)
    wall_t = float(project.plot.perimeter_wall_thickness_m)
    gate_w = float(project.plot.perimeter_gate_width_m)
    wall_len = 0.0
    wall_area = 0.0
    if wall_h > 0.05:
        gate_w_eff = min(gate_w, float(project.plot.width_m) * 0.5)
        wall_len = max(0.0, 2.0 * (float(project.plot.width_m) + float(project.plot.depth_m)) - gate_w_eff)
        wall_area = wall_len * wall_h
        if wall_h > 3.0:
            issues.append(
                AuditIssue(
                    "WARNING",
                    "WALL_HEIGHT_ABOVE_3M",
                    f"Mur de clôture h = {wall_h:.2f} m > 3.00 m : autorisation communale (sécurité & voisinage) à joindre au dossier.",
                    f"ارتفاع السور {wall_h:.2f} م يتجاوز 3.00 م: necessitates permis de la commune.",
                )
            )
        if wall_h >= 2.50 and wall_t < 0.20:
            issues.append(
                AuditIssue(
                    "WARNING",
                    "WALL_THICKNESS_LOW",
                    f"Mur de clôture h = {wall_h:.2f} m avec épaisseur {wall_t:.2f} m : prévoir au moins 0.20 m (semelle + poteaux BA).",
                    f"سماكة السور {wall_t:.2f} م غير كافية لارتفاع {wall_h:.2f} م: يُنصح بـ 0.20 م على الأقل.",
                )
            )
        if gate_w_eff > 6.0:
            issues.append(
                AuditIssue(
                    "INFO",
                    "WALL_GATE_WIDE",
                    f"Portail d'entrée de {gate_w_eff:.2f} m de large : vérifier les accès engins et le gabarit communal.",
                    f"بوابة المدخل بعرض {gate_w_eff:.2f} م: يُنصح بمراجعة عرض الولوج للآليات.",
                )
            )

    is_valid = len([i for i in issues if i.severity == "ERROR"]) == 0
    return ValidationReport(
        is_valid=is_valid,
        wilaya_info=wilaya_info,
        rpa2024_zone=rpa_zone,
        climate_zone=climate_zone,
        plot_area_m2=plot_area,
        footprint_area_m2=footprint_area,
        total_shob_m2=total_shob,
        total_habitable_m2=total_habitable,
        ces_actual=ces_actual,
        cos_actual=cos_actual,
        total_height_m=total_height,
        recommended_column_cm=rec_col,
        water_tank_count=len(project.water_tanks),
        water_tank_capacity_m3=round(sum(t.capacity_m3 for t in project.water_tanks), 2),
        forage_count=forage_count,
        forage_depth_m=forage_depth,
        forage_flow_m3h=forage_flow,
        forage_pump_kw=forage_pump_kw,
        forage_fill_time_h=forage_fill_time,
        forage_connected_tanks=forage_connected,
        perimeter_wall_height_m=wall_h,
        perimeter_wall_thickness_m=wall_t,
        perimeter_wall_length_m=round(wall_len, 2),
        perimeter_wall_area_m2=round(wall_area, 2),
        perimeter_gate_width_m=(round(gate_w, 2) if wall_h > 0.05 else 0.0),
        issues=issues,
    )
