"""Strict Pydantic v2 schemas for Algerian architectural projects (Single Source of Truth)."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field, model_validator

RoomType = Literal[
    "sejour",
    "salon_hotes",
    "chambre",
    "suite_parentale",
    "cuisine",
    "sechoir",
    "sdb",
    "wc",
    "hall",
    "couloir",
    "garage",
    "commerce",
    "cour_houch",
    "puits_lumiere",
    "cage_escalier",
    "balcon",
    "terrasse",
    "debarras",
]

RoomZone = Literal["jour", "nuit", "service", "circulation", "exterieur", "commerce"]

SeismicZone = Literal["0", "I", "II", "III", "IV", "V", "VI"]
SoilClass = Literal["S1", "S2", "S3", "S4", "S5"]
ClimateZone = Literal["A", "B", "C", "D"]
FinishingTier = Literal["economique", "standard", "haut_standing"]
SlabType = Literal["corps_creux_16_4", "corps_creux_20_5", "dalle_pleine"]
SideName = Literal["north", "south", "east", "west"]
TankPurpose = Literal["incendie", "aep", "arrosage", "technique"]

ENCLOSED_ROOM_TYPES: set[str] = {
    "sejour",
    "salon_hotes",
    "chambre",
    "suite_parentale",
    "cuisine",
    "sechoir",
    "sdb",
    "wc",
    "hall",
    "couloir",
    "garage",
    "commerce",
    "cage_escalier",
    "debarras",
}

HABITABLE_DAYLIGHT_REQUIRED: set[str] = {
    "sejour",
    "salon_hotes",
    "chambre",
    "suite_parentale",
    "cuisine",
}

OPEN_AIR_TYPES: set[str] = {
    "cour_houch",
    "puits_lumiere",
    "terrasse",
}


class Setbacks(BaseModel):
    south: float = Field(0.0, ge=0.0)
    north: float = Field(0.0, ge=0.0)
    east: float = Field(0.0, ge=0.0)
    west: float = Field(0.0, ge=0.0)


class PlotSpec(BaseModel):
    width_m: float = Field(..., gt=2.0, description="Largeur du terrain axe X (Ouest-Est) en mètres")
    depth_m: float = Field(..., gt=2.0, description="Profondeur du terrain axe Y (Sud-Nord) en mètres")
    street_sides: list[SideName] = Field(default_factory=lambda: ["south"])
    north_angle_deg: float = Field(0.0, description="Angle du Nord par rapport à l'axe +Y (degrés)")
    setbacks: Setbacks = Field(default_factory=Setbacks)
    cos_max: float = Field(2.0, gt=0.0, description="Coefficient d'Occupation des Sols max (POS)")
    ces_max: float = Field(0.75, gt=0.0, le=1.0, description="Coefficient d'Emprise au Sol max (POS)")
    max_height_m: float = Field(14.5, gt=3.0, description="Hauteur maximale autorisée au faîtage/acrotère (m)")
    perimeter_wall_height_m: float = Field(0.0, ge=0.0, le=3.5, description="Hauteur du mur de clôture périphérique (m)")
    perimeter_wall_thickness_m: float = Field(
        0.20, ge=0.10, le=0.40, description="Épaisseur du mur de clôture périphérique (m)"
    )
    perimeter_gate_width_m: float = Field(
        5.0, gt=0.0, le=12.0, description="Largeur libre du portail d'entrée (m)"
    )


class StructuralGrid(BaseModel):
    axes_x: list[float] = Field(..., min_length=2, description="Positions X des axes de poteaux (m)")
    axes_y: list[float] = Field(..., min_length=2, description="Positions Y des axes de poteaux (m)")
    omitted_columns: list[tuple[int, int]] = Field(
        default_factory=list,
        description="Indices (ix, iy) de poteaux omis (ex. milieu d'un grand séjour ou cour)",
    )
    column_size_cm: tuple[int, int] | None = Field(
        None, description="Section des poteaux (b, h) en cm. Auto-dimensionnée RPA 2024/CBA 93 si null."
    )
    joist_direction: Literal["x", "y"] = Field(
        "x", description="Sens principal de portée des poutrelles (x ou y)"
    )

    @model_validator(mode="after")
    def validate_sorted_axes(self) -> "StructuralGrid":
        if self.axes_x != sorted(self.axes_x) or len(set(self.axes_x)) != len(self.axes_x):
            raise ValueError("axes_x doit être strictement croissant sans doublons.")
        if self.axes_y != sorted(self.axes_y) or len(set(self.axes_y)) != len(self.axes_y):
            raise ValueError("axes_y doit être strictement croissant sans doublons.")
        return self


class RoomSpec(BaseModel):
    id: str
    name_fr: str
    name_ar: str = ""
    room_type: RoomType
    zone: RoomZone
    x: float = Field(..., ge=0.0)
    y: float = Field(..., ge=0.0)
    w: float = Field(..., gt=0.4)
    h: float = Field(..., gt=0.4)

    @property
    def x2(self) -> float:
        return round(self.x + self.w, 6)

    @property
    def y2(self) -> float:
        return round(self.y + self.h, 6)

    @property
    def area_m2(self) -> float:
        return round(self.w * self.h, 2)


class DoorSpec(BaseModel):
    id: str
    x: float = Field(..., description="Coordonnée X du centre de la porte (m)")
    y: float = Field(..., description="Coordonnée Y du centre de la porte (m)")
    orientation: Literal["H", "V"] = Field(..., description="H = mur horizontal (Est-Ouest), V = mur vertical (Nord-Sud)")
    width_m: float = Field(0.90, ge=0.60, le=5.0)
    kind: Literal["entree", "interieure", "garage", "balcon", "double"] = "interieure"
    swing: Literal["NE", "NW", "SE", "SW", "sliding"] = "NE"


class WindowSpec(BaseModel):
    id: str
    x: float = Field(..., description="Coordonnée X du centre de la fenêtre (m)")
    y: float = Field(..., description="Coordonnée Y du centre de la fenêtre (m)")
    orientation: Literal["H", "V"] = Field(..., description="H = mur horizontal, V = mur vertical")
    width_m: float = Field(1.20, ge=0.40, le=5.0)
    height_m: float = Field(1.30, ge=0.40, le=3.80)
    sill_height_m: float = Field(1.00, ge=0.0, le=2.20, description="Hauteur d'allège en mètres")


class StairSpec(BaseModel):
    id: str
    x: float = Field(..., ge=0.0)
    y: float = Field(..., ge=0.0)
    w: float = Field(..., gt=0.8)
    h: float = Field(..., gt=0.8)
    kind: Literal["deux_volees", "droit", "quart_tournant"] = "deux_volees"
    direction: SideName = "north"
    num_steps: int = Field(18, ge=6, le=36)
    flight_width_m: float = Field(1.10, ge=0.80, le=3.0)


class WaterTankSpec(BaseModel):
    """Citerne / réservoir d'eau enterré en béton armé."""

    id: str
    purpose: TankPurpose = "aep"
    x: float = Field(..., ge=0.0, description="Coordonnée X du coin Sud-Ouest (m)")
    y: float = Field(..., ge=0.0, description="Coordonnée Y du coin Sud-Ouest (m)")
    width_m: float = Field(..., gt=1.0, le=40.0, description="Largeur extérieure axe X (m)")
    depth_m: float = Field(..., gt=1.0, le=40.0, description="Profondeur extérieure axe Y (m)")
    useful_depth_m: float = Field(2.50, gt=1.0, le=6.0, description="Hauteur utile d'eau (m)")
    wall_thickness_m: float = Field(0.25, ge=0.15, le=0.60)
    slab_thickness_m: float = Field(0.30, ge=0.15, le=0.60, description="Épaisseur radier et dalle de couverture (m)")
    freeboard_m: float = Field(0.15, ge=0.05, le=0.60, description="Revanche au-dessus du niveau d'eau max (m)")
    cover_m: float = Field(0.30, ge=0.0, le=2.0, description="Épaisseur de remblai au-dessus de la dalle (m)")

    @property
    def x2(self) -> float:
        return round(self.x + self.width_m, 6)

    @property
    def y2(self) -> float:
        return round(self.y + self.depth_m, 6)

    @property
    def area_m2(self) -> float:
        return round(self.width_m * self.depth_m, 2)

    @property
    def outer_w_m(self) -> float:
        return round(self.width_m, 3)

    @property
    def outer_h_m(self) -> float:
        return round(self.depth_m, 3)

    @property
    def inner_w_m(self) -> float:
        return round(max(0.0, self.width_m - 2 * self.wall_thickness_m), 3)

    @property
    def inner_h_m(self) -> float:
        return round(max(0.0, self.depth_m - 2 * self.wall_thickness_m), 3)

    @property
    def capacity_m3(self) -> float:
        return round(self.inner_w_m * self.inner_h_m * self.useful_depth_m, 2)


