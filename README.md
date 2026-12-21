# archit-dz (BEA-DZ)

**[English](README.md)** · **[العربية](README.ar.md)**

An automated **Algerian architectural design, regulatory auditing, CAD drafting, and DZD BOQ/DQE estimation engine**. Compiles a single validated `project.arch.json` specification into AutoCAD `.dxf`, vector `.svg`, raster `.png` blueprints, an interactive HTML studio viewer, an Excel `DQE_Devis.xlsx`, and a PDF `Notice_Devis.pdf`.

| Ground Floor (`plan_rdc.png`) | First Floor (`plan_etage_1.png`) |
| :---: | :---: |
| ![Ground Floor Blueprint](projects/villa_r1_alger_demo/output/plans/plan_rdc.png) | ![First Floor Blueprint](projects/villa_r1_alger_demo/output/plans/plan_etage_1.png) |

---

## Regulatory & Engineering Scope

- **Seismic & Structural Pre-Sizing:** `RPA 2024` (Zones 0–VI) and `CBA 93` checks embedded in `src/archit_dz/validator.py`.
- **Thermal / Bioclimatic Zones:** `DTR C3.2/4` climate zones (A–D) across **58 Algerian Wilayas** (`src/archit_dz/data/wilayas_58.json`).
- **Architectural & Urban Compliance:** Validates room overlaps, plot setbacks, `CES` / `COS`, Blondel stair ratio, door/window wall attachment, daylighting, and column sizing.
- **Quantity & Cost Estimation (DZD):** Reference construction pricing (`src/archit_dz/data/prices_dz_2026.json`, clearly documented as indicative December 2026 market estimates, HT + 19% TVA) exported straight to Excel and PDF.
- **Deliverables per Build:** `*.dxf` (AutoCAD), `plan_rdc`/`plan_etage`/`coffrage`/`coupe_aa`/`facade_principale`/`plan_de_masse` (`.png` + `.svg`), `studio_viewer.html`, `DQE_Devis.xlsx`, `Notice_Devis.pdf`, and `summary.json`.
- **AI Agent Workflow & Optional Telegram Bridge:** Ships reusable workspace skills in `.agents/skills/` plus an opt-in Telegram watcher configured strictly via `.env` (never committed; see `.env.example`).

---

## Quick Start

Requires Python `>= 3.11`.

```bash
git clone https://github.com/izembaki-hash/archit-dz.git
cd archit-dz
python -m venv .venv
# Activate venv, then:
pip install -e ".[dev]"

# Validate the demo R+1 Villa (Algiers, Draria — RPA Zone IV, Climate A)
python -m archit_dz.cli validate projects/villa_r1_alger_demo/project.arch.json

# Build DXF + SVG + PNG + HTML + Excel DQE + PDF Notice
python -m archit_dz.cli build projects/villa_r1_alger_demo/project.arch.json --out projects/villa_r1_alger_demo/output

# Run automated test suite (15/15 passing)
pytest -q
```

---

## Sample Output (`villa_r1_alger_demo`, Synthetic Demo)

From `projects/villa_r1_alger_demo/output/summary.json`:
- **Wilaya:** Alger (`RPA 2024 Zone IV`, `Climate Zone A`)
- **CES / COS:** `0.645` / `1.291`
- **SHOB / Habitable Area:** `247.84 m²` / `201.38 m²`
- **Indicative Estimate (TTC, 19% TVA):** `16,343,389.61 DZD` (`65,943.31 DZD/m²`)

> **Disclaimer:** Structural pre-sizing and indicative BOQ pricing do **not** replace stamped sign-off by a licensed Algerian architect (`Architecte agréé CNOA`), civil engineer, or CTC control body.

---

## Security & Privacy

- `.env`, `runtime/`, `projects/tg_*/`, and `projects/*.zip` are git-ignored. Never commit bot tokens or client jobs.
- Demo project `villa_r1_alger_demo` uses synthetic placeholder client data.

## License

[Apache-2.0](LICENSE) — maintained by [@izembaki-hash](https://github.com/izembaki-hash).
