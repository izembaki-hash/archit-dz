# RPA 2024 (DTR B-C 2.48) & CBA 93 Pre-Sizing Reference

## 1. Seismic Zoning (RPA 2024 — 7 Zones)
- **Zone 0**: Très faible (e.g., Tamanrasset, Adrar, Tindouf, Ouargla).
- **Zone I**: Faible (e.g., Djelfa, Laghouat, El Bayadh).
- **Zone II**: Modérée (e.g., Tlemcen, Tiaret, Sidi Bel Abbès, Biskra, Tébessa).
- **Zone III**: Moyenne à élevée (e.g., Oran, Constantine, Sétif, Annaba, Batna, Skikda, Jijel).
- **Zone IV**: Élevée (e.g., Alger, Boumerdès, Blida, Tipaza, Béjaïa, Tizi Ouzou, Aïn Defla).
- **Zone V / VI**: Très élevée (e.g., Chlef and active fault communes).
*Always verify exact commune classification in RPA 2024 Annexe A.*

## 2. Soil Classes (RPA 2024 — S1 to S5)
- **S1**: Rocher / sol très ferme.
- **S2**: Sol ferme (default assumption when geotechnical report pending).
- **S3**: Sol meuble.
- **S4**: Sol très meuble.
- **S5**: Site instable / liquéfiable / argile gonflante — mandatory deep geotechnical investigation & special foundations.

## 3. Preliminary Structural Sizing (Rules of Thumb)
- **Columns (`Poteaux`)**:
  - R+0 / R+1 (Zones 0–II): min `25×25 cm` (`30×30 cm` preferred).
  - R+1 (Zones III–VI): min `30×30 cm`.
  - R+2: `30×30 cm` (Zones 0–II) / `35×35 cm` (Zones III–VI).
  - R+3+: `35×35 cm` to `40×40 cm` + **voiles de contreventement** required in Zones III–VI.
- **Slabs (`Planchers`)**:
  - Spans $\le 5.0\text{ m}$: Corps creux `16+4 cm`.
  - Spans $5.0\text{ m} < L \le 6.5\text{ m}$: Corps creux `20+5 cm`.
- **Seismic Regularity**: Keep column grid axes continuous from foundations to roof; avoid soft-story commercial ground floors without adequate shear walls.
