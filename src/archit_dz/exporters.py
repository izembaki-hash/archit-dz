"""Professional Algerian Excel DQE/BPU and PDF Permis de Construire / Devis exporters."""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .algeria_data import load_prices_data
from .boq_calculator import BoqReport, perimeter_wall_metrics, wall_bpu_post_codes
from .schemas import ProjectSpec
from .validator import ValidationReport


def _int_to_fr(n: int) -> str:
    """Convert non-negative integer (< 1e12) to standard French words."""
    if n == 0:
        return "zéro"
    units = [
        "", "un", "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf",
        "dix", "onze", "douze", "treize", "quatorze", "quinze", "seize",
        "dix-sept", "dix-huit", "dix-neuf",
    ]
    tens = ["", "dix", "vingt", "trente", "quarante", "cinquante", "soixante", "soixante", "quatre-vingt", "quatre-vingt"]

    def _under_100(x: int) -> str:
        if x < 20:
            return units[x]
        t, u = divmod(x, 10)
        if t in (7, 9):
            u += 10
            t -= 1
            if u == 11 and t == 6:
                return "soixante-et-onze"
            return f"{tens[t]}-{units[u]}"
        if u == 0:
            return "quatre-vingts" if t == 8 else tens[t]
        if u == 1 and t != 8:
            return f"{tens[t]}-et-un"
        return f"{tens[t]}-{units[u]}"

    def _under_1000(x: int) -> str:
        h, rem = divmod(x, 100)
        parts: list[str] = []
        if h == 1:
            parts.append("cent")
        elif h > 1:
            parts.append(f"{units[h]} cent{'s' if rem == 0 else ''}")
        if rem > 0:
            parts.append(_under_100(rem))
        return " ".join(parts)

    scales = [(1_000_000_000, "milliard"), (1_000_000, "million"), (1_000, "mille")]
    parts: list[str] = []
    rem = n
    for div, word in scales:
        q, rem = divmod(rem, div)
        if q == 0:
            continue
        if div == 1_000 and q == 1:
            parts.append("mille")
        else:
            plural = "s" if q > 1 and div >= 1_000_000 else ""
            parts.append(f"{_under_1000(q)} {word}{plural}")
    if rem > 0:
        parts.append(_under_1000(rem))
    return " ".join(parts)


def montant_dzd_en_lettres(amount: float) -> str:
    """Format a DZD monetary total in legal Algerian French words."""
    total_cents = round(amount * 100)
    dinars, centimes = divmod(total_cents, 100)
    d_str = _int_to_fr(dinars).capitalize()
    if centimes == 0:
        return f"{d_str} Dinars Algériens"
    return f"{d_str} Dinars Algériens et {_int_to_fr(centimes)} centime{'s' if centimes > 1 else ''}"


