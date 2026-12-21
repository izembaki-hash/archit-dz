"""Tests for CAD rendering (DXF, SVG, PNG), Excel DQE, PDF Notice, and HTML Studio."""

import json
from pathlib import Path

import ezdxf
from openpyxl import load_workbook

from archit_dz.boq_calculator import calculate_boq
from archit_dz.cad_renderer import render_all_drawings
from archit_dz.exporters import export_dqe_excel, export_notice_pdf
from archit_dz.schemas import ProjectSpec
from archit_dz.validator import validate_project
from archit_dz.viewer_generator import generate_html_studio

DEMO_PATH = Path(__file__).resolve().parent.parent / "projects" / "villa_r1_alger_demo" / "project.arch.json"


def test_full_build_pipeline(tmp_path: Path):
    proj = ProjectSpec.model_validate(json.loads(DEMO_PATH.read_text(encoding="utf-8")))
    report = validate_project(proj)
    assert report.is_valid

    drawings = render_all_drawings(proj, report, tmp_path / "plans")
    assert drawings.dxf_path.exists()
    assert drawings.plan_masse_png.exists()
    assert drawings.coupe_png.exists()
    assert drawings.facade_png.exists()
    assert drawings.floor_pngs[0].exists()
    assert drawings.floor_pngs[1].exists()

    # Verify DXF is valid AutoCAD R2010 with layers and entities
    doc = ezdxf.readfile(drawings.dxf_path)
    assert "04_MURS_EXT" in doc.layers
    assert "03_POTEAUX" in doc.layers
    assert len(list(doc.modelspace())) > 40

    # Verify SVG contains semantic layer gids for interactive toggling
    svg_txt = drawings.floor_svgs[0].read_text(encoding="utf-8")
    assert "layer-walls" in svg_txt
    assert "layer-furniture" in svg_txt

    boq = calculate_boq(proj, report)
    xlsx_path = export_dqe_excel(proj, report, boq, tmp_path / "dqe.xlsx")
    wb = load_workbook(xlsx_path)
    assert "Recapitulatif_DQE" in wb.sheetnames
    assert "DQE_Detaille" in wb.sheetnames
    assert "Materiaux_Bruts" in wb.sheetnames

    pdf_path = export_notice_pdf(proj, report, boq, tmp_path / "notice.pdf")
    assert pdf_path.exists() and pdf_path.stat().st_size > 2000

    html_path = generate_html_studio(proj, report, boq, drawings, tmp_path / "studio.html")
    html_txt = html_path.read_text(encoding="utf-8")
    assert "TIER_BOQS" in html_txt and "Villa Familiale" in html_txt


def test_material_only_exporters_and_dxf_stairs(tmp_path: Path):
    from archit_dz.cli import cmd_build
    import argparse

    proj = ProjectSpec.model_validate(json.loads(DEMO_PATH.read_text(encoding="utf-8")))
    proj.meta.include_labor = False
    proj.meta.vrd_mode = "connections_only"
    proj.plot.perimeter_wall_height_m = 0.0
    proj_file = tmp_path / "project.arch.json"
    proj_file.write_text(proj.model_dump_json(), encoding="utf-8")

    out_dir = tmp_path / "out"
    rc = cmd_build(argparse.Namespace(project=str(proj_file), out=str(out_dir), force=False))
    assert rc == 0

    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    assert not any(k.startswith("labor_") for k in summary)

    wb = load_workbook(out_dir / f"{proj.meta.project_code}_DQE_Devis.xlsx")
    recap_vals = " ".join(
        str(cell)
        for row in wb["Recapitulatif_DQE"].iter_rows(values_only=True)
        for cell in row
        if cell is not None
    )
    assert "Main d'Œuvre" not in recap_vals
    assert "Fournitures et Matériaux Uniquement" in recap_vals

    pdf_bytes = (out_dir / f"{proj.meta.project_code}_Notice_Devis.pdf").read_bytes()
    assert b"Main d'" not in pdf_bytes

    doc = ezdxf.readfile(out_dir / "plans" / f"{proj.meta.project_code}_plans.dxf")
    stair_entities = [e for e in doc.modelspace() if e.dxf.layer == "07_ESCALIERS"]
    assert len(stair_entities) > 0


def test_excel_recap_percentages_and_category_consistency(tmp_path: Path):
    proj = ProjectSpec.model_validate(json.loads(DEMO_PATH.read_text(encoding="utf-8")))
    report = validate_project(proj)
    boq = calculate_boq(proj, report)
    xlsx_path = export_dqe_excel(proj, report, boq, tmp_path / "dqe.xlsx")

    wb = load_workbook(xlsx_path, data_only=False)
    ws_recap = wb["Recapitulatif_DQE"]
    ws_det = wb["DQE_Detaille"]

    # Find SOUS-TOTAL TRAVAUX (HT), Gros Oeuvre, and Second Oeuvre rows
    row_sub = None
    row_go = None
    row_so = None
    lot_rows = []
    for r in range(5, ws_recap.max_row + 1):
        a_val = ws_recap.cell(row=r, column=1).value
        b_val = ws_recap.cell(row=r, column=2).value
        if isinstance(a_val, str) and a_val.startswith("Lot "):
            lot_rows.append(r)
        elif b_val == "SOUS-TOTAL TRAVAUX (HT)":
            row_sub = r
        elif isinstance(b_val, str) and b_val.startswith("Dont Phase Gros Œuvre"):
            row_go = r
            assert "Lots 01–04" not in b_val
        elif isinstance(b_val, str) and b_val.startswith("Dont Corps d'État Secondaires"):
            row_so = r

    assert row_sub is not None and row_go is not None and row_so is not None
    for r in lot_rows:
        pct_formula = ws_recap.cell(row=r, column=4).value
        assert pct_formula == f"=C{r}/$C${row_sub}"

    # Verify Part (%) evaluates to 100.0% and GO/SO SUMIF matches BoqReport exactly
    assert sum(boq.lot_totals.values()) / boq.subtotal_travaux_ht_dzd - 1.0 < 1e-6
    assert abs(sum(boq.lot_totals.values()) / boq.subtotal_travaux_ht_dzd - 1.0) < 1e-6

    assert ws_det.cell(row=4, column=8).value == "Catégorie"
    assert f"DQE_Detaille!$H$5:$H${4 + len(boq.line_items)}" in ws_recap.cell(row=row_go, column=3).value
    assert f"DQE_Detaille!$H$5:$H${4 + len(boq.line_items)}" in ws_recap.cell(row=row_so, column=3).value

    # Independently evaluate SUMIF from DQE_Detaille sheet
    go_eval = 0.0
    so_eval = 0.0
    for r in range(5, 5 + len(boq.line_items)):
        qty = ws_det.cell(row=r, column=5).value
        pu = ws_det.cell(row=r, column=6).value
        cat = ws_det.cell(row=r, column=8).value
        amt = round(qty * pu, 2)
        if cat == "Gros Œuvre":
            go_eval = round(go_eval + amt, 2)
        elif cat == "Second Œuvre":
            so_eval = round(so_eval + amt, 2)
    assert abs(go_eval - boq.gros_oeuvre_ht_dzd) < 0.01
    assert abs(so_eval - boq.second_oeuvre_ht_dzd) < 0.01
