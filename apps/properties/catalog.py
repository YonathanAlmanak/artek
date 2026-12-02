"""Référentiel versionné des 13 caractéristiques / modules techniques (D01-D13)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class FeatureSpec:
    code: str
    label: str
    wave: str  # "MVP_WAVE_1" | "WAVE_2_PLANNED"
    guidance: str


PROPERTY_FEATURES_CATALOG: tuple[FeatureSpec, ...] = (
    FeatureSpec("D01", "Puits (artésien ou surface)", "MVP_WAVE_1", "Couvercle scellé, test d'eau récent, pression réservoir"),
    FeatureSpec("D02", "Installation septique / Fosse", "MVP_WAVE_1", "Couvercles accessibles, date dernière vidange, absence d'odeurs"),
    FeatureSpec("D03", "Chauffage au bois (poêle / foyer)", "MVP_WAVE_1", "Dernier ramonage, dégagements aux parois, avertisseur CO"),
    FeatureSpec("D04", "Chauffage au mazout", "WAVE_2_PLANNED", "État réservoir (âge, double paroi, bac), conduite cuivre, entretien brûleur"),
    FeatureSpec("D05", "Gaz propane", "WAVE_2_PLANNED", "Bonbonne ancrée/dégagée, détendeur protégé glace, tuyauterie, détecteur gaz"),
    FeatureSpec("D06", "Thermopompe", "WAVE_2_PLANNED", "Dégagement unité extérieure, serpentins/filtres, condensats, bruit"),
    FeatureSpec("D07", "Chalet fermé / inoccupé l'hiver", "MVP_WAVE_1", "Purge tuyauterie, antigel dans les siphons, consigne chauffage"),
    FeatureSpec("D08", "Bord de l'eau (lac ou rivière)", "WAVE_2_PLANNED", "Stabilité berge, quai/ancrage, érosion, conformité bande riveraine"),
    FeatureSpec("D09", "Maison bâtie avant 1990", "WAVE_2_PLANNED", "Vigilance matériaux anciens (amiante potentiel, plomb, filage ancien)"),
    FeatureSpec("D10", "Vide sanitaire", "MVP_WAVE_1", "Sol sec, pare-vapeur au sol, absence de signes de rongeurs"),
    FeatureSpec("D11", "Garage attenant", "WAVE_2_PLANNED", "Coupe-feu mur mitoyen, porte automatique (capteur), drainage dalle"),
    FeatureSpec("D12", "Piscine ou Spa", "WAVE_2_PLANNED", "Clôture/accès sécurisé, filtration, couvercle isolant, coque/toile"),
    FeatureSpec("D13", "Dépendances (grange, cabanon)", "MVP_WAVE_1", "Toiture et structure cabanon/grange, produits inflammables"),
)

VALID_FEATURE_CODES: frozenset[str] = frozenset(f.code for f in PROPERTY_FEATURES_CATALOG)
FEATURE_BY_CODE: dict[str, FeatureSpec] = {f.code: f for f in PROPERTY_FEATURES_CATALOG}