def export_dqe_excel(
    project: ProjectSpec,
    report: ValidationReport,
    boq: BoqReport,
    out_xlsx: Path,
) -> Path:
    """Export multi-sheet Algerian DQE/BPU Excel workbook with live Excel formulas."""
    wb = Workbook()
    thin = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    hdr_fill = PatternFill("solid", fgColor="1E3A8A")
    sub_fill = PatternFill("solid", fgColor="EFF6FF")
    tot_fill = PatternFill("solid", fgColor="F1F5F9")
    hdr_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    bold_font = Font(name="Calibri", size=10, bold=True, color="0F172A")
    reg_font = Font(name="Calibri", size=10, color="1E293B")

    # --- Sheet 1: Récapitulatif ---
    ws_recap = wb.active
    ws_recap.title = "Recapitulatif_DQE"
    ws_recap["A1"] = f"DEVIS QUANTITATIF ET ESTIMATIF (DQE) — {project.meta.project_name}"
    ws_recap["A1"].font = Font(name="Calibri", size=14, bold=True, color="1E3A8A")
    prices_meta = load_prices_data().get("metadata", {})
    tank_txt = (
        f" | Citernes: {report.water_tank_count} × {report.water_tank_capacity_m3 / report.water_tank_count:.0f} m³ = {report.water_tank_capacity_m3:.0f} m³"
        if report.water_tank_count > 0
        else ""
    )
    forage_txt = (
        f" | Forage: {project.forage.drilling_depth_m:.0f} m, {project.forage.pump_flow_m3h:.1f} m³/h"
        if project.forage is not None
        else ""
    )
    wall_head = perimeter_wall_metrics(project)
    wall_txt = (
        f" | Clôture: h {wall_head['height_m']:.2f} m, {wall_head['length_m']:.0f} ml "
        f"({wall_head['area_m2']:.0f} m² de parement)"
        if wall_head["height_m"] > 0.05
        else ""
    )
    ws_recap["A2"] = (
        f"Wilaya: {report.wilaya_info['name_fr']} ({project.meta.commune}) | "
        f"Indice régional: {boq.wilaya_cost_index:.2f} | Gamme: {boq.finishing_tier.upper()} | "
        f"SHOB: {boq.shob_m2:.2f} m² | Terrain: {report.plot_area_m2:.0f} m²{tank_txt}{forage_txt}{wall_txt}"
    )
    ws_recap["A2"].font = Font(name="Calibri", size=10, italic=True, color="475569")
    ws_recap["A3"] = (
        f"Prix unitaires : enquête marché BTP Algérie — {prices_meta.get('reference_date', '2026')} | "
        f"Base : {prices_meta.get('base_region', 'Alger / Centre')} | TVA {int(boq.tva_rate * 100)}% en pied de devis | "
        f"Honoraires {float(load_prices_data()['fees_and_taxes']['architecture_engineering_rate']) * 100:.1f}% + Aléas {float(load_prices_data()['fees_and_taxes']['contingency_rate']) * 100:.1f}% | "
        f"Incertitude indicative : ±8% fournitures, ±10% exécution"
    )
    ws_recap["A3"].font = Font(name="Calibri", size=9, italic=True, color="64748B")

    headers_recap = ["N° Lot", "Désignation du Lot", "Montant HT (DZD)", "Part (%)"]
    for col_idx, h in enumerate(headers_recap, 1):
        c = ws_recap.cell(row=4, column=col_idx, value=h)
        c.fill = hdr_fill
        c.font = hdr_font
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = border

    row = 5
    sorted_lots = sorted(boq.lot_totals.items())
    first_lot_row = row
    for lot_key, _ in sorted_lots:
        lot_num, lot_name = lot_key.split("_", 1)
        ws_recap.cell(row=row, column=1, value=f"Lot {lot_num}").border = border
        ws_recap.cell(row=row, column=2, value=lot_name.replace("_", " ")).border = border
        # Live SUMIF formula from DQE_Detaille sheet
        c_amt = ws_recap.cell(
            row=row,
            column=3,
            value=f'=SUMIF(DQE_Detaille!$A$5:$A${4 + len(boq.line_items)}, "{lot_key}", DQE_Detaille!$F$5:$F${4 + len(boq.line_items)})',
        )
        c_amt.number_format = "#,##0.00"
        c_amt.border = border
        row += 1
    last_lot_row = row - 1
    row_go = last_lot_row + 1
    row_so = last_lot_row + 2
    row_sub = last_lot_row + 3
    row_hon = last_lot_row + 4
    row_al = last_lot_row + 5
    row_tot_ht = last_lot_row + 6
    row_tva = last_lot_row + 7
    row_tot_ttc = last_lot_row + 8
    det_last_row = 4 + len(boq.line_items)

    # Add percentage formula once row_sub (SOUS-TOTAL TRAVAUX HT) is known
    for r_i in range(first_lot_row, last_lot_row + 1):
        c_pct = ws_recap.cell(row=r_i, column=4, value=f"=C{r_i}/$C${row_sub}")
        c_pct.number_format = "0.0%"
        c_pct.border = border

    # Footer totals using formulas
    fees_cfg = load_prices_data()["fees_and_taxes"]
    arch_rate = float(fees_cfg["architecture_engineering_rate"])
    cont_rate = float(fees_cfg["contingency_rate"])
    summary_rows = [
        ("Dont Phase Gros Œuvre (Structure & Enveloppe, HT)", f'=SUMIF(DQE_Detaille!$H$5:$H${det_last_row}, "Gros Œuvre", DQE_Detaille!$G$5:$G${det_last_row})'),
        ("Dont Corps d'État Secondaires (Finition, HT)", f'=SUMIF(DQE_Detaille!$H$5:$H${det_last_row}, "Second Œuvre", DQE_Detaille!$G$5:$G${det_last_row})'),
        ("SOUS-TOTAL TRAVAUX (HT)", f"=SUM(C{first_lot_row}:C{last_lot_row})"),
        (f"Honoraires Architecture & Suivi ({arch_rate * 100:.1f}%)", f"=C{row_sub}*{arch_rate}"),
        (f"Aléas & Imprévus Techniques ({cont_rate * 100:.1f}%)", f"=C{row_sub}*{cont_rate}"),
        ("TOTAL GÉNÉRAL HORS TAXES (HT)", f"=SUM(C{row_sub}:C{row_al})"),
        (f"TVA ({int(boq.tva_rate * 100)}%)", f"=C{row_tot_ht}*{boq.tva_rate}"),
        ("TOTAL GÉNÉRAL TOUTES TAXES COMPRISES (TTC)", f"=C{row_tot_ht}+C{row_tva}"),
        ("Coût estimé au m² SHOB (HT)", f"=C{row_tot_ht}/{boq.shob_m2}"),
        ("Coût estimé au m² SHOB (TTC)", f"=C{row_tot_ttc}/{boq.shob_m2}"),
    ]
    for label, formula in summary_rows:
        ws_recap.cell(row=row, column=2, value=label).font = bold_font
        ws_recap.cell(row=row, column=2).fill = tot_fill
        ws_recap.cell(row=row, column=2).border = border
        c_val = ws_recap.cell(row=row, column=3, value=formula)
        c_val.font = bold_font
        c_val.fill = tot_fill
        c_val.number_format = "#,##0.00"
        c_val.border = border
        row += 1

    if boq.include_labor:
        note_text = (
            f"Estimation Main d'Œuvre (Gros Œuvre: {boq.labor_gros_oeuvre_dzd:,.0f} DA | "
            f"Finition: {boq.labor_second_oeuvre_dzd:,.0f} DA | Total M.O: {boq.labor_total_dzd:,.0f} DA) — "
            f"Matériaux/Fournitures: {boq.materials_supply_total_dzd:,.0f} DA. "
            f"Détail par lot : feuille Main_Oeuvre."
        )
    else:
        note_text = (
            f"Base d'estimation : Fournitures et Matériaux Uniquement "
            f"(Montant HT matériaux) = {boq.materials_supply_total_dzd:,.0f} DA."
        )
    ws_recap.cell(
        row=row + 1,
        column=1,
        value=note_text,
    ).font = Font(name="Calibri", size=9.5, bold=True, color="334155")
    ws_recap.cell(
        row=row + 2,
        column=1,
        value=f"Arrêté le présent devis estimatif à la somme TTC de : {montant_dzd_en_lettres(boq.total_ttc_dzd)}.",
    ).font = Font(name="Calibri", size=10, bold=True, italic=True, color="1E3A8A")
    hypotheses = prices_meta.get("price_assumptions", {}).get("notes", [])
    if hypotheses:
        ws_recap.cell(
            row=row + 4,
            column=1,
            value="Hypothèses de prix : " + " • ".join(hypotheses[:3]),
        ).font = Font(name="Calibri", size=8.5, italic=True, color="64748B")

    ws_recap.column_dimensions["A"].width = 14
    ws_recap.column_dimensions["B"].width = 50
    ws_recap.column_dimensions["C"].width = 24
    ws_recap.column_dimensions["D"].width = 14

    # --- Sheet 2: DQE Détaillé ---
    ws_det = wb.create_sheet("DQE_Detaille")
    ws_det["A1"] = "BORDEREAU DES PRIX UNITAIRES & DEVIS QUANTITATIF DÉTAILLÉ"
    ws_det["A1"].font = Font(name="Calibri", size=13, bold=True, color="1E3A8A")
    det_headers = ["Lot", "Code Poste", "Désignation des Ouvrages", "Unité", "Quantité", "Prix Unitaire (DZD)", "Montant HT (DZD)", "Catégorie"]
    for col_idx, h in enumerate(det_headers, 1):
        c = ws_det.cell(row=4, column=col_idx, value=h)
        c.fill = hdr_fill
        c.font = hdr_font
        c.alignment = Alignment(horizontal="center")
        c.border = border

    # Fix SUMIF column on Sheet 1 to $G!
    for r_i in range(first_lot_row, last_lot_row + 1):
        lot_key = sorted_lots[r_i - first_lot_row][0]
        ws_recap.cell(row=r_i, column=3).value = (
            f'=SUMIF(DQE_Detaille!$A$5:$A${4 + len(boq.line_items)}, "{lot_key}", DQE_Detaille!$G$5:$G${4 + len(boq.line_items)})'
        )

    r_det = 5
    for item in boq.line_items:
        vals = [item.lot, item.code, item.label_fr, item.unit, item.quantity, item.unit_price_dzd]
        for col_idx, v in enumerate(vals, 1):
            cell = ws_det.cell(row=r_det, column=col_idx, value=v)
            cell.font = reg_font
            cell.border = border
            if col_idx in (5, 6):
                cell.number_format = "#,##0.00"
        c_tot = ws_det.cell(row=r_det, column=7, value=f"=E{r_det}*F{r_det}")
        c_tot.font = bold_font
        c_tot.number_format = "#,##0.00"
        c_tot.border = border
        c_cat = ws_det.cell(row=r_det, column=8, value="Gros Œuvre" if item.category == "gros_oeuvre" else "Second Œuvre")
        c_cat.font = reg_font
        c_cat.alignment = Alignment(horizontal="center")
        c_cat.border = border
        r_det += 1

    ws_det.cell(row=r_det, column=6, value="TOTAL TRAVAUX HT").font = bold_font
    c_grand = ws_det.cell(row=r_det, column=7, value=f"=SUM(G5:G{r_det - 1})")
    c_grand.font = bold_font
    c_grand.number_format = "#,##0.00"
    c_grand.fill = sub_fill
    c_grand.border = border

    for idx, w in enumerate([24, 28, 56, 10, 14, 20, 22, 16], 1):
        ws_det.column_dimensions[get_column_letter(idx)].width = w

    # --- Sheet 3: Matériaux Bruts ---
    ws_mat = wb.create_sheet("Materiaux_Bruts")
    ws_mat["A1"] = "ESTIMATION DES BESOINS EN MATÉRIAUX BRUTS (GROS ŒUVRE)"
    ws_mat["A1"].font = Font(name="Calibri", size=13, bold=True, color="1E3A8A")
    mat_headers = ["Matériau (FR)", "المادة (AR)", "Unité", "Quantité Estimée", "Prix Référence (DZD)", "Montant Estimatif (DZD)"]
    for col_idx, h in enumerate(mat_headers, 1):
        c = ws_mat.cell(row=4, column=col_idx, value=h)
        c.fill = hdr_fill
        c.font = hdr_font
        c.border = border

    rm_row = 5
    for rm in boq.raw_materials:
        for col_idx, val in enumerate([rm.label_fr, rm.label_ar, rm.unit, rm.quantity, rm.est_unit_price_dzd], 1):
            c = ws_mat.cell(row=rm_row, column=col_idx, value=val)
            c.font = reg_font
            c.border = border
            if col_idx in (4, 5):
                c.number_format = "#,##0.00"
        c_rm_tot = ws_mat.cell(row=rm_row, column=6, value=f"=D{rm_row}*E{rm_row}")
        c_rm_tot.font = bold_font
        c_rm_tot.number_format = "#,##0.00"
        c_rm_tot.border = border
        rm_row += 1

    for idx, w in enumerate([38, 32, 10, 18, 20, 22], 1):
        ws_mat.column_dimensions[get_column_letter(idx)].width = w

    # --- Sheet 3bis: Ventilation Main d'Œuvre / Matériaux par lot ---
    if boq.include_labor and boq.lot_labor_totals:
        ws_mo = wb.create_sheet("Main_Oeuvre")
        ws_mo["A1"] = "VENTILATION DE LA MAIN D'ŒUVRE ET DES MATÉRIAUX PAR LOT"
        ws_mo["A1"].font = Font(name="Calibri", size=13, bold=True, color="1E3A8A")
        ws_mo["A2"] = (
            f"{project.meta.project_name} ({project.meta.project_code}) — "
            f"Les prix unitaires du DQE sont des prix globaux incluant fournitures, main d'œuvre et matériel."
        )
        ws_mo["A2"].font = Font(name="Calibri", size=9.5, italic=True, color="475569")
        ws_mo["A3"] = (
            "Ventilation indicative établie à partir des taux moyens de main d'œuvre constatés sur le marché "
            "algérien du bâtiment (charges sociales et coûts indirects de main-d'œuvre inclus dans les prix unitaires)."
        )
        ws_mo["A3"].font = Font(name="Calibri", size=9, italic=True, color="64748B")
        mo_headers = [
            "N° Lot", "Désignation du Lot", "Montant HT (DZD)", "Taux MO moyen",
            "Main d'Œuvre (DZD)", "Matériaux & Fournitures (DZD)", "Part MO (%)",
        ]
        for col_idx, h in enumerate(mo_headers, 1):
            c = ws_mo.cell(row=5, column=col_idx, value=h)
            c.fill = hdr_fill
            c.font = hdr_font
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = border

        lot_rates = {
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
        mo_row = 6
        for lot_key, lot_amt in sorted(boq.lot_totals.items()):
            lot_num, lot_name = lot_key.split("_", 1)
            lab = boq.lot_labor_totals.get(lot_key, 0.0)
            mat = boq.lot_materials_totals.get(lot_key, 0.0)
            vals = [
                f"Lot {lot_num}",
                lot_name.replace("_", " "),
                lot_amt,
                lot_rates.get(lot_key, 0.35),
                lab,
                mat,
            ]
            for col_idx, v in enumerate(vals, 1):
                c = ws_mo.cell(row=mo_row, column=col_idx, value=v)
                c.font = reg_font
                c.border = border
                if col_idx in (3, 5, 6):
                    c.number_format = "#,##0.00"
                if col_idx == 4:
                    c.number_format = "0%"
            c_p = ws_mo.cell(row=mo_row, column=7, value=f"=IF(C{mo_row}=0,0,E{mo_row}/C{mo_row})")
            c_p.number_format = "0.0%"
            c_p.border = border
            mo_row += 1

        ws_mo.cell(row=mo_row, column=2, value="TOTAL TRAVAUX (HT)").font = bold_font
        ws_mo.cell(row=mo_row, column=2).fill = tot_fill
        ws_mo.cell(row=mo_row, column=2).border = border
        for col_idx, formula in ((3, f"=SUM(C6:C{mo_row - 1})"), (5, f"=SUM(E6:E{mo_row - 1})"), (6, f"=SUM(F6:F{mo_row - 1})")):
            c = ws_mo.cell(row=mo_row, column=col_idx, value=formula)
            c.font = bold_font
            c.fill = tot_fill
            c.number_format = "#,##0.00"
            c.border = border
        c_tp = ws_mo.cell(row=mo_row, column=7, value=f"=IF(C{mo_row}=0,0,E{mo_row}/C{mo_row})")
        c_tp.font = bold_font
        c_tp.fill = tot_fill
        c_tp.number_format = "0.0%"
        c_tp.border = border

        ws_mo.cell(
            row=mo_row + 2,
            column=1,
            value=(
                f"Contrôle : Main d'Œuvre Gros Œuvre {boq.labor_gros_oeuvre_dzd:,.2f} DA + "
                f"Main d'Œuvre Finition {boq.labor_second_oeuvre_dzd:,.2f} DA = "
                f"{boq.labor_total_dzd:,.2f} DA | Matériaux & Fournitures = {boq.materials_supply_total_dzd:,.2f} DA."
            ),
        ).font = Font(name="Calibri", size=9.5, bold=True, color="334155")
        ws_mo.cell(
            row=mo_row + 3,
            column=1,
            value=(
                "La main d'œuvre est déjà comprise dans chaque prix unitaire du DQE : elle ne s'ajoute pas au "
                "sous-total des travaux. Cette feuille sert au pilotage des équipes, à la paie chantier et à la "
                "négociation des tâcherons."
            ),
        ).font = Font(name="Calibri", size=9, italic=True, color="64748B")
        for idx, w in enumerate([12, 40, 20, 14, 20, 24, 12], 1):
            ws_mo.column_dimensions[get_column_letter(idx)].width = w

    # --- Sheet 4: Audit Urbanisme & Surfaces ---
    ws_urb = wb.create_sheet("Surfaces_Urbanisme")
    ws_urb["A1"] = "TABLEAU RÉCAPITULATIF DES SURFACES & CONFORMITÉ (DÉCRET 15-19 / RPA 2024)"
    ws_urb["A1"].font = Font(name="Calibri", size=13, bold=True, color="1E3A8A")
    urb_rows = [
        ("Superficie du Terrain (m²)", report.plot_area_m2),
        ("Emprise au Sol Bâtie (m²)", report.footprint_area_m2),
        ("Surface Hors Œuvre Brute SHOB Totale (m²)", report.total_shob_m2),
        ("Surface Habitable Estimée / SHON (m²)", report.total_habitable_m2),
        ("CES Réel / CES Max POS", f"{report.ces_actual:.3f} / {project.plot.ces_max:.3f}"),
        ("COS Réel / COS Max POS", f"{report.cos_actual:.3f} / {project.plot.cos_max:.3f}"),
        ("Hauteur Totale / Max POS (m)", f"{report.total_height_m:.2f} / {project.plot.max_height_m:.2f}"),
        ("Zone Sismique RPA 2024", report.rpa2024_zone),
        ("Classe de Sol", project.meta.soil_class),
        ("Zone Climatique DTR C3.2/4", report.climate_zone),
        ("Section Poteaux Retenue (cm)", f"{(project.grid.column_size_cm or report.recommended_column_cm)[0]}x{(project.grid.column_size_cm or report.recommended_column_cm)[1]}"),
        ("Nombre de Citernes d'Eau Enterrées", report.water_tank_count),
        ("Capacité Totale des Citernes (m³)", report.water_tank_capacity_m3),
    ]
    if project.forage is not None:
        urb_rows.extend(
            [
                ("Forage artésien — profondeur (m)", project.forage.drilling_depth_m),
                ("Forage artésien — débit nominal (m³/h)", project.forage.pump_flow_m3h),
                ("Forage artésien — pompe (kW)", project.forage.pump_power_kw),
                ("Citernes alimentées par le forage", f"{report.forage_connected_tanks} (remplissage {report.forage_fill_time_h:.1f} h)"),
            ]
        )
    if project.plot.perimeter_wall_height_m > 0.05:
        wall = perimeter_wall_metrics(project)
        urb_rows.extend(
            [
                ("Mur de Clôture Périphérique — hauteur (m)", wall["height_m"]),
                ("Mur de Clôture — épaisseur (m)", wall["thickness_m"]),
                ("Mur de Clôture — linéaire total (ml)", wall["length_m"]),
                ("Mur de Clôture — surface de parement (m²)", wall["area_m2"]),
                ("Portail d'entrée — largeur libre (m)", wall["gate_width_m"]),
                ("Poteaux BA de clôture (u)", wall["post_count"]),
            ]
        )
    for r_i, (k, v) in enumerate(urb_rows, 4):
        ws_urb.cell(row=r_i, column=1, value=k).font = bold_font
        ws_urb.cell(row=r_i, column=1).border = border
        ws_urb.cell(row=r_i, column=2, value=v).border = border

    r_room = 4 + len(urb_rows) + 2
    ws_urb.cell(row=r_room, column=1, value="Niveau").fill = hdr_fill
    ws_urb.cell(row=r_room, column=1).font = hdr_font
    ws_urb.cell(row=r_room, column=2, value="Pièce / Espace").fill = hdr_fill
    ws_urb.cell(row=r_room, column=2).font = hdr_font
    ws_urb.cell(row=r_room, column=3, value="Zone").fill = hdr_fill
    ws_urb.cell(row=r_room, column=3).font = hdr_font
    ws_urb.cell(row=r_room, column=4, value="Surface (m²)").fill = hdr_fill
    ws_urb.cell(row=r_room, column=4).font = hdr_font
    r_room += 1
    for fl in project.floors:
        for rm in fl.rooms:
            ws_urb.cell(row=r_room, column=1, value=fl.name_fr).border = border
            ws_urb.cell(row=r_room, column=2, value=rm.name_fr).border = border
            ws_urb.cell(row=r_room, column=3, value=rm.zone).border = border
            c_a = ws_urb.cell(row=r_room, column=4, value=rm.area_m2)
            c_a.number_format = "0.00"
            c_a.border = border
            r_room += 1

    ws_urb.column_dimensions["A"].width = 42
    ws_urb.column_dimensions["B"].width = 28
    ws_urb.column_dimensions["C"].width = 18
    ws_urb.column_dimensions["D"].width = 16

    # --- Sheet 5: Citernes d'Eau (si projet équipé) ---
    if project.water_tanks:
        ws_tank = wb.create_sheet("Citernes_Eau")
        ws_tank["A1"] = "FICHE TECHNIQUE DES CITERNES D'EAU ENTERRÉES (BÉTON ARMÉ HYDROFUGE)"
        ws_tank["A1"].font = Font(name="Calibri", size=13, bold=True, color="1E3A8A")
        t_headers = [
            "ID", "Usage", "X (m)", "Y (m)", "Largeur HT (m)", "Profondeur HT (m)",
            "Largeur int. (m)", "Profondeur int. (m)", "H utile (m)", "Revanche (m)",
            "Ép. voile (m)", "Ép. radier/dalle (m)", "Remblai couverture (m)", "Capacité (m³)",
        ]
        for col_idx, h in enumerate(t_headers, 1):
            c = ws_tank.cell(row=4, column=col_idx, value=h)
            c.fill = hdr_fill
            c.font = hdr_font
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = border
        tr = 5
        for t in project.water_tanks:
            vals = [
                t.id, t.purpose, t.x, t.y, t.width_m, t.depth_m,
                t.inner_w_m, t.inner_h_m, t.useful_depth_m, t.freeboard_m,
                t.wall_thickness_m, t.slab_thickness_m, t.cover_m, t.capacity_m3,
            ]
            for col_idx, v in enumerate(vals, 1):
                c = ws_tank.cell(row=tr, column=col_idx, value=v)
                c.font = reg_font
                c.border = border
                if isinstance(v, float):
                    c.number_format = "#,##0.00"
            tr += 1
        ws_tank.cell(row=tr + 1, column=1, value=f"Capacité totale de stockage : {report.water_tank_capacity_m3:.2f} m³").font = bold_font
        ws_tank.cell(row=tr + 2, column=1, value="Étanchéité intérieure hydrofuge + résine alimentaire, regard de visite 60×60 avec tampon fonte, raccordement hydraulique complet avec vannes et essais d'étanchéité.").font = Font(name="Calibri", size=9, italic=True, color="475569")
        for idx, w in enumerate([18, 14, 10, 10, 14, 16, 14, 16, 12, 12, 12, 16, 16, 14], 1):
            ws_tank.column_dimensions[get_column_letter(idx)].width = w

    # --- Sheet 6: Forage artésien (si projet équipé) ---
    if project.forage is not None:
        fg = project.forage
        ws_for = wb.create_sheet("Forage_Eau")
        ws_for["A1"] = "FICHE TECHNIQUE DU FORAGE ARTÉSIEN D'ALIMENTATION EN EAU"
        ws_for["A1"].font = Font(name="Calibri", size=13, bold=True, color="1E3A8A")
        ws_for["A2"] = (
            f"{project.meta.project_name} ({project.meta.project_code}) — "
            f"Forage {fg.id} : Ø {fg.drilling_diameter_mm} mm, profondeur {fg.drilling_depth_m:.1f} m, "
            f"pompe immergée {fg.pump_power_kw:.1f} kW / {fg.pump_flow_m3h:.1f} m³/h / HMT {fg.pump_head_m:.0f} m"
        )
        ws_for["A2"].font = Font(name="Calibri", size=10, italic=True, color="475569")
        f_headers = ["Paramètre", "Valeur", "Unité / Observation"]
        for col_idx, h in enumerate(f_headers, 1):
            c = ws_for.cell(row=4, column=col_idx, value=h)
            c.fill = hdr_fill
            c.font = hdr_font
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = border
        tank_lookup = {t.id: t for t in project.water_tanks}
        connected_ids = fg.tank_ids or [t.id for t in project.water_tanks]
        connected = [tank_lookup[tid] for tid in connected_ids if tid in tank_lookup]
        conn_cap = sum(t.capacity_m3 for t in connected)
        fill_h = round(conn_cap / fg.pump_flow_m3h, 1) if fg.pump_flow_m3h > 0 else 0.0
        for_header_rows = [
            ("Identifiant du forage", fg.id, "—"),
            ("Coordonnées de l'axe", f"X = {fg.x:.2f} / Y = {fg.y:.2f}", "m (origine Sud-Ouest du terrain)"),
            ("Profondeur de forage", f"{fg.drilling_depth_m:.2f}", "m"),
            ("Diamètre de forage", f"{fg.drilling_diameter_mm}", "mm (boue / rotary)"),
            ("Tubage PVC PN16", f"Ø {fg.casing_diameter_mm} mm", "Crépines sur zone captante"),
            ("Zone crépinée (screen)", f"{fg.screen_top_m:.2f} → {fg.screen_bottom_m:.2f}", "m de profondeur"),
            ("Niveau statique estimé de la nappe", f"{fg.water_table_depth_m:.2f}", "m / terrain naturel"),
            ("Pompe immergée — débit nominal", f"{fg.pump_flow_m3h:.2f}", "m³/h"),
            ("Pompe immergée — HMT", f"{fg.pump_head_m:.2f}", "mCE"),
            ("Pompe immergée — puissance", f"{fg.pump_power_kw:.2f}", "kW (triphasé 400 V)"),
            ("Câble d'alimentation + tranchée", f"{fg.electrical_cable_length_m:.1f}", "m"),
            ("Citernes alimentées", f"{len(connected)} : " + ", ".join(connected_ids), "Remplissage par robinets à flotteur"),
            ("Capacité totale alimentée", f"{conn_cap:.2f}", "m³"),
            ("Temps théorique de remplissage complet", f"{fill_h:.1f}", "heures (sans consommation simultanée)"),
            ("Désinfection / chloration", "Oui — pompe doseuse" if fg.disinfection else "Non", "Citerne AEP (eau potable)"),
            ("Protection de la tête de forage", f"Dalle BA {2 * fg.protection_radius_m:.1f} × {2 * fg.protection_radius_m:.1f}", "m + capot métallique cadenassé"),
            ("Espace de protection (rayon)", f"{fg.protection_radius_m:.2f}", "m autour de l'axe"),
        ]
        fr = 5
        for label, val, unit in for_header_rows:
            ws_for.cell(row=fr, column=1, value=label).font = bold_font
            ws_for.cell(row=fr, column=1).border = border
            ws_for.cell(row=fr, column=2, value=val).font = reg_font
            ws_for.cell(row=fr, column=2).border = border
            ws_for.cell(row=fr, column=3, value=unit).font = reg_font
            ws_for.cell(row=fr, column=3).border = border
            fr += 1
        ws_for.cell(
            row=fr + 1,
            column=1,
            value=(
                "Principe de fonctionnement : la pompe immergée refoule l'eau du forage vers les deux citernes "
                "enterrées par une conduite PEHD PN16 Ø 63 mm enterrée ; chaque citerne est équipée d'un robinet "
                "à flotteur (arrêt automatique au niveau max), d'une vanne d'isolement et d'un clapet anti-retour. "
                "La citerne AEP est désinfectée par pompe doseuse ; la citerne incendie reste en réserve dédiée. "
                "Le réseau public ADE est conservé en secours (raccordement prévu au lot 08)."
            ),
        ).font = Font(name="Calibri", size=9, italic=True, color="475569")
        ws_for.cell(
            row=fr + 2,
            column=1,
            value=(
                "Essais et réception : développement et essai de pompage (débit d'exploitation), analyses "
                "physico-chimiques et bactériologiques de l'eau, essai d'étanchéité des conduites, mise en service "
                "et réglage des flotteurs et de l'armoire automatique."
            ),
        ).font = Font(name="Calibri", size=9, italic=True, color="475569")
        for idx, w in enumerate([42, 40, 44], 1):
            ws_for.column_dimensions[get_column_letter(idx)].width = w

    # --- Sheet 7: Mur de clôture périphérique (si projet clôturé) ---
    wall_metrics = perimeter_wall_metrics(project)
    if wall_metrics["height_m"] > 0.05:
        ws_wall = wb.create_sheet("Mur_Cloture")
        ws_wall["A1"] = "FICHE TECHNIQUE DU MUR DE CLÔTURE PÉRIPHÉRIQUE"
        ws_wall["A1"].font = Font(name="Calibri", size=13, bold=True, color="1E3A8A")
        ws_wall["A2"] = (
            f"{project.meta.project_name} ({project.meta.project_code}) — "
            f"Mur de clôture h = {wall_metrics['height_m']:.2f} m sur {wall_metrics['length_m']:.2f} ml "
            f"(surface de parement {wall_metrics['area_m2']:.2f} m²)"
        )
        ws_wall["A2"].font = Font(name="Calibri", size=10, italic=True, color="475569")
        w_headers = ["Paramètre", "Valeur", "Unité / Observation"]
        for col_idx, h in enumerate(w_headers, 1):
            c = ws_wall.cell(row=4, column=col_idx, value=h)
            c.fill = hdr_fill
            c.font = hdr_font
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = border
        wall_rows = [
            ("Hauteur totale du mur", f"{wall_metrics['height_m']:.2f}", "m (au-dessus du terrain naturel)"),
            ("Épaisseur du mur", f"{wall_metrics['thickness_m']:.2f}", "m (agglos 15 cm + enduit 2 faces)"),
            ("Linéaire total clôturé", f"{wall_metrics['length_m']:.2f}", "ml (périmètre moins réservation du portail)"),
            ("Surface de parement", f"{wall_metrics['area_m2']:.2f}", "m² (linéaire × hauteur)"),
            ("Portail d'entrée", f"{wall_metrics['gate_width_m']:.2f}", f"m de large × {wall_metrics['height_m']:.2f} m de haut (2 battants)"),
            ("Poteaux BA de clôture", f"{wall_metrics['post_count']:.0f}", f"u — espacement {wall_metrics['post_spacing_m']:.2f} m"),
            ("Fondation", "Semelle filante BA 0.40 × 0.35 m", "Profondeur d'assise 0.80 m, béton dosé à 350 kg/m³"),
            ("Structure verticale", "Poteaux BA 0.25 × 0.30 m", "Armature longitudinale HA10 + cadres HA6, enrobage 5 cm"),
            ("Maçonnerie", "Agglos 15 cm, joints croisés", "Montage sur arase de semelle, arase d'étanchéité à 0.15 m"),
            ("Finition", "Couvertine béton + enduit ciment hydrofuge 2 faces + peinture acrylique", "Ravalement des 2 faces + arête supérieure"),
            ("Interface avec le portail", "Poteaux BA de portail 0.30 × 0.30 m", "Chainage d'about, seuil béton désolidarisé"),
        ]
        wr = 5
        for label, val, unit in wall_rows:
            ws_wall.cell(row=wr, column=1, value=label).font = bold_font
            ws_wall.cell(row=wr, column=1).border = border
            ws_wall.cell(row=wr, column=2, value=val).font = reg_font
            ws_wall.cell(row=wr, column=2).border = border
            ws_wall.cell(row=wr, column=3, value=unit).font = reg_font
            ws_wall.cell(row=wr, column=3).border = border
            wr += 1
        # --- Cost breakdown of the closure package ---
        fdn_code, sup_code, gate_code = wall_bpu_post_codes(wall_metrics["height_m"])
        wall_items = [li for li in boq.line_items if li.code in {fdn_code, sup_code, gate_code}]
        wr += 1
        c = ws_wall.cell(row=wr, column=1, value="DÉCOMPOSITION DU PRIX DU POSTE CLÔTURE (base marché décembre 2026)")
        c.font = Font(name="Calibri", size=11, bold=True, color="1E3A8A")
        wr += 1
        cost_headers = ["Code", "Désignation", "Unité", "Quantité", "Prix Unitaire (DZD)", "Montant HT (DZD)"]
        for col_idx, h in enumerate(cost_headers, 1):
            c = ws_wall.cell(row=wr, column=col_idx, value=h)
            c.fill = hdr_fill
            c.font = hdr_font
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = border
        wr += 1
        for li in wall_items:
            vals = [li.code, li.label_fr, li.unit, li.quantity, li.unit_price_dzd]
            for col_idx, v in enumerate(vals, 1):
                cell = ws_wall.cell(row=wr, column=col_idx, value=v)
                cell.font = reg_font
                cell.border = border
                if col_idx in (4, 5):
                    cell.number_format = "#,##0.00"
            c_tot = ws_wall.cell(row=wr, column=6, value=f"=D{wr}*E{wr}")
            c_tot.font = bold_font
            c_tot.number_format = "#,##0.00"
            c_tot.border = border
            wr += 1
        wall_total = sum(li.total_dzd for li in wall_items)
        c = ws_wall.cell(row=wr, column=2, value="TOTAL POSTE CLÔTURE (HT)")
        c.font = Font(name="Calibri", size=10, bold=True, color="0F172A")
        c.fill = tot_fill
        c.border = border
        c_tot = ws_wall.cell(row=wr, column=6, value=wall_total)
        c_tot.font = Font(name="Calibri", size=10, bold=True, color="0F172A")
        c_tot.number_format = "#,##0.00"
        c_tot.fill = tot_fill
        c_tot.border = border
        wr += 1
        c = ws_wall.cell(row=wr, column=2, value="Prix moyen de la clôture (DA / m² de parement)")
        c.font = Font(name="Calibri", size=9.5, italic=True, color="475569")
        c = ws_wall.cell(row=wr, column=6, value=round(wall_total / wall_metrics["area_m2"], 2))
        c.font = Font(name="Calibri", size=9.5, italic=True, color="475569")
        c.number_format = "#,##0.00"
        wr += 2
        ws_wall.cell(
            row=wr,
            column=1,
            value=(
                "Méthode de prix : les ouvrages de fondation (semelle, poteaux, ferraillage, fouilles) sont facturés "
                "au mètre linéaire — poste invariant avec la hauteur du mur — et la superstructure (maçonnerie, "
                "couvertine, enduit, peinture) au m² de parement. Le prix unitaire au m² de mur est donc dégressif "
                "avec la hauteur (h = 1.50 m : 10 500 DA/m² composites ; h = 3.00 m : ouvrages de fondation au ml "
                "+ superstructure au m²). Les prix sont exprimés en DZD HT, fournitures et main d'œuvre incluses, "
                "base marché décembre 2026 (indice régional appliqué au devis)."
            ),
        ).font = Font(name="Calibri", size=9, italic=True, color="475569")
        for idx, w in enumerate([42, 44, 46, 14, 20, 20], 1):
            ws_wall.column_dimensions[get_column_letter(idx)].width = w

    out_xlsx.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_xlsx)
    return out_xlsx