class ForageSpec(BaseModel):
    """Forage artésien / puits d'eau équipé alimentant les citernes."""

    id: str = "forage_01"
    x: float = Field(..., ge=0.0, description="Coordonnée X de l'axe du forage (m)")
    y: float = Field(..., ge=0.0, description="Coordonnée Y de l'axe du forage (m)")
    drilling_depth_m: float = Field(80.0, ge=15.0, le=250.0, description="Profondeur de forage (m)")
    drilling_diameter_mm: int = Field(250, ge=150, le=650, description="Diamètre de forage (mm)")
    casing_diameter_mm: int = Field(200, ge=100, le=500, description="Diamètre du tubage PVC (mm)")
    water_table_depth_m: float = Field(45.0, ge=3.0, le=240.0, description="Profondeur estimée de la nappe (m)")
    pump_flow_m3h: float = Field(6.0, gt=0.0, le=60.0, description="Débit nominal de la pompe immergée (m³/h)")
    pump_head_m: float = Field(90.0, ge=10.0, le=300.0, description="Hauteur manométrique totale (mCE)")
    pump_power_kw: float = Field(5.5, gt=0.0, le=75.0, description="Puissance électrique de la pompe (kW)")
    electrical_cable_length_m: float = Field(60.0, ge=5.0, le=300.0, description="Longueur de tranchée + câble d'alimentation (m)")
    tank_ids: list[str] = Field(
        default_factory=list,
        description="Citernes alimentées par le forage (vide = toutes les citernes du projet)",
    )
    disinfection: bool = Field(True, description="Station de chloration / désinfection pour la citerne AEP")
    protection_radius_m: float = Field(2.0, ge=1.0, le=10.0, description="Rayon de la dalle de protection autour de la tête de forage (m)")

    @property
    def screen_top_m(self) -> float:
        return round(max(self.water_table_depth_m - 5.0, 5.0), 2)

    @property
    def screen_bottom_m(self) -> float:
        return round(self.drilling_depth_m - 5.0, 2)

    @property
    def protection_area_m2(self) -> float:
        return round((2 * self.protection_radius_m) ** 2, 2)


