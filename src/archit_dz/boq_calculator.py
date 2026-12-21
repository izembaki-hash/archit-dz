"""Physics- and geometry-based Algerian Quantity Takeoff (Métré) & DQE Cost Estimator."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .algeria_data import load_prices_data
from .geometry_utils import extract_floor_geometry, split_wall_by_openings
from .schemas import ENCLOSED_ROOM_TYPES, ProjectSpec
from .validator import ValidationReport


@dataclass
class BoqLineItem:
    code: str
    lot: str
    label_fr: str
    unit: str
    quantity: float
    unit_price_dzd: float
    total_dzd: float
    category: str


# --- Closure perimeter wall (mur de clôture) -----------------------------------
# Height thresholds used to select the applicable BPU posts:
#   h ≤ 1.75 m  -> composite unit price per m² of facing (legacy "mur_cloture_m2")
#   h ≤ 2.50 m  -> foundation works per ml + superstructure per m²
#   h > 2.50 m  -> reinforced foundation works per ml (heavier) + superstructure per m²
WALL_COMPOSITE_MAX_H_M = 1.75
WALL_HEAVY_FDN_MIN_H_M = 2.50
WALL_POST_SPACING_M = 2.50


def perimeter_wall_metrics(project: ProjectSpec) -> dict[str, float]:
    """Geometric metrics of the perimeter closure wall (length, facing area, gate)."""
    plot = project.plot
    h = float(plot.perimeter_wall_height_m)
    thickness = float(plot.perimeter_wall_thickness_m)
    gate_w = float(plot.perimeter_gate_width_m)
    if h <= 0.05:
        return {
            "height_m": 0.0,
            "thickness_m": thickness,
            "length_m": 0.0,
            "area_m2": 0.0,
            "gate_width_m": 0.0,
            "post_count": 0.0,
            "post_spacing_m": WALL_POST_SPACING_M,
        }
    gate_w = min(gate_w, float(plot.width_m) * 0.5)
    perim_len = max(0.0, 2.0 * (float(plot.width_m) + float(plot.depth_m)) - gate_w)
    return {
        "height_m": h,
        "thickness_m": thickness,
        "length_m": round(perim_len, 2),
        "area_m2": round(perim_len * h, 2),
        "gate_width_m": round(gate_w, 2),
        "post_count": float(int(perim_len / WALL_POST_SPACING_M) + 1),
        "post_spacing_m": WALL_POST_SPACING_M,
    }


def wall_bpu_post_codes(height_m: float) -> tuple[str, str, str]:
    """Return (foundation_post_code, superstructure_code, gate_code) for a wall height."""
    if height_m > WALL_HEAVY_FDN_MIN_H_M:
        return (
            "mur_cloture_ouvrages_fondation_h3_ml",
            "mur_cloture_superstructure_m2",
            "portail_entree_h3_u",
        )
    if height_m > WALL_COMPOSITE_MAX_H_M:
        return (
            "mur_cloture_ouvrages_fondation_ml",
            "mur_cloture_superstructure_m2",
            "portail_entree_u",
        )
    return ("mur_cloture_m2", "mur_cloture_m2", "portail_entree_u")


@dataclass
class RawMaterialEstimate:
    key: str
    label_fr: str
    label_ar: str
    unit: str
    quantity: float
    est_unit_price_dzd: float
    est_total_dzd: float


@dataclass
class BoqReport:
    wilaya_name: str
    wilaya_cost_index: float
    finishing_tier: str
    shob_m2: float
    line_items: list[BoqLineItem] = field(default_factory=list)
    lot_totals: dict[str, float] = field(default_factory=dict)
    lot_labor_totals: dict[str, float] = field(default_factory=dict)
    lot_materials_totals: dict[str, float] = field(default_factory=dict)
    raw_materials: list[RawMaterialEstimate] = field(default_factory=list)
    gros_oeuvre_ht_dzd: float = 0.0
    second_oeuvre_ht_dzd: float = 0.0
    labor_gros_oeuvre_dzd: float = 0.0
    labor_second_oeuvre_dzd: float = 0.0
    labor_total_dzd: float = 0.0
    materials_supply_total_dzd: float = 0.0
    subtotal_travaux_ht_dzd: float = 0.0
    honoraires_dzd: float = 0.0
    alea_imprevus_dzd: float = 0.0
    total_ht_dzd: float = 0.0
    tva_rate: float = 0.19
    tva_dzd: float = 0.0
    total_ttc_dzd: float = 0.0
    cost_per_m2_ht_dzd: float = 0.0
    cost_per_m2_ttc_dzd: float = 0.0
    include_labor: bool = True


def _round2(val: float) -> float:
    return round(val, 2)


def _wall_spandrel_lintel_area(
    wall,
    doors,
    windows,
    clear_h: float,
    tol: float = 0.08,
    floor_height_m: float | None = None,
) -> float:
    """Compute masonry area above doors and above/below windows hosted on this wall.

    Overlapping horizontal opening intervals are merged/split into elementary spans
    using the maximum opening height on each span so co-located openings never
    double-count masonry. Monumental entrance doors (>= 1.8 m wide on tall floors)
    use 2.70 m height, matching CAD elevation rendering.
    """
    s0, e0 = wall.span
    is_tall = (floor_height_m >= 4.5) if floor_height_m is not None else (clear_h >= 4.2)
    spans: list[tuple[float, float, float]] = []

    for d in doors:
        if d.orientation != wall.orientation:
            continue
        op_const = d.y if wall.orientation == "H" else d.x
        if abs(op_const - wall.coord) > tol:
            continue
        op_pos = d.x if wall.orientation == "H" else d.y
        c_s = max(s0, op_pos - d.width_m / 2.0)
        c_e = min(e0, op_pos + d.width_m / 2.0)
        if c_e > c_s + 1e-4:
            door_h = 2.70 if (d.kind == "entree" and is_tall and d.width_m >= 1.8) else 2.20
            spans.append((c_s, c_e, door_h))

    for win in windows:
        if win.orientation != wall.orientation:
            continue
        op_const = win.y if wall.orientation == "H" else win.x
        if abs(op_const - wall.coord) > tol:
            continue
        op_pos = win.x if wall.orientation == "H" else win.y
        c_s = max(s0, op_pos - win.width_m / 2.0)
        c_e = min(e0, op_pos + win.width_m / 2.0)
        if c_e > c_s + 1e-4:
            spans.append((c_s, c_e, win.height_m))

    if not spans:
        return 0.0

    pts = sorted({p for c_s, c_e, _ in spans for p in (c_s, c_e)})
    area = 0.0
    for a, b in zip(pts[:-1], pts[1:]):
        if b - a <= 1e-6:
            continue
        mid = (a + b) * 0.5
        covering = [oh for c_s, c_e, oh in spans if c_s - 1e-7 <= mid <= c_e + 1e-7]
        if covering:
            area += max(0.0, clear_h - max(covering)) * (b - a)
    return area


def calculate_boq(project: ProjectSpec, report: ValidationReport) -> BoqReport:
    """Compute exact BOQ quantities and Algerian DZD costs from validated project geometry."""
    prices_data = load_prices_data()
    bpu = prices_data["bpu_items"]
    tier_cfg = prices_data["tier_multipliers"][project.meta.finishing_tier]
    wilaya_idx = float(report.wilaya_info["cost_index"])
    fees_cfg = prices_data["fees_and_taxes"]

    geoms = [extract_floor_geometry(project, f) for f in project.floors]
    rdc_geom = next((g for g in geoms if g.floor.level == 0), geoms[0])
    top_geom = geoms[-1]

    above_floors = [f for f in project.floors if f.level >= 0]
    num_above = max(1, len(above_floors))

    # --- 1. Infrastructure quantities ---
    n_cols = max(4, len(rdc_geom.active_columns))
    col_w_cm, col_h_cm = project.grid.column_size_cm or report.recommended_column_cm
    col_w, col_h = col_w_cm / 100.0, col_h_cm / 100.0

    # Footing sizing by building height & soil class
    base_f = 1.20 if num_above <= 2 else (1.50 if num_above == 3 else 1.80)
    if project.meta.soil_class in ("S3", "S4", "S5"):
        base_f *= 1.20
    footing_h = 0.35 if num_above <= 2 else (0.45 if num_above == 3 else 0.55)
    fd = project.meta.foundation_depth_m

    longrine_len = sum(
        math.hypot(x2 - x1, y2 - y1) for x1, y1, x2, y2 in rdc_geom.beam_segments
    )
    excavation_vol = n_cols * ((base_f + 0.40) ** 2) * fd + longrine_len * 0.50 * 0.55
    remblai_vol = excavation_vol * 0.55
    evac_vol = excavation_vol * 0.45

    beton_proprete_vol = n_cols * ((base_f + 0.20) ** 2) * 0.10 + longrine_len * 0.50 * 0.10
    semelles_vol = n_cols * (base_f ** 2) * footing_h
    avant_poteaux_vol = n_cols * col_w * col_h * max(0.30, fd - footing_h)
    longrines_vol = longrine_len * 0.30 * 0.35 + avant_poteaux_vol
    herisson_vol = report.footprint_area_m2 * 0.20
    dalle_flottante_m2 = report.footprint_area_m2

    # --- 2. Superstructure & Masonry across all floors ---
    poteaux_vol = 0.0
    poutres_vol = 0.0
    slab_16_4_m2 = 0.0
    slab_20_5_m2 = 0.0
    stairs_vol = 0.0
    ext_wall_solid_m2 = 0.0
    int_wall_solid_m2 = 0.0
    total_balcon_m2 = 0.0
    wet_faience_m2 = 0.0
    door_entree_u = 0
    door_int_u = 0
    door_garage_u = 0
    windows_m2 = 0.0
    garde_corps_ml = 0.0

    for fgeom in geoms:
        fl = fgeom.floor
        clear_h_col = max(2.2, fl.height_m - 0.20)
        poteaux_vol += len(fgeom.active_columns) * col_w * col_h * clear_h_col

        fl_beam_len = sum(math.hypot(x2 - x1, y2 - y1) for x1, y1, x2, y2 in fgeom.beam_segments)
        poutres_vol += fl_beam_len * 0.30 * 0.35

        fl_slab = fl.enclosed_area_m2 + fl.balcony_area_m2
        if fl.slab_type == "corps_creux_20_5":
            slab_20_5_m2 += fl_slab
        else:
            slab_16_4_m2 += fl_slab

        for st in fl.stairs:
            stairs_vol += max(1.4, st.w * st.h * 0.24)
            garde_corps_ml += st.num_steps * 0.32

        # Solid masonry areas subtracting openings + adding spandrel/lintel walls above/below openings
        clear_h_ext = max(2.0, fl.height_m - 0.35)
        for w in fgeom.exterior_walls:
            solids = split_wall_by_openings(w, fl.doors, fl.windows)
            solid_len = sum(e - s for s, e in solids)
            ext_wall_solid_m2 += solid_len * clear_h_ext + _wall_spandrel_lintel_area(
                w, fl.doors, fl.windows, clear_h_ext, floor_height_m=fl.height_m
            )

        clear_h_int = max(2.0, fl.height_m - 0.20)
        for w in fgeom.interior_walls:
            solids = split_wall_by_openings(w, fl.doors, fl.windows)
            solid_len = sum(e - s for s, e in solids)
            int_wall_solid_m2 += solid_len * clear_h_int + _wall_spandrel_lintel_area(
                w, fl.doors, fl.windows, clear_h_int, floor_height_m=fl.height_m
            )

        for r in fl.rooms:
            if r.room_type == "balcon":
                total_balcon_m2 += r.area_m2
                # Exposed railing along longest + 2 sides approx
                garde_corps_ml += max(r.w, r.h) + min(r.w, r.h)
            if r.room_type in ("cuisine", "sdb", "wc"):
                wet_faience_m2 += 2.0 * (r.w + r.h) * 2.10 * 0.85

        for d in fl.doors:
            if d.kind == "entree":
                door_entree_u += 1
            elif d.kind == "garage":
                door_garage_u += 1
            elif d.kind == "balcon":
                windows_m2 += d.width_m * 2.15
            else:
                door_int_u += 1

        for win in fl.windows:
            windows_m2 += win.width_m * win.height_m

    acrotere_ml = sum(w.length_m for w in top_geom.exterior_walls)
    terrasse_m2 = top_geom.floor.enclosed_area_m2
    total_carrelage_m2 = max(1.0, sum(f.enclosed_area_m2 for f in project.floors) + total_balcon_m2)
    enduit_int_m2 = ext_wall_solid_m2 + 2.0 * int_wall_solid_m2 + sum(f.enclosed_area_m2 for f in project.floors)
    peinture_int_m2 = enduit_int_m2
    cour_vrd_m2 = max(15.0, report.plot_area_m2 - report.footprint_area_m2)
    # VRD "connections_only": on large plots the full courtyard is not paved, only
    # the immediate building surroundings + network trenches are treated.
    vrd_connexions_m2 = min(cour_vrd_m2, max(40.0, report.footprint_area_m2 * 0.45))
    perim_wall_m2 = 0.0
    portail_u = 0.0
    wall_metrics = perimeter_wall_metrics(project)
    wall_fdn_ml = 0.0
    wall_sup_m2 = 0.0
    wall_fdn_code = ""
    wall_sup_code = ""
    wall_gate_code = ""
    if project.plot.perimeter_wall_height_m > 0.05:
        perim_len = wall_metrics["length_m"]
        perim_wall_m2 = wall_metrics["area_m2"]
        wall_fdn_code, wall_sup_code, wall_gate_code = wall_bpu_post_codes(
            project.plot.perimeter_wall_height_m
        )
        if wall_fdn_code == wall_sup_code:  # composite unit price per m² of facing
            wall_sup_m2 = perim_wall_m2
        else:
            wall_fdn_ml = perim_len
            wall_sup_m2 = perim_wall_m2
        portail_u = 1.0

    quantities: dict[str, float] = {
        "excavation_fouilles_m3": excavation_vol,
        "remblai_compacte_m3": remblai_vol,
        "evacuation_terres_m3": evac_vol,
        "beton_proprete_m3": beton_proprete_vol,
        "beton_arme_semelles_m3": semelles_vol,
        "beton_arme_longrines_m3": longrines_vol,
        "herisson_pierre_m3": herisson_vol,
        "dalle_flottante_m2": dalle_flottante_m2,
        "beton_arme_poteaux_m3": poteaux_vol,
        "beton_arme_poutres_m3": poutres_vol,
        "plancher_corps_creux_16_4_m2": slab_16_4_m2,
        "plancher_corps_creux_20_5_m2": slab_20_5_m2,
        "escalier_beton_arme_m3": stairs_vol,
        "acrotere_ba_ml": acrotere_ml,
        "maconnerie_double_paroi_m2": ext_wall_solid_m2,
        "cloison_brique_8t_m2": int_wall_solid_m2,
        "enduit_exterieur_ciment_m2": ext_wall_solid_m2,
        "enduit_interieur_platre_m2": enduit_int_m2,
        "forme_pente_terrasse_m2": terrasse_m2,
        "etancheite_bicouche_m2": terrasse_m2,
        "revetement_sol_carrelage_m2": total_carrelage_m2,
        "faience_murale_m2": wet_faience_m2,
        "porte_entree_blindee_u": float(door_entree_u),
        "porte_interieure_u": float(door_int_u),
        "porte_garage_u": float(door_garage_u),
        "fenetre_alu_pvc_m2": windows_m2,
        "garde_corps_escalier_ml": garde_corps_ml,
        "plomberie_sanitaire_point": report.total_shob_m2,
        "electricite_batiment_m2": report.total_shob_m2,
        "peinture_interieure_m2": peinture_int_m2,
        "peinture_facade_m2": ext_wall_solid_m2,
        "portail_entree_u": 0.0,
    }
    if wall_fdn_code:
        if wall_fdn_code == wall_sup_code:
            quantities[wall_sup_code] = wall_sup_m2
        else:
            quantities[wall_fdn_code] = wall_fdn_ml
            quantities[wall_sup_code] = wall_sup_m2
        quantities[wall_gate_code] = portail_u
    if project.meta.vrd_mode == "full":
        quantities["vrd_cloture_forfait_m2"] = cour_vrd_m2
    elif project.meta.vrd_mode == "connections_only" and vrd_connexions_m2 > 0.0:
        quantities["vrd_raccordements_cour_m2"] = vrd_connexions_m2

    # --- 2bis. Underground reinforced-concrete water tanks (citernes) ---
    tank_excavation_m3 = 0.0
    tank_beton_m3 = 0.0
    tank_etancheite_m2 = 0.0
    tank_remblai_m3 = 0.0
    tank_regard_u = 0.0
    tank_raccordement_u = 0.0
    for tank in project.water_tanks:
        working_m = 0.50  # espace de travail périphérique pour coffrage
        total_depth = tank.cover_m + tank.slab_thickness_m + tank.freeboard_m + tank.useful_depth_m + tank.slab_thickness_m
        exc = (tank.width_m + working_m) * (tank.depth_m + working_m) * total_depth
        radier = tank.width_m * tank.depth_m * tank.slab_thickness_m
        wall_h = tank.useful_depth_m + tank.freeboard_m
        walls = (tank.width_m * tank.depth_m - tank.inner_w_m * tank.inner_h_m) * wall_h
        cover_slab = tank.width_m * tank.depth_m * tank.slab_thickness_m
        beton = radier + walls + cover_slab
        inner_perim = 2.0 * (tank.inner_w_m + tank.inner_h_m)
        etancheite = tank.inner_w_m * tank.inner_h_m + inner_perim * (tank.useful_depth_m + tank.freeboard_m)
        remblai = max(0.0, exc - beton)
        tank_excavation_m3 += exc
        tank_beton_m3 += beton
        tank_etancheite_m2 += etancheite
        tank_remblai_m3 += remblai
        tank_regard_u += 1.0
        tank_raccordement_u += 1.0
    if tank_beton_m3 > 0.0:
        quantities["citerne_excavation_m3"] = tank_excavation_m3
        quantities["citerne_beton_arme_m3"] = tank_beton_m3
        quantities["citerne_etancheite_m2"] = tank_etancheite_m2
        quantities["citerne_remblai_m3"] = tank_remblai_m3
        quantities["citerne_regard_tampon_u"] = tank_regard_u
        quantities["citerne_raccordement_u"] = tank_raccordement_u

    # --- 2ter. Artesian well / forage d'eau (alimente les citernes) ---
    if project.forage is not None:
        fg = project.forage
        quantities["forage_etude_implantation_u"] = 1.0
        quantities["forage_vertical_ml"] = fg.drilling_depth_m
        quantities["forage_tubage_pvc_ml"] = fg.drilling_depth_m
        quantities["forage_gravier_cementation_ml"] = fg.drilling_depth_m
        quantities["forage_developpement_essais_u"] = 1.0
        quantities["forage_pompe_immergee_u"] = 1.0
        quantities["forage_armoire_electrique_u"] = 1.0
        if fg.disinfection:
            quantities["forage_chloration_u"] = 1.0
        quantities["forage_raccordement_citernes_u"] = 1.0
        quantities["forage_protection_civil_u"] = 1.0
        quantities["forage_alimentation_electrique_ml"] = fg.electrical_cable_length_m

    line_items: list[BoqLineItem] = []
    lot_totals: dict[str, float] = {}
    lot_labor_totals: dict[str, float] = {}
    lot_materials_totals: dict[str, float] = {}

    for key, qty in quantities.items():
        if qty <= 0.001 or key not in bpu:
            continue
        item_cfg = bpu[key]
        cat = item_cfg["category"]
        if key in project.custom_bpu_overrides:
            up = float(project.custom_bpu_overrides[key])
        else:
            base_up = (
                float(item_cfg["unit_price_dzd"])
                if project.meta.include_labor
                else float(item_cfg.get("material_unit_price_dzd", item_cfg["unit_price_dzd"]))
            )
            up = base_up * wilaya_idx * float(tier_cfg[cat])
        up = round(up, 2)
        q_r = _round2(qty)
        tot = _round2(q_r * up)
        lot = item_cfg["lot"]
        line_items.append(
            BoqLineItem(
                code=key,
                lot=lot,
                label_fr=item_cfg["label_fr"],
                unit=item_cfg["unit"],
                quantity=q_r,
                unit_price_dzd=up,
                total_dzd=tot,
                category=cat,
            )
        )
        lot_totals[lot] = _round2(lot_totals.get(lot, 0.0) + tot)

    gros_oeuvre_ht = _round2(sum(li.total_dzd for li in line_items if li.category == "gros_oeuvre"))
    second_oeuvre_ht = _round2(sum(li.total_dzd for li in line_items if li.category == "second_oeuvre"))
    # Authentic Algerian BTP labor shares by lot
    lot_labor_rates = {
        "01_TERRASSEMENTS": 0.35,
        "02_INFRASTRUCTURE": 0.32,
        "03_SUPERSTRUCTURE": 0.32,
        "04_MACONNERIE_ENDUITS": 0.42,
        "05_ETANCHEITE_REVETEMENTS": 0.38,
        "06_MENUISERIE_FERRONNERIE": 0.25,
        "07_LOT_TECHNIQUE_PEINTURE": 0.45,
        "08_VRD_AMENAGEMENTS": 0.36,
        "09_CITERNES_EAU": 0.35,
        "10_FORAGE_EAU": 0.30,
    }
    subtotal_travaux = _round2(gros_oeuvre_ht + second_oeuvre_ht)
    if project.meta.include_labor:
        labor_go = _round2(
            sum(li.total_dzd * lot_labor_rates.get(li.lot, 0.35) for li in line_items if li.category == "gros_oeuvre")
        )
        labor_so = _round2(
            sum(li.total_dzd * lot_labor_rates.get(li.lot, 0.38) for li in line_items if li.category == "second_oeuvre")
        )
        labor_tot = _round2(labor_go + labor_so)
        materials_tot = _round2(subtotal_travaux - labor_tot)
        # Per-lot ventilation (labor is embedded in the all-in unit prices)
        for lot_key, lot_amt in lot_totals.items():
            lot_labor = _round2(
                sum(li.total_dzd * lot_labor_rates.get(li.lot, 0.35) for li in line_items if li.lot == lot_key)
            )
            lot_labor_totals[lot_key] = lot_labor
        # Reconcile cent-level rounding so the per-lot column sums exactly to the global total
        rounding_gap = _round2(labor_tot - sum(lot_labor_totals.values()))
        if rounding_gap and lot_labor_totals:
            biggest_lot = max(lot_labor_totals, key=lot_labor_totals.get)
            lot_labor_totals[biggest_lot] = _round2(lot_labor_totals[biggest_lot] + rounding_gap)
        for lot_key, lot_amt in lot_totals.items():
            lot_materials_totals[lot_key] = _round2(lot_amt - lot_labor_totals[lot_key])
    else:
        labor_go = 0.0
        labor_so = 0.0
        labor_tot = 0.0
        materials_tot = subtotal_travaux
    honoraires = _round2(subtotal_travaux * float(fees_cfg["architecture_engineering_rate"]))
    aleas = _round2(subtotal_travaux * float(fees_cfg["contingency_rate"]))
    total_ht = _round2(subtotal_travaux + honoraires + aleas)
    tva_rate = project.meta.tva_rate
    tva_dzd = _round2(total_ht * tva_rate)
    total_ttc = _round2(total_ht + tva_dzd)

    shob = max(1.0, report.total_shob_m2)
    cost_m2_ht = _round2(total_ht / shob)
    cost_m2_ttc = _round2(total_ttc / shob)

    # --- 3. Raw materials takeoff (for procurement planning) ---
    total_struct_ba_m3 = semelles_vol + longrines_vol + poteaux_vol + poutres_vol + stairs_vol + acrotere_ml * 0.06
    total_slab_m2 = slab_16_4_m2 + slab_20_5_m2
    # Compression topping + ribs concrete (~0.085 m3/m2 for 16+4, ~0.105 for 20+5) + ground slab
    slab_concrete_m3 = slab_16_4_m2 * 0.085 + slab_20_5_m2 * 0.105 + dalle_flottante_m2 * 0.12
    all_b25_m3 = total_struct_ba_m3 + slab_concrete_m3 + tank_beton_m3

    # Steel rebar: RPA seismic ratios (~90 kg/m3 footings/longrines, ~130 kg/m3 columns/beams, ~7 kg/m2 slabs, ~115 kg/m3 tanks)
    rebar_kg = (
        (semelles_vol + longrines_vol) * 90.0
        + (poteaux_vol + poutres_vol + stairs_vol) * 130.0
        + (total_slab_m2 + dalle_flottante_m2) * 7.0
        + tank_beton_m3 * 115.0
    )
    # Bricks (12T outer leaf ~16/m2 + 5% waste; 8T inner leaf + partitions ~16/m2 + 5% waste)
    bricks_12t = ext_wall_solid_m2 * 16.0 * 1.05
    bricks_8t = (ext_wall_solid_m2 + int_wall_solid_m2) * 16.0 * 1.05
    # Cement bags (masonry mortar + plaster + site concrete margin)
    cement_bags = (
        all_b25_m3 * 7.0
        + beton_proprete_vol * 3.2
        + (ext_wall_solid_m2 * 0.45 + int_wall_solid_m2 * 0.25)
    )
    sand_m3 = all_b25_m3 * 0.45 + ext_wall_solid_m2 * 0.045 + int_wall_solid_m2 * 0.025
    gravel_m3 = all_b25_m3 * 0.80 + beton_proprete_vol * 0.85
    poutrelles_ml = total_slab_m2 * 1.67
    hourdis_16_u = slab_16_4_m2 * 8.33
    hourdis_20_u = slab_20_5_m2 * 8.33

    rm_cfg = prices_data["raw_materials"]
    raw_specs = [
        ("bpe_b25_m3", all_b25_m3),
        ("rebar_tor_fee500_kg", rebar_kg),
        ("cement_cpj425_bag_50kg", cement_bags),
        ("sand_washed_m3", sand_m3),
        ("gravel_5_15_m3", gravel_m3),
        ("brick_12_holes_unit", bricks_12t),
        ("brick_8_holes_unit", bricks_8t),
        ("poutrelle_ml", poutrelles_ml),
        ("hourdis_16_unit", hourdis_16_u),
        ("hourdis_20_unit", hourdis_20_u),
    ]
    raw_materials: list[RawMaterialEstimate] = []
    for k, q in raw_specs:
        if q <= 0.5:
            continue
        meta_rm = rm_cfg[k]
        up_rm = round(float(meta_rm["price_dzd"]) * wilaya_idx, 2)
        q_r = math.ceil(q) if meta_rm["unit"] in ("sac", "u") else _round2(q)
        raw_materials.append(
            RawMaterialEstimate(
                key=k,
                label_fr=meta_rm["label_fr"],
                label_ar=meta_rm["label_ar"],
                unit=meta_rm["unit"],
                quantity=float(q_r),
                est_unit_price_dzd=up_rm,
                est_total_dzd=_round2(q_r * up_rm),
            )
        )

    return BoqReport(
        wilaya_name=report.wilaya_info["name_fr"],
        wilaya_cost_index=wilaya_idx,
        finishing_tier=project.meta.finishing_tier,
        shob_m2=report.total_shob_m2,
        line_items=line_items,
        lot_totals=lot_totals,
        lot_labor_totals=lot_labor_totals,
        lot_materials_totals=lot_materials_totals,
        raw_materials=raw_materials,
        gros_oeuvre_ht_dzd=gros_oeuvre_ht,
        second_oeuvre_ht_dzd=second_oeuvre_ht,
        labor_gros_oeuvre_dzd=labor_go,
        labor_second_oeuvre_dzd=labor_so,
        labor_total_dzd=labor_tot,
        materials_supply_total_dzd=materials_tot,
        subtotal_travaux_ht_dzd=subtotal_travaux,
        honoraires_dzd=honoraires,
        alea_imprevus_dzd=aleas,
        total_ht_dzd=total_ht,
        tva_rate=tva_rate,
        tva_dzd=tva_dzd,
        total_ttc_dzd=total_ttc,
        cost_per_m2_ht_dzd=cost_m2_ht,
        cost_per_m2_ttc_dzd=cost_m2_ttc,
        include_labor=project.meta.include_labor,
    )
