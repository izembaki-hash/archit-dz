---
name: cad-plan-drafting
description: >-
  How to construct watertight project.arch.json coordinates, align rooms to structural axes,
  place doors and windows without overlaps, render DXF/SVG/PNG/HTML plans, and perform visual QC.
---

# CAD Plan Drafting Workflow (`archit_dz`)

1. **Grid-First Layout**:
   - Define `grid.axes_x` and `grid.axes_y` spanning the buildable envelope (`[setback_west, width - setback_east]`, `[setback_south, depth - setback_north]`).
   - Partition the buildable rectangle into **strictly adjacent, non-overlapping rooms** whose edges align directly with `axes_x` and `axes_y` or clean subdivisions (e.g., `x2 = next_room.x`). Zero gaps!
   - Remember: the engine automatically generates `30 cm` exterior walls around the union of `ENCLOSED_ROOM_TYPES` and `10 cm` interior partitions along shared room edges. Courtyards (`cour_houch`) and lightwells (`puits_lumiere`) are open-air, so adjacent enclosed rooms automatically receive exterior walls!
2. **Door & Window Coordinate Rule**:
   - Every `DoorSpec` and `WindowSpec` MUST sit at the exact centerline `(x, y)` of a wall segment (`orientation: "H"` means constant `y`, `orientation: "V"` means constant `x`).
   - Keep openings at least `0.35 m` away from column centers `(ax, ay)` so doors/windows do not clip into structural columns.
   - Give every `sejour`, `salon_hotes`, `chambre`, `suite_parentale`, and `cuisine` at least one `WindowSpec` (or balcony `DoorSpec`) on an exterior wall or courtyard wall.
3. **Render & Inspect**:
   - Run `e:\archit\.venv\Scripts\python.exe -m archit_dz.cli validate <file>` then `build <file> --out <dir>`.
   - Always inspect `plan_rdc.png`, `plan_etage_*.png`, `plan_de_masse.png`, `coupe_aa.png`, and `facade_principale.png` with `read_file` to verify visual clarity and layout perfection.