def export_notice_pdf(
    project: ProjectSpec,
    report: ValidationReport,
    boq: BoqReport,
    out_pdf: Path,
) -> Path:
    """Export official Permis de Construire Descriptive Notice & Cost Summary PDF."""
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(str(out_pdf), pagesize=A4, rightMargin=1.8 * cm, leftMargin=1.8 * cm, topMargin=1.8 * cm, bottomMargin=1.8 * cm)
    styles = getSampleStyleSheet()
    title_st = ParagraphStyle("TitleDZ", parent=styles["Heading1"], fontSize=15, textColor=colors.HexColor("#1E3A8A"), spaceAfter=6)
    h2_st = ParagraphStyle("H2DZ", parent=styles["Heading2"], fontSize=11.5, textColor=colors.HexColor("#0F172A"), spaceBefore=10, spaceAfter=4)
    body_st = ParagraphStyle("BodyDZ", parent=styles["Normal"], fontSize=9.5, leading=13)

    story = []
    story.append(Paragraph(f"DOSSIER TECHNIQUE & ESTIMATIF — {project.meta.project_name}", title_st))
    client_display = project.meta.client_name.strip() or "________________________"
    story.append(Paragraph(f"<b>Code Projet:</b> {project.meta.project_code} | <b>Wilaya:</b> {report.wilaya_info['name_fr']} ({project.meta.commune}) | <b>Maître d'Ouvrage:</b> {client_display}", body_st))
    story.append(Paragraph(f"<b>Bureau d'Études:</b> {project.meta.architect_name}", body_st))
    story.append(Spacer(1, 0.35 * cm))

    story.append(Paragraph("1. Notice Descriptive & Urbanistique (Décret Exécutif n° 15-19)", h2_st))
    story.append(Paragraph(
        f"Le présent projet concerne la construction d'un bâtiment de type <b>{project.meta.building_type.replace('_', ' ')}</b> "
        f"en <b>R+{max(0, len([f for f in project.floors if f.level >= 0]) - 1)}</b> implanté sur un terrain de "
        f"<b>{report.plot_area_m2:.2f} m²</b> ({project.plot.width_m:.2f} m x {project.plot.depth_m:.2f} m). "
        f"L'emprise au sol bâtie est de <b>{report.footprint_area_m2:.2f} m²</b> (CES = <b>{report.ces_actual:.3f}</b> <= {project.plot.ces_max:.3f}), "
        f"la surface de plancher brute (SHOB) est de <b>{report.total_shob_m2:.2f} m²</b> (COS = <b>{report.cos_actual:.3f}</b> <= {project.plot.cos_max:.3f}) "
        f"pour une surface habitable estimée de <b>{report.total_habitable_m2:.2f} m²</b>. "
        f"La hauteur totale à l'acrotère est de <b>{report.total_height_m:.2f} m</b>.",
        body_st,
    ))

    story.append(Paragraph("2. Dispositions Parasismiques & Thermiques (RPA 2024 / CBA 93 / DTR C3.2/4)", h2_st))
    col_cm = project.grid.column_size_cm or report.recommended_column_cm
    story.append(Paragraph(
        f"• <b>Sismicité (RPA 2024 - DTR B-C 2.48):</b> Zone sismique <b>{report.rpa2024_zone}</b>, Sol de fondation classe <b>{project.meta.soil_class}</b>.<br/>"
        f"• <b>Structure (CBA 93):</b> Portiques auto-stables en béton armé (poteaux {col_cm[0]}x{col_cm[1]} cm, planchers corps creux) sur semelles isolées et longrines.<br/>"
        f"• <b>Thermique (DTR C3.2/4):</b> Zone climatique <b>{report.climate_zone}</b> — Enveloppe en double paroi isolée de 30 cm (brique 12T + lame d'air + brique 8T) et étanchéité terrasse isolée.<br/>"
        f"• <b>Note locale:</b> {report.wilaya_info['design_note']}",
        body_st,
    ))

    if project.water_tanks:
        tank_lines = []
        for t in project.water_tanks:
            purpose_fr = {
                "incendie": "réserve incendie",
                "aep": "alimentation en eau potable (AEP)",
                "arrosage": "arrosage",
                "technique": "usage technique",
            }.get(t.purpose, t.purpose)
            tank_lines.append(
                f"• <b>{t.id} — {purpose_fr} :</b> ouvrage enterré en béton armé hydrofuge dosé à 400 kg/m³, "
                f"dimensions intérieures utiles <b>{t.inner_w_m:.2f} × {t.inner_h_m:.2f} m</b> (hors-tout {t.width_m:.2f} × {t.depth_m:.2f} m), "
                f"hauteur utile d'eau <b>{t.useful_depth_m:.2f} m</b>, revanche {t.freeboard_m:.2f} m, voiles BA ép. {t.wall_thickness_m*100:.0f} cm, "
                f"radier et dalle de couverture ép. {t.slab_thickness_m*100:.0f} cm, remblai de couverture {t.cover_m:.2f} m — "
                f"capacité utile <b>{t.capacity_m3:.1f} m³</b>, implantée en X [{t.x:.2f} → {t.x2:.2f}] / Y [{t.y:.2f} → {t.y2:.2f}], "
                f"étanchéité intérieure hydrofuge + résine alimentaire, regard de visite 60×60 avec tampon fonte et raccordement hydraulique complet."
            )
        story.append(Paragraph("2bis. Citernes d'Eau Enterrées (Ouvrages Annexes)", h2_st))
        story.append(Paragraph(
            f"Le projet comporte <b>{report.water_tank_count} citernes d'eau enterrées</b> totalisant une capacité utile de "
            f"<b>{report.water_tank_capacity_m3:.2f} m³</b>, dimensionnées pour la sécurité incendie et l'alimentation en eau du complexe.<br/>"
            + "<br/>".join(tank_lines),
            body_st,
        ))

    if project.forage is not None:
        fg = project.forage
        tank_lookup = {t.id: t for t in project.water_tanks}
        conn_ids = fg.tank_ids or [t.id for t in project.water_tanks]
        conn_tanks = [tank_lookup[tid] for tid in conn_ids if tid in tank_lookup]
        conn_cap = sum(t.capacity_m3 for t in conn_tanks)
        fill_h = conn_cap / fg.pump_flow_m3h if fg.pump_flow_m3h > 0 else 0.0
        story.append(Paragraph("2ter. Forage Artésien d'Alimentation en Eau (Ouvrage Annexe)", h2_st))
        story.append(Paragraph(
            f"Le projet comporte un <b>forage artésien équipé {fg.id}</b>, implanté à l'Est des citernes "
            f"(coordonnées X = {fg.x:.2f} m / Y = {fg.y:.2f} m, zone de protection R = {fg.protection_radius_m:.2f} m). "
            f"Caractéristiques : forage vertical <b>Ø {fg.drilling_diameter_mm} mm</b> à la boue/rotary sur "
            f"<b>{fg.drilling_depth_m:.2f} m</b> de profondeur, tubage PVC PN16 Ø {fg.casing_diameter_mm} mm avec "
            f"crépines sur la zone captante ({fg.screen_top_m:.2f} → {fg.screen_bottom_m:.2f} m), massif filtrant "
            f"gravier 3/8 et cimentation annulaire, développement et essai de pompage. "
            f"Niveau statique estimé de la nappe : {fg.water_table_depth_m:.2f} m. "
            f"Équipement : <b>pompe immergée inox {fg.pump_power_kw:.1f} kW</b> ({fg.pump_flow_m3h:.1f} m³/h, "
            f"HMT {fg.pump_head_m:.0f} mCE), colonne de refoulement et câble de sécurité, armoire de commande avec "
            f"protection manque d'eau et sondes de niveau, alimentation électrique sur "
            f"{fg.electrical_cable_length_m:.0f} m de tranchée.<br/>"
            f"<b>Alimentation des citernes :</b> le forage refoule vers <b>{len(conn_tanks)} citernes</b> "
            f"({', '.join(conn_ids)} ; capacité totale {conn_cap:.0f} m³) par conduite PEHD PN16 Ø 63 mm enterrée, "
            f"avec vannes d'isolement, clapets anti-retour, compteur et robinets à flotteur pour arrêt automatique "
            f"au niveau maximum. Temps théorique de remplissage complet : <b>{fill_h:.1f} h</b> à {fg.pump_flow_m3h:.1f} m³/h. "
            + ("La citerne AEP est équipée d'une <b>station de chloration / désinfection</b> par pompe doseuse. " if fg.disinfection else "")
            + f"Protection de la tête de forage : dalle BA {2 * fg.protection_radius_m:.1f} × {2 * fg.protection_radius_m:.1f} m, "
            f"murette, capot métallique cadenassé et plaque signalétique. Le raccordement public ADE est conservé en secours. "
            f"Analyses physico-chimiques et bactériologiques de l'eau et essais de réception inclus.",
            body_st,
        ))

    wall_metrics = perimeter_wall_metrics(project)
    if wall_metrics["height_m"] > 0.05:
        wall_h = wall_metrics["height_m"]
        wall_t = wall_metrics["thickness_m"]
        wall_len = wall_metrics["length_m"]
        wall_area = wall_metrics["area_m2"]
        gate_w = wall_metrics["gate_width_m"]
        fdn_code, sup_code, gate_code = wall_bpu_post_codes(wall_h)
        wall_items = [
            li
            for li in boq.line_items
            if li.code in {fdn_code, sup_code, gate_code}
        ]
        wall_total = sum(li.total_dzd for li in wall_items)
        story.append(Paragraph("2quater. Mur de Clôture Périphérique (Ouvrage Annexe)", h2_st))
        detail_txt = (
            "Le terrain est ceinturé par un <b>mur de clôture périphérique d'une hauteur de "
            f"<b>{wall_h:.2f} m</b></b> (épaisseur {wall_t * 100:.0f} cm), développé sur une longueur totale de "
            f"<b>{wall_len:.2f} ml</b> (périmètre {2 * (project.plot.width_m + project.plot.depth_m):.2f} ml "
            f"moins la réservation du portail de {gate_w:.2f} m), soit une surface de parement de "
            f"<b>{wall_area:.2f} m²</b>. "
            "La construction comprend : fouilles et remblais d'assise, <b>semelle filante en béton armé</b> "
            "(section 0.40 × 0.35 m, profondeur d'assise 0.80 m), <b>poteaux en béton armé de section 0.25 × 0.30 m "
            f"espacés de {wall_metrics['post_spacing_m']:.2f} m</b> (environ {wall_metrics['post_count']:.0f} poteaux), "
            "maçonnerie d'agglos 15 cm, <b>couvertine béton</b> en tête de mur, enduit ciment hydrofuge et peinture "
            "acrylique sur les deux faces. L'accès est assuré par un <b>portail métallique à deux battants de "
            f"{gate_w:.2f} m de large × {wall_h:.2f} m de haut</b>, sur poteaux en béton armé, avec pose, ferronnerie "
            "et Branchement électrique pour l'ouverture motorisée.<br/>"
            "<b>Décomposition de prix (base marché décembre 2026, fournitures + main d'œuvre) :</b> les ouvrages de "
            "fondation sont facturés au mètre linéaire (poste invariant quelle que soit la hauteur) et la superstructure "
            "au m² de parement ; le prix unitaire au m² de mur est donc dégressif avec la hauteur du mur. "
            f"<b>Coût du poste « mur de clôture » : {wall_total:,.2f} DA HT</b> "
            f"({wall_total / wall_area:,.2f} DA/m² de parement, {'incluant' if boq.include_labor else 'hors'} la main d'œuvre)."
        )
        story.append(Paragraph(detail_txt, body_st))
        if wall_items:
            wall_tbl = [["Poste", "Désignation", "Qté", "Unité", "PU (DZD)", "Montant HT (DZD)"]]
            for li in wall_items:
                wall_tbl.append([
                    li.code,
                    li.label_fr,
                    f"{li.quantity:,.2f}",
                    li.unit,
                    f"{li.unit_price_dzd:,.2f}",
                    f"{li.total_dzd:,.2f}",
                ])
            wall_tbl.append(["", "TOTAL POSTE CLÔTURE (HT)", "", "", "", f"{wall_total:,.2f}"])
            w_tbl = Table(wall_tbl, colWidths=[3.4 * cm, 6.6 * cm, 1.5 * cm, 1.1 * cm, 2.2 * cm, 2.4 * cm], repeatRows=1)
            w_tbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                        ("FONTSIZE", (0, 0), (-1, -1), 7.4),
                        ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
                        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#EFF6FF")),
                        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                    ]
                )
            )
            story.append(Spacer(1, 0.15 * cm))
            story.append(w_tbl)
            story.append(Spacer(1, 0.15 * cm))

    story.append(Paragraph("3. Synthèse Estimative des Coûts (Monnaie: DZD)", h2_st))
    tbl_data = [["Lot", "Désignation", "Montant HT (DZD)"]]
    for lot_key, amt in sorted(boq.lot_totals.items()):
        lot_num, lot_name = lot_key.split("_", 1)
        tbl_data.append([f"Lot {lot_num}", lot_name.replace("_", " "), f"{amt:,.2f}"])
    fees_cfg = load_prices_data()["fees_and_taxes"]
    arch_rate = float(fees_cfg["architecture_engineering_rate"])
    cont_rate = float(fees_cfg["contingency_rate"])
    tbl_data.append(["", "Dont Phase Gros Œuvre (Structure & Enveloppe, HT)", f"{boq.gros_oeuvre_ht_dzd:,.2f}"])
    tbl_data.append(["", "Dont Corps d'État Secondaires (Finition, HT)", f"{boq.second_oeuvre_ht_dzd:,.2f}"])
    tbl_data.append(["", "Sous-total Travaux (HT)", f"{boq.subtotal_travaux_ht_dzd:,.2f}"])
    tbl_data.append(["", f"Honoraires & Aléas ({(arch_rate + cont_rate) * 100:.1f}%)", f"{(boq.honoraires_dzd + boq.alea_imprevus_dzd):,.2f}"])
    tbl_data.append(["", "TOTAL GÉNÉRAL HT", f"{boq.total_ht_dzd:,.2f}"])
    tbl_data.append(["", f"TVA ({int(boq.tva_rate * 100)}%)", f"{boq.tva_dzd:,.2f}"])
    tbl_data.append(["", "TOTAL GÉNÉRAL TTC (DZD)", f"{boq.total_ttc_dzd:,.2f}"])
    tbl_data.append(["", "Ratio Coût / m² SHOB (TTC)", f"{boq.cost_per_m2_ttc_dzd:,.2f} DA/m²"])

    tbl = Table(tbl_data, colWidths=[2.3 * cm, 10.2 * cm, 4.7 * cm])
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("ALIGN", (2, 1), (2, -1), "RIGHT"),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("BACKGROUND", (0, -2), (-1, -1), colors.HexColor("#EFF6FF")),
                ("FONTNAME", (0, -4), (-1, -1), "Helvetica-Bold"),
            ]
        )
    )
    story.append(Spacer(1, 0.2 * cm))
    story.append(tbl)
    story.append(Spacer(1, 0.2 * cm))
    if boq.include_labor:
        story.append(Paragraph(
            f"<b>Ventilation indicative Fournitures / Main d'Œuvre (HT travaux):</b> "
            f"Main d'Œuvre Gros Œuvre = <b>{boq.labor_gros_oeuvre_dzd:,.2f} DA</b> | "
            f"Main d'Œuvre Finition = <b>{boq.labor_second_oeuvre_dzd:,.2f} DA</b> | "
            f"Total Main d'Œuvre = <b>{boq.labor_total_dzd:,.2f} DA</b> | "
            f"Matériaux & Fournitures = <b>{boq.materials_supply_total_dzd:,.2f} DA</b>.",
            body_st,
        ))
        if boq.lot_labor_totals:
            mo_data = [["Lot", "Désignation", "Montant HT", "Main d'Œuvre", "Matériaux"]]
            for lot_key, lot_amt in sorted(boq.lot_totals.items()):
                lot_num, lot_name = lot_key.split("_", 1)
                mo_data.append([
                    f"Lot {lot_num}",
                    lot_name.replace("_", " "),
                    f"{lot_amt:,.2f}",
                    f"{boq.lot_labor_totals.get(lot_key, 0.0):,.2f}",
                    f"{boq.lot_materials_totals.get(lot_key, 0.0):,.2f}",
                ])
            mo_data.append([
                "",
                "TOTAL TRAVAUX (HT)",
                f"{boq.subtotal_travaux_ht_dzd:,.2f}",
                f"{boq.labor_total_dzd:,.2f}",
                f"{boq.materials_supply_total_dzd:,.2f}",
            ])
            mo_tbl = Table(mo_data, colWidths=[1.4 * cm, 6.4 * cm, 3.2 * cm, 3.2 * cm, 3.2 * cm])
            mo_tbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#334155")),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                        ("FONTSIZE", (0, 0), (-1, -1), 8),
                        ("ALIGN", (2, 1), (4, -1), "RIGHT"),
                        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#EFF6FF")),
                        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                    ]
                )
            )
            story.append(Spacer(1, 0.15 * cm))
            story.append(mo_tbl)
            story.append(Paragraph(
                "La main d'œuvre est incluse dans les prix unitaires du DQE (elle ne s'ajoute pas au sous-total) ; "
                "cette ventilation par lot est destinée au pilotage des équipes et à la paie chantier.",
                ParagraphStyle("MoNote", parent=body_st, fontSize=8, leading=10.5, textColor=colors.HexColor("#475569")),
            ))
    else:
        story.append(Paragraph(
            f"<b>Base d'estimation : Fournitures et Matériaux Uniquement</b> "
            f"(Montant HT matériaux) = <b>{boq.materials_supply_total_dzd:,.2f} DA</b>.",
            body_st,
        ))
    story.append(Spacer(1, 0.15 * cm))
    pm = load_prices_data().get("metadata", {})
    story.append(Paragraph(
        f"<b>Hypothèses de prix :</b> prix unitaires issus de l'enquête marché BTP Algérie — {pm.get('reference_date', '2026')} ; "
        f"base : {pm.get('base_region', 'Alger / Centre')} ; indice wilaya appliqué : {boq.wilaya_cost_index:.2f} ; "
        f"gamme de finition {boq.finishing_tier} ; TVA {int(boq.tva_rate * 100)}% en pied de devis. "
        f"Fourchette d'incertitude indicative : ±8% fournitures, ±10% exécution.",
        body_st,
    ))
    story.append(Spacer(1, 0.1 * cm))
    story.append(Paragraph(
        f"<i>Arrêté le présent devis estimatif à la somme toutes taxes comprises de : <b>{montant_dzd_en_lettres(boq.total_ttc_dzd)}</b>.</i>",
        body_st,
    ))

    if boq.raw_materials:
        story.append(Paragraph("4. Besoins Estimés en Matériaux Bruts", h2_st))
        rm_data = [["Matériau", "Unité", "Quantité", "Montant Est. (DZD)"]]
        for rm in boq.raw_materials:
            rm_data.append([rm.label_fr, rm.unit, f"{rm.quantity:,.2f}", f"{rm.est_total_dzd:,.2f}"])
        rm_tbl = Table(rm_data, colWidths=[8.5 * cm, 2.0 * cm, 3.0 * cm, 3.7 * cm])
        rm_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#334155")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("ALIGN", (2, 1), (3, -1), "RIGHT"),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ]
            )
        )
        story.append(rm_tbl)

    doc.build(story)
    return out_pdf
