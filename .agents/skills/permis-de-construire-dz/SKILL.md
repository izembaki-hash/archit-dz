---
name: permis-de-construire-dz
description: >-
  Prepare the technical and administrative Permis de Construire dossier in Algeria
  under Décret Exécutif n° 15-19, including COS/CES table, descriptive notice, and drawing checklist.
---

# Dossier de Permis de Construire Algérien (Décret 15-19)

When the user requests a *Permis de Construire* package or APC/SUAC submission summary:
1. Ensure `validate` passes with **zero** `[ERROR]` items on `CES`, `COS`, `max_height_m`, and `setbacks`.
2. Run `build` to generate:
   - `plans/plan_de_masse.svg/.png` (with setbacks & COS/CES cartouche)
   - `plans/plan_*.svg/.png` (all levels)
   - `plans/coupe_aa.svg/.png` & `plans/facade_principale.svg/.png`
   - `<CODE>_Notice_Devis.pdf` (Notice descriptive & urbanistique + RPA 2024 / DTR summary)
   - `<CODE>_plans.dxf` (CAD file ready for final CNOA/Ingénieur stamping)
3. Remind the client of the required administrative attachments (`Acte de propriété / Livret foncier`, `Certificat d'urbanisme`, `Demande APC`, and physical wet signatures + stamps of a registered **Architecte Agréé CNOA** and **Ingénieur en Génie Civil Agréé** plus `CTC` control where applicable).
