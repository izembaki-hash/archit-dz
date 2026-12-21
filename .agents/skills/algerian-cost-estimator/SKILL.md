---
name: algerian-cost-estimator
description: >-
  Estimate construction quantities (Métré) and Algerian DZD costs (DQE/BPU) across all 58 Wilayas
  and 3 finishing tiers (économique, standard, haut_standing), including raw material breakdowns.
---

# Algerian Construction Cost Estimation (Métré & DQE en DZD)

1. **Regional & Tier Calibration**:
   - All baseline BPU prices live in `src/archit_dz/data/prices_dz_2026.json` (Algiers / Centre index = `1.00`).
   - `boq_calculator.py` automatically scales every item by the Wilaya `cost_index` (from `wilayas_58.json`) and the `finishing_tier` multiplier (`economique`, `standard`, `haut_standing`).
   - If the user provides local contractor quotes (e.g. "الخرسانة هنا بـ 35,000 دج/م³" or "الحديد بـ 13,500 دج للقنطار"), put them in `project.arch.json` under `custom_bpu_overrides`!
2. **Outputs Produced by `build`**:
   - `<CODE>_DQE_Devis.xlsx`: Multi-sheet workbook with live Excel `SUMIF` / multiplication formulas (`Recapitulatif_DQE`, `DQE_Detaille`, `Materiaux_Bruts`, `Surfaces_Urbanisme`).
   - `studio_viewer.html`: Interactive simulator allowing the client to compare `Économique`, `Standard`, and `Haut Standing` budgets live.
3. **Refreshing Market Prices**:
   - If the user asks for updated current-year Algerian market prices, use `search_web` to verify current DZD prices for cement, rebar Tor FeE500, BPE B25, bricks, and labor before applying `custom_bpu_overrides` or updating `prices_dz_2026.json`.
