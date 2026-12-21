"""Tests for physics-based Algerian BOQ & DZD costing."""

import json
from pathlib import Path

from archit_dz.boq_calculator import calculate_boq
from archit_dz.exporters import montant_dzd_en_lettres
from archit_dz.schemas import ProjectSpec
from archit_dz.validator import validate_project

DEMO_PATH = Path(__file__).resolve().parent.parent / "projects" / "villa_r1_alger_demo" / "project.arch.json"


def _load_demo() -> ProjectSpec:
    return ProjectSpec.model_validate(json.loads(DEMO_PATH.read_text(encoding="utf-8")))


def test_boq_tier_ordering_and_totals():
    p_eco = _load_demo()
    p_eco.meta.finishing_tier = "economique"
    b_eco = calculate_boq(p_eco, validate_project(p_eco))

    p_std = _load_demo()
    p_std.meta.finishing_tier = "standard"
    b_std = calculate_boq(p_std, validate_project(p_std))

    p_hs = _load_demo()
    p_hs.meta.finishing_tier = "haut_standing"
    b_hs = calculate_boq(p_hs, validate_project(p_hs))

    assert 0 < b_eco.total_ttc_dzd < b_std.total_ttc_dzd < b_hs.total_ttc_dzd
    assert b_std.shob_m2 > 200.0
    assert abs(b_std.gros_oeuvre_ht_dzd + b_std.second_oeuvre_ht_dzd - b_std.subtotal_travaux_ht_dzd) < 0.05
    assert abs(b_std.total_ttc_dzd - (b_std.total_ht_dzd + b_std.tva_dzd)) < 0.05
    txt = montant_dzd_en_lettres(16343389.61)
    assert "millions" in txt and "Dinars Algériens" in txt


def test_boq_wilaya_regional_scaling_and_overrides():
    p_alg = _load_demo()
    p_alg.meta.wilaya = "Alger"
    b_alg = calculate_boq(p_alg, validate_project(p_alg))

    p_tam = _load_demo()
    p_tam.meta.wilaya = "Tamanrasset"
    p_tam.meta.rpa2024_zone = "0"
    p_tam.meta.climate_zone = "D"
    b_tam = calculate_boq(p_tam, validate_project(p_tam))

    # Tamanrasset has cost_index 1.35 vs Alger 1.00
    assert b_tam.total_ttc_dzd > b_alg.total_ttc_dzd * 1.25

    # Custom BPU override works
    p_ovr = _load_demo()
    p_ovr.custom_bpu_overrides = {"porte_garage_u": 250000.0}
    b_ovr = calculate_boq(p_ovr, validate_project(p_ovr))
    gar_item = next(i for i in b_ovr.line_items if i.code == "porte_garage_u")
    assert gar_item.unit_price_dzd == 250000.0


def test_material_only_vrd_and_tall_wall_boq():
    p_mat = _load_demo()
    p_mat.meta.include_labor = False
    p_mat.meta.vrd_mode = "connections_only"
    p_mat.plot.perimeter_wall_height_m = 0.0

    b_std = calculate_boq(_load_demo(), validate_project(_load_demo()))
    b_mat = calculate_boq(p_mat, validate_project(p_mat))

    assert b_mat.include_labor is False
    assert b_mat.labor_gros_oeuvre_dzd == 0.0
    assert b_mat.labor_second_oeuvre_dzd == 0.0
    assert b_mat.labor_total_dzd == 0.0
    assert b_mat.materials_supply_total_dzd == b_mat.subtotal_travaux_ht_dzd
    assert b_mat.total_ttc_dzd < b_std.total_ttc_dzd

    codes = {li.code for li in b_mat.line_items}
    assert "mur_cloture_m2" not in codes
    assert "portail_entree_u" not in codes
    assert "vrd_cloture_forfait_m2" not in codes
    assert "vrd_raccordements_cour_m2" in codes
    vrd_item = next(li for li in b_mat.line_items if li.code == "vrd_raccordements_cour_m2")
    assert "parking" not in vrd_item.label_fr.lower()
    assert "clôture" not in vrd_item.label_fr.lower()

    # Hourdis unit price sanity (< 100 DA/u)
    hourdis = [rm for rm in b_mat.raw_materials if "hourdis" in rm.key]
    assert hourdis and all(rm.est_unit_price_dzd < 100.0 for rm in hourdis)

    # Tall 5.0m story masonry & columns scale significantly with height
    p_tall = _load_demo()
    for fl in p_tall.floors:
        fl.height_m = 5.0
        for st in fl.stairs:
            st.num_steps = 30
    b_tall = calculate_boq(p_tall, validate_project(p_tall))
    mac_std = next(li for li in b_std.line_items if li.code == "maconnerie_double_paroi_m2")
    mac_tall = next(li for li in b_tall.line_items if li.code == "maconnerie_double_paroi_m2")
    assert mac_tall.quantity > mac_std.quantity * 1.55


def test_wall_spandrel_lintel_overlap_and_monumental_door():
    from archit_dz.boq_calculator import _wall_spandrel_lintel_area
    from archit_dz.geometry_utils import WallSegment, split_wall_by_openings
    from archit_dz.schemas import DoorSpec, WindowSpec

    wall = WallSegment(0.0, 0.0, 10.0, 0.0, "H", True, 0.30)
    clear_h = 4.65
    door = DoorSpec(id="d1", x=5.0, y=0.0, orientation="H", width_m=2.0, kind="interieure", swing="NE")
    win = WindowSpec(id="w1", x=5.5, y=0.0, orientation="H", width_m=2.0, height_m=1.0, sill_height_m=1.2)

    solids = split_wall_by_openings(wall, [door], [win])
    solid_len = sum(e - s for s, e in solids)
    total_area = solid_len * clear_h + _wall_spandrel_lintel_area(wall, [door], [win], clear_h)
    assert total_area <= wall.length_m * clear_h + 1e-6
    # [0..4] (4m*4.65) + [4..6] door (2m*2.45) + [6..6.5] win (0.5m*3.65) + [6.5..10] (3.5m*4.65) = 41.60
    assert abs(total_area - 41.60) < 1e-4

    # Monumental entrance door (>= 1.8m wide on tall floor) uses 2.70 m height
    ent_door = DoorSpec(id="d_ent", x=5.0, y=0.0, orientation="H", width_m=2.40, kind="entree", swing="NE")
    ent_spandrel = _wall_spandrel_lintel_area(wall, [ent_door], [], clear_h, floor_height_m=5.0)
    assert abs(ent_spandrel - (4.65 - 2.70) * 2.40) < 1e-4