class FloorSpec(BaseModel):
    level: int = Field(..., ge=-2, le=15)
    name_fr: str
    name_ar: str = ""
    height_m: float = Field(3.06, ge=2.40, le=5.50, description="Hauteur brute d'étage à étage (m)")
    slab_type: SlabType = "corps_creux_16_4"
    rooms: list[RoomSpec] = Field(default_factory=list)
    doors: list[DoorSpec] = Field(default_factory=list)
    windows: list[WindowSpec] = Field(default_factory=list)
    stairs: list[StairSpec] = Field(default_factory=list)

    @property
    def enclosed_area_m2(self) -> float:
        return round(sum(r.area_m2 for r in self.rooms if r.room_type in ENCLOSED_ROOM_TYPES), 2)

    @property
    def balcony_area_m2(self) -> float:
        return round(sum(r.area_m2 for r in self.rooms if r.room_type == "balcon"), 2)


class ProjectMeta(BaseModel):
    project_name: str
    project_code: str = "BEA-DZ-001"
    client_name: str = "Maître d'Ouvrage"
    architect_name: str = "Cabinet d'Architecture Agréé (CNOA)"
    wilaya: str = "Alger"
    commune: str = "Alger Centre"
    building_type: Literal["villa_individuelle", "immeuble_collectif", "batiment_mixte"] = "villa_individuelle"
    rpa2024_zone: SeismicZone | None = None
    soil_class: SoilClass = "S2"
    climate_zone: ClimateZone | None = None
    finishing_tier: FinishingTier = "standard"
    tva_rate: float = Field(0.19, ge=0.0, le=0.25)
    ext_wall_thickness_m: float = Field(0.30, ge=0.20, le=0.45)
    int_wall_thickness_m: float = Field(0.10, ge=0.07, le=0.20)
    foundation_depth_m: float = Field(1.50, ge=0.80, le=4.0)
    ground_plinth_m: float = Field(0.30, ge=0.0, le=1.20, description="Surélévation du RDC par rapport au Terrain Naturel ±0.00 (soubassement en m)")
    include_labor: bool = True
    vrd_mode: Literal["full", "connections_only", "none"] = "full"


class ProjectSpec(BaseModel):
    meta: ProjectMeta
    plot: PlotSpec
    grid: StructuralGrid
    floors: list[FloorSpec] = Field(..., min_length=1)
    water_tanks: list[WaterTankSpec] = Field(
        default_factory=list,
        description="Citernes d'eau enterrées en béton armé (incendie, AEP, arrosage...)",
    )
    forage: ForageSpec | None = Field(
        default=None,
        description="Forage artésien équipé (pompe immergée + raccordement) alimentant les citernes",
    )
    custom_bpu_overrides: dict[str, float] = Field(
        default_factory=dict,
        description="Surcharge optionnelle de prix unitaires (clé BPU -> prix en DZD)",
    )

    @model_validator(mode="after")
    def validate_floor_order(self) -> "ProjectSpec":
        levels = [f.level for f in self.floors]
        if len(set(levels)) != len(levels):
            raise ValueError("Niveaux de planchers dupliqués dans floors[].")
        self.floors.sort(key=lambda f: f.level)
        return self
