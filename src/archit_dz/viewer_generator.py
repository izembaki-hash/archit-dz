"""Standalone Interactive HTML5 CAD & Algerian Cost Studio Generator."""

from __future__ import annotations

import json
import re
from pathlib import Path

from .algeria_data import load_prices_data
from .boq_calculator import BoqReport, calculate_boq
from .cad_renderer import RenderedDrawings
from .schemas import ProjectSpec
from .validator import ValidationReport


def _strip_svg_xml_header(svg_text: str) -> str:
    svg_text = re.sub(r"<\?xml[^>]+\?>", "", svg_text)
    svg_text = re.sub(r"<!DOCTYPE[^>]+>", "", svg_text)
    return svg_text.strip()


def generate_html_studio(
    project: ProjectSpec,
    report: ValidationReport,
    boq: BoqReport,
    drawings: RenderedDrawings,
    out_html: Path,
) -> Path:
    """Create a standalone single-file HTML5 CAD Viewer & DZD Cost Simulator."""
    tabs: list[dict[str, str]] = []
    tabs.append({"id": "plan_masse", "label": "Plan de Masse | مخطط الكتلة", "svg": _strip_svg_xml_header(drawings.plan_masse_svg.read_text(encoding="utf-8"))})
    for fl in project.floors:
        lv = fl.level
        tabs.append({
            "id": f"floor_{lv}",
            "label": f"{fl.name_fr}" + (f" | {fl.name_ar}" if fl.name_ar else ""),
            "svg": _strip_svg_xml_header(drawings.floor_svgs[lv].read_text(encoding="utf-8")),
        })
        tabs.append({
            "id": f"coffrage_{lv}",
            "label": f"Coffrage: {fl.name_fr}",
            "svg": _strip_svg_xml_header(drawings.coffrage_svgs[lv].read_text(encoding="utf-8")),
        })
    tabs.append({"id": "coupe_aa", "label": "Coupe A-A | مقطع", "svg": _strip_svg_xml_header(drawings.coupe_svg.read_text(encoding="utf-8"))})
    tabs.append({"id": "facade", "label": "Façade Principale | الواجهة", "svg": _strip_svg_xml_header(drawings.facade_svg.read_text(encoding="utf-8"))})
    if drawings.tank_detail_svg is not None and drawings.tank_detail_svg.exists():
        tabs.append({
            "id": "detail_citernes",
            "label": "Détail Citernes | تفاصيل الخزانات",
            "svg": _strip_svg_xml_header(drawings.tank_detail_svg.read_text(encoding="utf-8")),
        })
    if drawings.forage_detail_svg is not None and drawings.forage_detail_svg.exists():
        tabs.append({
            "id": "detail_forage",
            "label": "Détail Forage | تفاصيل البئر",
            "svg": _strip_svg_xml_header(drawings.forage_detail_svg.read_text(encoding="utf-8")),
        })

    # Compute BOQ across all 3 tiers for instant live switching in HTML
    tier_boqs: dict[str, dict] = {}
    orig_tier = project.meta.finishing_tier
    for tier_key in ("economique", "standard", "haut_standing"):
        p_copy = project.model_copy(deep=True)
        p_copy.meta.finishing_tier = tier_key  # type: ignore[assignment]
        b = calculate_boq(p_copy, report)
        tier_boqs[tier_key] = {
            "gros_oeuvre_ht": b.gros_oeuvre_ht_dzd,
            "second_oeuvre_ht": b.second_oeuvre_ht_dzd,
            "subtotal_ht": b.subtotal_travaux_ht_dzd,
            "total_ht": b.total_ht_dzd,
            "tva": b.tva_dzd,
            "total_ttc": b.total_ttc_dzd,
            "m2_ttc": b.cost_per_m2_ttc_dzd,
            "lots": b.lot_totals,
            "items": [
                {
                    "lot": i.lot,
                    "label": i.label_fr,
                    "unit": i.unit,
                    "qty": i.quantity,
                    "pu": i.unit_price_dzd,
                    "tot": i.total_dzd,
                }
                for i in b.line_items
            ],
        }
    project.meta.finishing_tier = orig_tier

    raw_mats = [
        {
            "fr": rm.label_fr,
            "ar": rm.label_ar,
            "unit": rm.unit,
            "qty": rm.quantity,
            "pu": rm.est_unit_price_dzd,
            "tot": rm.est_total_dzd,
        }
        for rm in boq.raw_materials
    ]

    issues_json = [
        {"sev": i.severity, "code": i.code, "fr": i.message_fr, "ar": i.message_ar}
        for i in report.issues
    ]

    prices_meta = load_prices_data().get("metadata", {})
    price_ref_date = prices_meta.get("reference_date", "2026")
    price_base_region = prices_meta.get("base_region", "Alger / Centre")

    tank_kpi_html = ""
    tank_note_html = ""
    if report.water_tank_count > 0:
        per_tank = report.water_tank_capacity_m3 / report.water_tank_count
        tank_kpi_html = (
            f'        <div class="kpi" style="grid-column: span 2;">'
            f'<div class="lbl">Citernes d\'eau enterrées / خزانات المياه الأرضية</div>'
            f'<div class="val">{report.water_tank_count} × {per_tank:.0f} m³ = {report.water_tank_capacity_m3:.0f} m³</div></div>\n'
        )
        tank_lines = "".join(
            f"<div>• <strong>{t.id} ({t.purpose.upper()})</strong> : {t.inner_w_m:.2f}×{t.inner_h_m:.2f} m int. × H {t.useful_depth_m:.2f} m = "
            f"{t.capacity_m3:.0f} m³ — X [{t.x:.1f}→{t.x2:.1f}] / Y [{t.y:.1f}→{t.y2:.1f}]</div>"
            for t in project.water_tanks
        )
        tank_note_html = (
            '      <div style="margin-top:10px;padding-top:8px;border-top:1px dashed #e2e8f0;font-size:0.74rem;color:#334155;line-height:1.5;">'
            '<strong>Ouvrages annexes — Citernes BA hydrofuge</strong>'
            f"{tank_lines}"
            "</div>\n"
        )

    wall_kpi_html = ""
    wall_note_html = ""
    if report.perimeter_wall_height_m > 0.05:
        wall_kpi_html = (
            f'        <div class="kpi" style="grid-column: span 2;">'
            f'<div class="lbl">Mur de clôture / السور المحيط</div>'
            f'<div class="val">h {report.perimeter_wall_height_m:.2f} m — {report.perimeter_wall_length_m:.0f} ml '
            f'({report.perimeter_wall_area_m2:.0f} m²)</div></div>\n'
        )
        wall_note_html = (
            '      <div style="margin-top:10px;padding-top:8px;border-top:1px dashed #e2e8f0;font-size:0.74rem;color:#334155;line-height:1.5;">'
            '<strong>Ouvrage annexe — Mur de clôture périphérique</strong>'
            f'<div>• Hauteur {report.perimeter_wall_height_m:.2f} m — épaisseur {report.perimeter_wall_thickness_m * 100:.0f} cm</div>'
            f'<div>• Linéaire {report.perimeter_wall_length_m:.2f} ml — parement {report.perimeter_wall_area_m2:.2f} m²</div>'
            f'<div>• Portail d\'entrée {report.perimeter_gate_width_m:.2f} m × {report.perimeter_wall_height_m:.2f} m (2 battants)</div>'
            "</div>\n"
        )

    forage_note_html = ""
    if project.forage is not None:
        fg = project.forage
        tank_lookup = {t.id: t for t in project.water_tanks}
        conn_ids = fg.tank_ids or [t.id for t in project.water_tanks]
        conn_cap = sum(tank_lookup[tid].capacity_m3 for tid in conn_ids if tid in tank_lookup)
        forage_note_html = (
            '      <div style="margin-top:10px;padding-top:8px;border-top:1px dashed #e2e8f0;font-size:0.74rem;color:#334155;line-height:1.5;">'
            '<strong>Ouvrage annexe — Forage artésien ' + fg.id + '</strong>'
            f'<div>• Forage Ø {fg.drilling_diameter_mm} mm sur {fg.drilling_depth_m:.0f} m — tubage PVC Ø {fg.casing_diameter_mm} mm</div>'
            f'<div>• Nappe estimée à {fg.water_table_depth_m:.0f} m — pompe immergée {fg.pump_power_kw:.1f} kW / {fg.pump_flow_m3h:.1f} m³/h / HMT {fg.pump_head_m:.0f} m</div>'
            f'<div>• Alimente {len(conn_ids)} citernes ({conn_cap:.0f} m³) — remplissage théorique {report.forage_fill_time_h:.1f} h</div>'
            f'<div>• Position X {fg.x:.2f} / Y {fg.y:.2f} — protection R {fg.protection_radius_m:.1f} m' + (' — chloration AEP' if fg.disinfection else '') + '</div>'
            "</div>\n"
        )

    html = f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{project.meta.project_name} — Studio Architecte DZ</title>
