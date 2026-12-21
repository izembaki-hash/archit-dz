---
name: algerian-architect-design
description: >-
  Architectural design rules, spatial programming, Algerian cultural zoning (Jour/Nuit, Houch, Séchoir),
  urban regulations (Décret 15-19, COS/CES), seismic provisions (RPA 2024 Zones 0-VI), concrete pre-sizing (CBA 93),
  and thermal climate zoning (DTR C3.2/4). Use whenever designing or auditing any building in Algeria.
---

# Algerian Architectural Conception & Regulatory Design

Follow this procedure before generating `project.arch.json`:

1. **Check Wilaya Profile**:
   Run `e:\archit\.venv\Scripts\python.exe -m archit_dz.cli catalog --wilaya "<wilaya>"` to retrieve the exact Wilaya code, `climate_zone` (A/B/C/D), default `typical_rpa2024_zone` (0–VI), regional `cost_index`, and bioclimatic design notes.
2. **Consult Reference Manuals** as needed:
   - [RPA 2024 Seismic & Soil Rules](./references/rpa2024_zones.md)
   - [Urbanisme & Décret 15-19 (COS/CES/Reculs)](./references/urbanisme_decret_15_19.md)
   - [Typologies & Ergonomie Algérienne](./references/typologies_dz.md)
3. **Apply Spatial Conception Rules**:
   - **Privacy & Hospitality**: Separate `salon_hotes` near the entry/hall from `sejour` / `chambre` family zones so guests never cross bedrooms or private sanitary areas.
   - **Wet Core Grouping**: Align `cuisine`, `sdb`, and `wc` vertically across floors (`RDC` -> `Etage 1`) to simplify plumbing risers (`gaines techniques`).
   - **Daylighting (`DTR C3.31`)**: Every `sejour`, `salon_hotes`, `chambre`, `suite_parentale`, and `cuisine` MUST touch either a street/setback façade OR an interior `cour_houch` / `puits_lumiere` ($\ge 2.0 \times 2.0\text{ m}$).
   - **Structural Grid Discipline**: Design rooms to snap cleanly onto a regular rectangular structural grid (`axes_x`, `axes_y`) with spans ideally between `3.20 m` and `5.20 m` (for standard `16+4` hollow-core slabs; `> 5.0 m` requires `20+5`). Avoid irregular L-shaped jumps in load-bearing columns between RDC and upper floors (RPA 2024 regularity!).
