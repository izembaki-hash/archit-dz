"""Tests for Algerian regulatory, geometric, and seismic validator."""

import json
from pathlib import Path

from archit_dz.schemas import ProjectSpec
from archit_dz.validator import validate_project

DEMO_PATH = Path(__file__).resolve().parent.parent / "projects" / "villa_r1_alger_demo" / "project.arch.json"


def _load_demo() -> ProjectSpec:
    return ProjectSpec.model_validate(json.loads(DEMO_PATH.read_text(encoding="utf-8")))


def test_demo_project_is_valid():
    proj = _load_demo()
    report = validate_project(proj)
    assert report.is_valid, f"Unexpected errors: {report.errors}"
    assert report.rpa2024_zone == "IV"
    assert report.climate_zone == "A"
    assert report.ces_actual <= proj.plot.ces_max
    assert report.cos_actual <= proj.plot.cos_max


def test_room_overlap_detected():
    proj = _load_demo()
    # Force an overlap between Garage and Hall
    proj.floors[0].rooms[1].x = 2.5
    report = validate_project(proj)
    assert not report.is_valid
    assert any(i.code == "ROOM_OVERLAP" for i in report.errors)


def test_ces_and_cos_exceeded_detected():
    proj = _load_demo()
    proj.plot.ces_max = 0.40
    proj.plot.cos_max = 0.80
    report = validate_project(proj)
    assert not report.is_valid
    codes = {i.code for i in report.errors}
    assert "CES_EXCEEDED" in codes
    assert "COS_EXCEEDED" in codes


def test_door_off_wall_detected():
    proj = _load_demo()
    proj.floors[0].doors[0].y = 3.10  # Floating inside garage
    report = validate_project(proj)
    assert not report.is_valid
    assert any(i.code == "DOOR_OFF_WALL" for i in report.errors)


def test_stair_blondel_error_detected():
    proj = _load_demo()
    proj.floors[0].stairs[0].num_steps = 10  # 320/10 = 32 cm rise -> way too steep
    report = validate_project(proj)
    assert not report.is_valid
    assert any(i.code == "STAIR_STEP_HEIGHT" for i in report.errors)


def test_undersized_column_in_high_seismic_zone():
    proj = _load_demo()
    proj.grid.column_size_cm = (20, 20)
    report = validate_project(proj)
    assert not report.is_valid
    assert any(i.code == "COLUMN_UNDERSIZED" for i in report.errors)


def test_tall_story_column_recommendation_and_heavy_slab_suppression():
    proj = _load_demo()
    proj.plot.max_height_m = 12.0
    proj.grid.axes_x = [0.0, 5.5, 12.0]  # 6.5 m span > 5.0 m
    proj.grid.column_size_cm = (30, 30)
    for fl in proj.floors:
        fl.height_m = 5.0
        fl.slab_type = "corps_creux_20_5"
        for st in fl.stairs:
            st.num_steps = 30
    # Drop openings on old axis x=3.8/7.6? Just test column & span validator logic directly
    report = validate_project(proj)
    assert report.recommended_column_cm[0] >= 35
    assert any(i.code == "COLUMN_UNDERSIZED" for i in report.errors)
    assert not any(i.code == "SPAN_HEAVY_SLAB" for i in report.warnings)

    # Also verify tg_0001 validates with zero errors and tall WindowSpec/StairSpec bounds work
    tg_path = Path(__file__).resolve().parent.parent / "projects" / "tg_0001" / "project.arch.json"
    if tg_path.exists():
        tg_proj = ProjectSpec.model_validate(json.loads(tg_path.read_text(encoding="utf-8")))
        tg_rep = validate_project(tg_proj)
        assert tg_rep.is_valid, f"tg_0001 validation errors: {tg_rep.errors}"
        # SALLE-DZ-17 uses realistic 3.60 m storeys -> 30x30 cm minimum columns for R+1 zone I
        assert tg_rep.recommended_column_cm >= (30, 30)
