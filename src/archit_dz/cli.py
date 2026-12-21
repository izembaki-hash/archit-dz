"""Unified CLI for the Algerian Architect Environment (archit-dz)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .algeria_data import get_wilaya, list_wilayas, load_prices_data
from .boq_calculator import calculate_boq, perimeter_wall_metrics, wall_bpu_post_codes
from .cad_renderer import render_all_drawings
from .exporters import export_dqe_excel, export_notice_pdf
from .schemas import ProjectSpec
from .validator import validate_project
from .viewer_generator import generate_html_studio


def _load_project(path: Path) -> ProjectSpec:
    data = json.loads(path.read_text(encoding="utf-8"))
    return ProjectSpec.model_validate(data)


def cmd_validate(args: argparse.Namespace) -> int:
    project = _load_project(Path(args.project))
    report = validate_project(project)
    print(f"=== AUDIT ARCHITECTURAL & RÉGLEMENTAIRE : {project.meta.project_name} ===")
    print(f"Wilaya: {report.wilaya_info['name_fr']} ({report.wilaya_info['code']}) | RPA 2024 Zone: {report.rpa2024_zone} | Climat: {report.climate_zone}")
    print(f"Terrain: {report.plot_area_m2:.2f} m2 | Emprise: {report.footprint_area_m2:.2f} m2 | SHOB: {report.total_shob_m2:.2f} m2")
    print(f"CES: {report.ces_actual:.3f} (max {project.plot.ces_max:.3f}) | COS: {report.cos_actual:.3f} (max {project.plot.cos_max:.3f}) | Hauteur: {report.total_height_m:.2f} m")
    print(f"Poteaux recommandés: {report.recommended_column_cm[0]}x{report.recommended_column_cm[1]} cm")
    if report.perimeter_wall_height_m > 0.05:
        print(
            f"Mur de clôture: h {report.perimeter_wall_height_m:.2f} m | ép. {report.perimeter_wall_thickness_m:.2f} m | "
            f"linéaire {report.perimeter_wall_length_m:.2f} ml | parement {report.perimeter_wall_area_m2:.2f} m² | "
            f"portail {report.perimeter_gate_width_m:.2f} m"
        )
    for issue in report.issues:
        fl = f" [Niv {issue.floor_level}]" if issue.floor_level is not None else ""
        print(f"[{issue.severity}] {issue.code}{fl}: {issue.message_fr}")
    print(f"Statut final: {'VALIDE' if report.is_valid else 'INVALIDE (erreurs bloquantes)'}")
    return 0 if report.is_valid else 2


def cmd_build(args: argparse.Namespace) -> int:
    proj_path = Path(args.project)
    out_dir = Path(args.out) if args.out else proj_path.parent / "output"
    project = _load_project(proj_path)
    report = validate_project(project)

    if not report.is_valid and not args.force:
        print("ERREUR: Projet non conforme. Corrigez les erreurs ou utilisez --force.", file=sys.stderr)
        for err in report.errors:
            print(f"  [ERROR] {err.code}: {err.message_fr}", file=sys.stderr)
        return 2

    drawings = render_all_drawings(project, report, out_dir / "plans")
    boq = calculate_boq(project, report)
    xlsx_path = export_dqe_excel(project, report, boq, out_dir / f"{project.meta.project_code}_DQE_Devis.xlsx")
    pdf_path = export_notice_pdf(project, report, boq, out_dir / f"{project.meta.project_code}_Notice_Devis.pdf")
    html_path = generate_html_studio(project, report, boq, drawings, out_dir / "studio_viewer.html")

    prices_meta = load_prices_data().get("metadata", {})
    summary = {
        "valid": report.is_valid,
        "wilaya": report.wilaya_info["name_fr"],
        "rpa2024_zone": report.rpa2024_zone,
        "climate_zone": report.climate_zone,
        "plot_area_m2": report.plot_area_m2,
        "footprint_area_m2": report.footprint_area_m2,
        "ces": report.ces_actual,
        "cos": report.cos_actual,
        "shob_m2": report.total_shob_m2,
        "habitable_m2": report.total_habitable_m2,
        "water_tank_count": report.water_tank_count,
        "water_tank_capacity_m3": report.water_tank_capacity_m3,
        "perimeter_wall": {
            "height_m": report.perimeter_wall_height_m,
            "thickness_m": report.perimeter_wall_thickness_m,
            "length_m": report.perimeter_wall_length_m,
            "area_m2": report.perimeter_wall_area_m2,
            "gate_width_m": report.perimeter_gate_width_m,
            "post_count": int(perimeter_wall_metrics(project)["post_count"]),
            "cost_ht_dzd": round(
                sum(
                    li.total_dzd
                    for li in boq.line_items
                    if li.code
                    in set(
                        wall_bpu_post_codes(report.perimeter_wall_height_m)
                    )
                ),
                2,
            ),
        },
        "water_tanks": [
            {
                "id": t.id,
                "purpose": t.purpose,
                "x": t.x,
                "y": t.y,
                "x2": t.x2,
                "y2": t.y2,
                "outer_w_m": t.width_m,
                "outer_h_m": t.depth_m,
                "inner_w_m": t.inner_w_m,
                "inner_h_m": t.inner_h_m,
                "useful_depth_m": t.useful_depth_m,
                "wall_thickness_m": t.wall_thickness_m,
                "slab_thickness_m": t.slab_thickness_m,
                "freeboard_m": t.freeboard_m,
                "cover_m": t.cover_m,
                "capacity_m3": t.capacity_m3,
            }
            for t in project.water_tanks
        ],
        "forage": (
            {
                "id": project.forage.id,
                "x": project.forage.x,
                "y": project.forage.y,
                "drilling_depth_m": project.forage.drilling_depth_m,
                "drilling_diameter_mm": project.forage.drilling_diameter_mm,
                "casing_diameter_mm": project.forage.casing_diameter_mm,
                "water_table_depth_m": project.forage.water_table_depth_m,
                "pump_flow_m3h": project.forage.pump_flow_m3h,
                "pump_head_m": project.forage.pump_head_m,
                "pump_power_kw": project.forage.pump_power_kw,
                "electrical_cable_length_m": project.forage.electrical_cable_length_m,
                "tank_ids": project.forage.tank_ids,
                "disinfection": project.forage.disinfection,
                "protection_radius_m": project.forage.protection_radius_m,
                "screen_top_m": project.forage.screen_top_m,
                "screen_bottom_m": project.forage.screen_bottom_m,
                "connected_tanks": report.forage_connected_tanks,
                "fill_time_h": report.forage_fill_time_h,
            }
            if project.forage is not None
            else None
        ),
        "price_reference_date": prices_meta.get("reference_date", ""),
        "price_base_region": prices_meta.get("base_region", ""),
        "gros_oeuvre_ht_dzd": boq.gros_oeuvre_ht_dzd,
        "second_oeuvre_ht_dzd": boq.second_oeuvre_ht_dzd,
    }
    if boq.include_labor:
        summary.update(
            {
                "labor_gros_oeuvre_dzd": boq.labor_gros_oeuvre_dzd,
                "labor_second_oeuvre_dzd": boq.labor_second_oeuvre_dzd,
                "labor_total_dzd": boq.labor_total_dzd,
            }
        )
    summary.update(
        {
            "materials_supply_total_dzd": boq.materials_supply_total_dzd,
            "total_ht_dzd": boq.total_ht_dzd,
            "total_ttc_dzd": boq.total_ttc_dzd,
            "cost_per_m2_ttc_dzd": boq.cost_per_m2_ttc_dzd,
            "outputs": {
                "dxf": str(drawings.dxf_path),
                "excel_dqe": str(xlsx_path),
                "pdf_notice": str(pdf_path),
                "html_studio": str(html_path),
                "floor_pngs": {str(k): str(v) for k, v in drawings.floor_pngs.items()},
                "plan_de_masse_png": str(drawings.plan_masse_png),
                "coupe_aa_png": str(drawings.coupe_png),
                "facade_principale_png": str(drawings.facade_png),
            },
        }
    )
    if drawings.tank_detail_png is not None and drawings.tank_detail_png.exists():
        summary["outputs"]["tank_detail_png"] = str(drawings.tank_detail_png)
    if drawings.tank_detail_svg is not None and drawings.tank_detail_svg.exists():
        summary["outputs"]["tank_detail_svg"] = str(drawings.tank_detail_svg)
    if drawings.forage_detail_png is not None and drawings.forage_detail_png.exists():
        summary["outputs"]["forage_detail_png"] = str(drawings.forage_detail_png)
    if drawings.forage_detail_svg is not None and drawings.forage_detail_svg.exists():
        summary["outputs"]["forage_detail_svg"] = str(drawings.forage_detail_svg)
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


def cmd_catalog(args: argparse.Namespace) -> int:
    if args.wilaya:
        w = get_wilaya(args.wilaya)
        print(json.dumps(w, indent=2, ensure_ascii=False))
    else:
        prices = load_prices_data()
        print(json.dumps({"metadata": prices["metadata"], "raw_materials": prices["raw_materials"], "wilayas_count": len(list_wilayas())}, indent=2, ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="archit-dz", description="Bureau d'Études Architecturales Algérien CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_val = sub.add_parser("validate", help="Valider un projet (COS/CES, RPA 2024, DTR, géométrie)")
    p_val.add_argument("project", help="Chemin vers project.arch.json")
    p_val.set_defaults(func=cmd_validate)

    p_bld = sub.add_parser("build", help="Générer plans DXF/SVG/PNG, DQE Excel, Notice PDF et Studio HTML")
    p_bld.add_argument("project", help="Chemin vers project.arch.json")
    p_bld.add_argument("--out", help="Dossier de sortie")
    p_bld.add_argument("--force", action="store_true", help="Générer même avec des erreurs de validation")
    p_bld.set_defaults(func=cmd_build)

    p_cat = sub.add_parser("catalog", help="Afficher le catalogue des prix DZD et infos Wilayas")
    p_cat.add_argument("--wilaya", help="Code ou nom de la wilaya (ex: 16, Alger, Oran, وهران)")
    p_cat.set_defaults(func=cmd_catalog)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