<style>
  :root {{
    --bg: #0f172a; --panel: #1e293b; --card: #ffffff; --ink: #0f172a;
    --muted: #64748b; --accent: #1d4ed8; --accent-soft: #dbeafe; --ok: #15803d; --warn: #b45309; --err: #b91c1c;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: 'Segoe UI', system-ui, -apple-system, sans-serif; background: #f1f5f9; color: var(--ink); display: flex; flex-direction: column; height: 100vh; }}
  header {{ background: var(--bg); color: #fff; padding: 12px 20px; display: flex; justify-content: space-between; align-items: center; gap: 16px; flex-wrap: wrap; }}
  header h1 {{ margin: 0; font-size: 1.05rem; letter-spacing: 0.2px; }}
  header .sub {{ font-size: 0.8rem; color: #94a3b8; margin-top: 2px; }}
  .badges {{ display: flex; gap: 8px; flex-wrap: wrap; }}
  .badge {{ background: #1e293b; border: 1px solid #334155; padding: 4px 10px; border-radius: 999px; font-size: 0.78rem; }}
  .badge.ok {{ border-color: #22c55e; color: #86efac; }}
  .badge.err {{ border-color: #ef4444; color: #fca5a5; }}
  .main {{ display: grid; grid-template-columns: 1fr 380px; flex: 1; min-height: 0; }}
  @media (max-width: 1024px) {{ .main {{ grid-template-columns: 1fr; overflow-y: auto; }} }}
  .canvas-col {{ display: flex; flex-direction: column; min-height: 0; background: #e2e8f0; }}
  .toolbar {{ background: #ffffff; border-bottom: 1px solid #cbd5e1; padding: 8px 14px; display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }}
  .tab-btn {{ border: 1px solid #cbd5e1; background: #f8fafc; padding: 6px 11px; border-radius: 6px; cursor: pointer; font-size: 0.8rem; font-weight: 600; color: #334155; }}
  .tab-btn.active {{ background: var(--accent); color: #fff; border-color: var(--accent); }}
  .layer-bar {{ background: #f8fafc; border-bottom: 1px solid #cbd5e1; padding: 6px 14px; display: flex; gap: 14px; align-items: center; flex-wrap: wrap; font-size: 0.78rem; }}
  .layer-bar label {{ display: flex; align-items: center; gap: 4px; cursor: pointer; user-select: none; }}
  .viewport {{ flex: 1; position: relative; overflow: hidden; background: #ffffff; cursor: grab; display: flex; align-items: center; justify-content: center; }}
  .viewport:active {{ cursor: grabbing; }}
  .svg-wrap {{ transform-origin: center center; transition: transform 0.05s linear; width: 100%; height: 100%; display: flex; align-items: center; justify-content: center; }}
  .svg-wrap svg {{ max-width: 96%; max-height: 96%; width: auto; height: auto; }}
  .zoom-controls {{ position: absolute; bottom: 14px; right: 14px; display: flex; gap: 6px; }}
  .zoom-controls button {{ background: rgba(15,23,42,0.85); color: #fff; border: none; border-radius: 6px; padding: 6px 11px; cursor: pointer; font-weight: bold; }}
  .side-col {{ background: #ffffff; border-left: 1px solid #cbd5e1; overflow-y: auto; padding: 14px 16px; display: flex; flex-direction: column; gap: 14px; }}
  .card {{ border: 1px solid #e2e8f0; border-radius: 8px; padding: 12px; background: #fff; }}
  .card h2 {{ margin: 0 0 8px 0; font-size: 0.92rem; color: #1e3a8a; border-bottom: 1px solid #f1f5f9; padding-bottom: 6px; display: flex; justify-content: space-between; }}
  .kpi-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }}
  .kpi {{ background: #f8fafc; padding: 8px; border-radius: 6px; }}
  .kpi .lbl {{ font-size: 0.72rem; color: var(--muted); }}
  .kpi .val {{ font-size: 0.95rem; font-weight: 700; color: var(--ink); margin-top: 2px; }}
  .tier-select {{ width: 100%; padding: 7px; border-radius: 6px; border: 1px solid #cbd5e1; font-weight: 600; margin-bottom: 8px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.76rem; }}
  th, td {{ text-align: left; padding: 5px 4px; border-bottom: 1px solid #f1f5f9; }}
  td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  .issue {{ font-size: 0.76rem; padding: 6px 8px; border-radius: 6px; margin-bottom: 5px; }}
  .issue.ERROR {{ background: #fef2f2; border-left: 3px solid var(--err); color: #7f1d1d; }}
  .issue.WARNING {{ background: #fffbeb; border-left: 3px solid var(--warn); color: #78350f; }}
  .issue.INFO {{ background: #eff6ff; border-left: 3px solid var(--accent); color: #1e3a8a; }}
  .modal-bg {{ display: none; position: fixed; inset: 0; background: rgba(15,23,42,0.65); z-index: 50; align-items: center; justify-content: center; padding: 20px; }}
  .modal {{ background: #fff; max-width: 960px; width: 100%; max-height: 88vh; border-radius: 10px; overflow: hidden; display: flex; flex-direction: column; }}
  .modal-head {{ padding: 12px 18px; background: var(--bg); color: #fff; display: flex; justify-content: space-between; align-items: center; }}
  .modal-body {{ padding: 16px; overflow-y: auto; }}
</style>
</head>
<body>
<header>
  <div>
    <h1>{project.meta.project_name} ({project.meta.project_code})</h1>
    <div class="sub">{project.meta.architect_name} — {report.wilaya_info['name_fr']} ({report.wilaya_info['name_ar']}) | {project.meta.commune}</div>
  </div>
  <div class="badges">
    <span class="badge {'ok' if report.is_valid else 'err'}">{'CONFORME / مطابق' if report.is_valid else 'NON CONFORME'}</span>
    <span class="badge">RPA 2024: Zone {report.rpa2024_zone} | Sol {project.meta.soil_class}</span>
    <span class="badge">DTR Climat: Zone {report.climate_zone}</span>
    <span class="badge">CES: {report.ces_actual:.2f} / {project.plot.ces_max:.2f}</span>
    <span class="badge">COS: {report.cos_actual:.2f} / {project.plot.cos_max:.2f}</span>
  </div>
</header>

<div class="main">
  <div class="canvas-col">
    <div class="toolbar" id="tabsBar"></div>
    <div class="layer-bar">
      <strong>Calques / الطبقات:</strong>
      <label><input type="checkbox" checked data-layer="layer-axes"> Axes & Trame</label>
      <label><input type="checkbox" checked data-layer="layer-structure"> Poteaux BA</label>
      <label><input type="checkbox" checked data-layer="layer-furniture"> Mobilier</label>
      <label><input type="checkbox" checked data-layer="layer-cotation"> Cotations</label>
      <label><input type="checkbox" checked data-layer="layer-zones"> Couleurs Zones</label>
      <label><input type="checkbox" checked data-layer="layer-tanks"> Citernes</label>
      <label><input type="checkbox" checked data-layer="layer-cloture"> Clôture</label>
      <label><input type="checkbox" checked data-layer="layer-vrd"> VRD</label>
      <label><input type="checkbox" checked data-layer="layer-labels"> Textes</label>
    </div>
    <div class="viewport" id="viewport">
      <div class="svg-wrap" id="svgWrap"></div>
      <div class="zoom-controls">
        <button onclick="zoomBy(1.25)">+</button>
        <button onclick="zoomBy(0.8)">-</button>
        <button onclick="resetView()">Reset</button>
      </div>
    </div>
  </div>

  <div class="side-col">
    <div class="card">
      <h2><span>Indicateurs / المؤشرات</span></h2>
      <div class="kpi-grid">
        <div class="kpi"><div class="lbl">Terrain / الأرض</div><div class="val">{report.plot_area_m2:.1f} m²</div></div>
        <div class="kpi"><div class="lbl">Emprise / المساحة المبنية</div><div class="val">{report.footprint_area_m2:.1f} m²</div></div>
        <div class="kpi"><div class="lbl">SHOB / Habitable</div><div class="val">{report.total_shob_m2:.1f} / {report.total_habitable_m2:.1f} m²</div></div>
        <div class="kpi"><div class="lbl">Hauteur / الارتفاع</div><div class="val">{report.total_height_m:.2f} m</div></div>
{tank_kpi_html}{wall_kpi_html}      </div>
    </div>

    <div class="card">
      <h2><span>Simulateur Coût DZD / التكلفة</span></h2>
      <select class="tier-select" id="tierSelect">
        <option value="economique">Gamme Économique / اقتصادي</option>
        <option value="standard">Gamme Standard / قياسي متوسط</option>
        <option value="haut_standing">Haut Standing / رفيع المستوى</option>
      </select>
      <div class="kpi-grid">
        <div class="kpi"><div class="lbl">Gros Œuvre (HT)</div><div class="val" id="kpiGo">-</div></div>
        <div class="kpi"><div class="lbl">Finition (HT)</div><div class="val" id="kpiSo">-</div></div>
        <div class="kpi"><div class="lbl">Total HT</div><div class="val" id="kpiHt">-</div></div>
        <div class="kpi"><div class="lbl">Total TTC ({int(boq.tva_rate * 100)}% TVA)</div><div class="val" id="kpiTtc" style="color:#1d4ed8">-</div></div>
        <div class="kpi"><div class="lbl">Ratio / m² TTC</div><div class="val" id="kpiM2">-</div></div>
        <div class="kpi"><div class="lbl">Indice Wilaya</div><div class="val">x {boq.wilaya_cost_index:.2f}</div></div>
      </div>
      <table id="lotTable" style="margin-top:8px;">
        <thead><tr><th>Lot</th><th class="num">Montant HT (DA)</th></tr></thead>
        <tbody></tbody>
      </table>
      <div style="margin-top:8px;font-size:0.72rem;color:#64748b;line-height:1.45;">
        Prix unitaires : enquête marché BTP Algérie — {price_ref_date} ; base : {price_base_region} ; indice wilaya {boq.wilaya_cost_index:.2f}.
        Fourchette d'incertitude indicative : ±8% fournitures, ±10% exécution. TVA {int(boq.tva_rate * 100)}% en pied de devis.
      </div>
{tank_note_html}{wall_note_html}{forage_note_html}      <button class="tab-btn" style="width:100%;margin-top:8px;" onclick="document.getElementById('dqeModal').style.display='flex'">Voir DQE & Matériaux Bruts / كشف الكميات والمواد</button>
    </div>

    <div class="card">
      <h2><span>Audit Technique / التدقيق</span></h2>
      <div id="issuesBox"></div>
    </div>
  </div>
</div>

<div class="modal-bg" id="dqeModal">
  <div class="modal">
    <div class="modal-head">
      <strong>DQE Détaillé & Matériaux Bruts — {project.meta.project_name}</strong>
      <button class="tab-btn" onclick="document.getElementById('dqeModal').style.display='none'">Fermer</button>
    </div>
    <div class="modal-body">
      <h3>1. Besoins Matériaux Bruts (Gros Œuvre)</h3>
      <table id="rawMatTable"><thead><tr><th>Matériau</th><th>المادة</th><th>Unité</th><th class="num">Qté</th><th class="num">Estim. (DA)</th></tr></thead><tbody></tbody></table>
      <h3 style="margin-top:18px;">2. Postes DQE Détaillés (Selon Gamme Sélectionnée)</h3>
      <table id="detailTable"><thead><tr><th>Lot</th><th>Ouvrage</th><th>U</th><th class="num">Qté</th><th class="num">P.U (DA)</th><th class="num">Total HT (DA)</th></tr></thead><tbody></tbody></table>
    </div>
  </div>
</div>

<script>
const TABS = {json.dumps(tabs)};
const TIER_BOQS = {json.dumps(tier_boqs)};
const RAW_MATS = {json.dumps(raw_mats)};
const ISSUES = {json.dumps(issues_json)};
const DEFAULT_TIER = "{project.meta.finishing_tier}";

let scale = 1, panX = 0, panY = 0, dragging = false, sx = 0, sy = 0;
const svgWrap = document.getElementById('svgWrap');
const viewport = document.getElementById('viewport');

function applyTransform() {{
  svgWrap.style.transform = `translate(${{panX}}px, ${{panY}}px) scale(${{scale}})`;
}}
function zoomBy(f) {{ scale = Math.min(8, Math.max(0.4, scale * f)); applyTransform(); }}
function resetView() {{ scale = 1; panX = 0; panY = 0; applyTransform(); }}

viewport.addEventListener('wheel', e => {{
  e.preventDefault();
  zoomBy(e.deltaY < 0 ? 1.12 : 0.89);
}}, {{ passive: false }});
viewport.addEventListener('mousedown', e => {{ dragging = true; sx = e.clientX - panX; sy = e.clientY - panY; }});
window.addEventListener('mouseup', () => dragging = false);
window.addEventListener('mousemove', e => {{
  if (!dragging) return;
  panX = e.clientX - sx; panY = e.clientY - sy; applyTransform();
}});

function applyLayers() {{
  document.querySelectorAll('.layer-bar input[type=checkbox]').forEach(cb => {{
    const prefix = cb.dataset.layer;
    const vis = cb.checked ? '' : 'none';
    svgWrap.querySelectorAll(`[id^="${{prefix}}"]`).forEach(el => el.style.display = vis);
  }});
}}
document.querySelectorAll('.layer-bar input').forEach(cb => cb.addEventListener('change', applyLayers));

const tabsBar = document.getElementById('tabsBar');
TABS.forEach((t, idx) => {{
  const btn = document.createElement('button');
  btn.className = 'tab-btn' + (idx === 1 ? ' active' : '');
  btn.textContent = t.label;
  btn.onclick = () => {{
    document.querySelectorAll('.toolbar .tab-btn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    svgWrap.innerHTML = t.svg;
    resetView();
    applyLayers();
  }};
  tabsBar.appendChild(btn);
}});
svgWrap.innerHTML = (TABS[1] || TABS[0]).svg;

function fmt(n) {{ return new Intl.NumberFormat('fr-DZ', {{ maximumFractionDigits: 0 }}).format(n) + ' DA'; }}
function renderTier(tier) {{
  const b = TIER_BOQS[tier];
  document.getElementById('kpiGo').textContent = fmt(b.gros_oeuvre_ht);
  document.getElementById('kpiSo').textContent = fmt(b.second_oeuvre_ht);
  document.getElementById('kpiHt').textContent = fmt(b.total_ht);
  document.getElementById('kpiTtc').textContent = fmt(b.total_ttc);
  document.getElementById('kpiM2').textContent = fmt(b.m2_ttc) + '/m²';
  const tbody = document.querySelector('#lotTable tbody');
  tbody.innerHTML = '';
  Object.keys(b.lots).sort().forEach(k => {{
    const tr = document.createElement('tr');
    tr.innerHTML = `<td>${{k.replace(/_/g, ' ')}}</td><td class="num">${{fmt(b.lots[k])}}</td>`;
    tbody.appendChild(tr);
  }});
  const dt = document.querySelector('#detailTable tbody');
  dt.innerHTML = '';
  b.items.forEach(it => {{
    const tr = document.createElement('tr');
    tr.innerHTML = `<td>${{it.lot.split('_')[0]}}</td><td>${{it.label}}</td><td>${{it.unit}}</td><td class="num">${{it.qty.toFixed(2)}}</td><td class="num">${{fmt(it.pu)}}</td><td class="num">${{fmt(it.tot)}}</td>`;
    dt.appendChild(tr);
  }});
}}
const sel = document.getElementById('tierSelect');
sel.value = DEFAULT_TIER;
sel.addEventListener('change', e => renderTier(e.target.value));
renderTier(DEFAULT_TIER);

const rmt = document.querySelector('#rawMatTable tbody');
RAW_MATS.forEach(m => {{
  const tr = document.createElement('tr');
  tr.innerHTML = `<td>${{m.fr}}</td><td>${{m.ar}}</td><td>${{m.unit}}</td><td class="num">${{m.qty.toFixed(1)}}</td><td class="num">${{fmt(m.tot)}}</td>`;
  rmt.appendChild(tr);
}});

const ib = document.getElementById('issuesBox');
if (ISSUES.length === 0) {{
  ib.innerHTML = '<div class="issue INFO">Aucune anomalie détectée. Projet conforme.</div>';
}} else {{
  ISSUES.forEach(is => {{
    const div = document.createElement('div');
    div.className = 'issue ' + is.sev;
    div.innerHTML = `<strong>[${{is.code}}]</strong> ${{is.fr}}<br><span style="color:#475569">${{is.ar}}</span>`;
    ib.appendChild(div);
  }});
}}
</script>
</body>
</html>
"""
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(html, encoding="utf-8")
    return out_html
