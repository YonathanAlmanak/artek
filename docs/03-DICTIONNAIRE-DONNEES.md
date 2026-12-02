# 03 — Dictionnaire de Données Complet (16 Objets)

> **Conventions :**
> - **Clés primaires** : tous les objets utilisent un `UUIDField` (`uuid4` ou `uuid7` côté applicatif) pour éviter l'exposition d'ID séquentiels devinables dans les URL.
> - **Horodatage standard** : chaque table hérite de `created_at` et `updated_at` (`DateTimeField`, automatiques, requis).
> - **Profils de permissions** :
>   - **INT** : Intendant (ou Administrateur Artefact).
>   - **PROP** : Propriétaire (uniquement via un `PropertyMembership` actif sur la propriété).
>   - **FOURN** : Fournisseur / Sous-traitant (uniquement sur les interventions qui lui sont assignées).
>   - **Codes** : `L` = Lecture, `M` = Création / Modification, `—` = Interdit côté serveur, `*` = Conditionnel au périmètre (`visibility`, statut validé, ou mission assignée).

---

## 1. `Property` — Propriété *(Objet permanent)*

Centre de gravité du système. Rassemble l'identité, l'histoire humaine (Section A), le profil d'aiguillage technique (Section B) et l'état de synthèse.

| Champ | Type (Django / PostgreSQL) | Description | Obligatoire | Relations | Permissions (INT / PROP / FOURN) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `id` | `UUIDField` (PK) | Identifiant unique immuable. | Oui | Référencé par tous les objets patrimoniaux | INT: L \| PROP: L \| FOURN: L* |
| `reference_code` | `CharField(64)` (Unique) | Code lisible stable (ex. `P-0001-ste-emelie`). | Oui | — | INT: L/M \| PROP: L \| FOURN: L* |
| `name` | `CharField(150)` | Nom d'usage du lieu (ex. *Chalet du Lac*). | Oui | — | INT: L/M \| PROP: L \| FOURN: L* |
| `property_type` | `CharField(30)` (Enum) | `CHALET`, `RESIDENCE`, `DOMAINE`, `IMMEUBLE`, `TERRAIN`. | Oui | — | INT: L/M \| PROP: L \| FOURN: L* |
| `status` | `CharField(20)` (Enum) | `ONBOARDING`, `ACTIVE`, `SUSPENDED`, `ARCHIVED`. | Oui | — | INT: L/M \| PROP: L \| FOURN: — |
| `address_line1` | `CharField(200)` | Adresse civique d'intervention *(RP indirect Loi 25)*. | Oui | — | INT: L/M \| PROP: L \| FOURN: L* (mission active) |
| `municipality` | `CharField(100)` | Municipalité / MRC. | Oui | — | INT: L/M \| PROP: L \| FOURN: L* |
| `postal_code` | `CharField(20)` | Code postal. | Non | — | INT: L/M \| PROP: L \| FOURN: L* |
| `latitude` / `longitude` | `DecimalField(9,6)` | Coordonnées GPS (utile pour chalets ruraux isolés). | Non | — | INT: L/M \| PROP: L \| FOURN: L* (mission active) |
| `construction_year` | `PositiveSmallIntegerField` | Année de construction d'origine. | Non | — | INT: L/M \| PROP: L \| FOURN: L* |
| `active_feature_codes` | `JSONField` | Liste des codes modules actifs (`["D01","D02","D03","D07","D10","D13"]`). | Oui | Pilote l'activation des `InspectionPoint` de section `MODULE` | INT: L/M \| PROP: L \| FOURN: — |
| `story_roots` | `TextField` | Section A : Histoire de la maison et racines *(RP qualitatif)*. | Non | — | INT: L/M \| PROP: L/M* \| FOURN: — |
| `owner_attachment_concerns` | `TextField` | Section A : Ce qu'ils aiment et ce qui les inquiète *(RP qualitatif)*. | Non | — | INT: L/M \| PROP: L \| FOURN: — |
| `owner_dreams_projects` | `TextField` | Section A : Projets et rêves pour le lieu. | Non | — | INT: L/M \| PROP: L/M* \| FOURN: — |
| `lifestyle_preferences` | `TextField` | Section A : Occupation hivernale, animaux, canal préféré *(RP qualitatif)*. | Non | — | INT: L/M \| PROP: L \| FOURN: — |
| `access_instructions` | `TextField` | Consignes d'accès (boîte à clé, alarme, déneigement) *(donnée sécurité critique Loi 25)*. | Non | — | INT: L/M \| PROP: L \| FOURN: **—** *(transmis via `Intervention.contractor_instructions` bornée)* |
| `internal_notes` | `TextField` | Notes internes et vigilance Artefact. | Non | — | INT: L/M \| PROP: **—** \| FOURN: **—** |
| `health_status` | `CharField(20)` (Enum) | État général (`GOOD`, `WATCH`, `ACTION_REQUIRED`, `CRITICAL`). | Oui | — | INT: L/M \| PROP: L \| FOURN: — |
| `nextcloud_root_path` | `CharField(255)` | Chemin du dossier racine dans Nextcloud. | Non | — | INT: L/M \| PROP: — \| FOURN: — |
| `twenty_deal_or_account_id` | `CharField(100)` | Référence dossier dans Twenty CRM (Loi 25). | Non | — | INT: L/M \| PROP: — \| FOURN: — |

---

## 2. `Building` — Bâtiment

Représente chaque structure physique bâtie sur la propriété (résidence principale, garage attenant `D11`, grange ou cabanon `D13`).

| Champ | Type | Description | Obligatoire | Relations | Permissions (INT / PROP / FOURN) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `id` | `UUIDField` (PK) | Identifiant unique. | Oui | — | INT: L \| PROP: L \| FOURN: L* |
| `property` | `ForeignKey(Property)` | Propriété parente (`PROTECT`). | Oui | N:1 `Property` | INT: L/M \| PROP: L \| FOURN: L* |
| `name` | `CharField(100)` | Nom du bâtiment (ex. *Résidence principale*, *Grange*). | Oui | — | INT: L/M \| PROP: L \| FOURN: L* |
| `building_type` | `CharField(30)` (Enum) | `MAIN_HOUSE`, `GUEST_HOUSE`, `GARAGE`, `BARN`, `SHED`, `BOATHOUSE`, `OTHER`. | Oui | — | INT: L/M \| PROP: L \| FOURN: L* |
| `year_built` | `PositiveSmallIntegerField` | Année de construction spécifique. | Non | — | INT: L/M \| PROP: L \| FOURN: L* |
| `floors_count` | `PositiveSmallIntegerField` | Nombre d'étages. | Non | — | INT: L/M \| PROP: L \| FOURN: L* |
| `has_basement` | `BooleanField` | Présence d'un sous-sol. | Oui | — | INT: L/M \| PROP: L \| FOURN: L* |
| `has_crawlspace` | `BooleanField` | Présence d'un vide sanitaire (`D10`). | Oui | — | INT: L/M \| PROP: L \| FOURN: L* |
| `footprint_sqm` | `DecimalField(8,2)` | Surface au sol estimée (m²). | Non | — | INT: L/M \| PROP: L \| FOURN: L* |
| `description` | `TextField` | Description générale de la construction. | Non | — | INT: L/M \| PROP: L \| FOURN: L* |
| `is_active` | `BooleanField` | Permet d'archiver un bâtiment démoli sans perdre son passé. | Oui | — | INT: L/M \| PROP: L \| FOURN: — |

---

## 3. `Space` — Espace / Zone

Pièce intérieure, volume technique (entretoit, vide sanitaire, salle mécanique) ou zone extérieure (champ d'épuration, quai, façade).

| Champ | Type | Description | Obligatoire | Relations | Permissions (INT / PROP / FOURN) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `id` | `UUIDField` (PK) | Identifiant unique. | Oui | — | INT: L \| PROP: L \| FOURN: L* |
| `property` | `ForeignKey(Property)` | Propriété parente (`PROTECT`). | Oui | N:1 `Property` | INT: L/M \| PROP: L \| FOURN: L* |
| `building` | `ForeignKey(Building)` | Bâtiment parent (null si zone extérieure terrain). | Non | N:1 `Building` | INT: L/M \| PROP: L \| FOURN: L* |
| `parent_space` | `ForeignKey('self')` | Sous-espace hiérarchique optionnel. | Non | N:1 `Space` | INT: L/M \| PROP: L \| FOURN: L* |
| `name` | `CharField(100)` | Nom de l'espace (ex. *Entretoit*, *Vide sanitaire*). | Oui | — | INT: L/M \| PROP: L \| FOURN: L* |
| `space_type` | `CharField(30)` (Enum) | `INTERIOR_ROOM`, `ATTIC`, `BASEMENT`, `CRAWLSPACE`, `UTILITY_ROOM`, `EXTERIOR_ZONE`, `ROOF_ZONE`. | Oui | — | INT: L/M \| PROP: L \| FOURN: L* |
| `floor_level` | `CharField(30)` | Étage / niveau. | Non | — | INT: L/M \| PROP: L \| FOURN: L* |
| `notes` | `TextField` | Notes d'accès ou particularités. | Non | — | INT: L/M \| PROP: L \| FOURN: L* |

---

## 4. `Component` — Composante physique du bâtiment

Élément durable de l'ouvrage (toiture, parement, fondation, fenestration, galerie, drainage, escalier) suivi dans le temps.

| Champ | Type | Description | Obligatoire | Relations | Permissions (INT / PROP / FOURN) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `id` | `UUIDField` (PK) | Identifiant unique. | Oui | — | INT: L \| PROP: L \| FOURN: L* |
| `property` | `ForeignKey(Property)` | Propriété parente (`PROTECT`). | Oui | N:1 `Property` | INT: L/M \| PROP: L \| FOURN: L* |
| `building` | `ForeignKey(Building)` | Bâtiment concerné. | Non | N:1 `Building` | INT: L/M \| PROP: L \| FOURN: L* |
| `space` | `ForeignKey(Space)` | Espace précis si pertinent. | Non | N:1 `Space` | INT: L/M \| PROP: L \| FOURN: L* |
| `category` | `CharField(40)` (Enum) | `ROOFING`, `SIDING`, `FOUNDATION`, `WINDOWS_DOORS`, `BALCONY_DECK`, `DRAINAGE`, `INSULATION`, `STRUCTURE`, `PLUMBING_LINES`, `ELECTRICAL_DISTRIBUTION`. | Oui | — | INT: L/M \| PROP: L \| FOURN: L* |
| `name` | `CharField(120)` | Nom descriptif (ex. *Toiture tôle versant Sud*). | Oui | — | INT: L/M \| PROP: L \| FOURN: L* |
| `material_specs` | `CharField(200)` | Matériau et mise en œuvre. | Non | — | INT: L/M \| PROP: L \| FOURN: L* |
| `installed_year` | `PositiveSmallIntegerField` | Année de pose ou réfection connue. | Non | — | INT: L/M \| PROP: L \| FOURN: L* |
| `expected_lifespan_years` | `PositiveSmallIntegerField` | Durée de vie indicative (en années). | Non | — | INT: L/M \| PROP: L \| FOURN: — |
| `condition_status` | `CharField(20)` (Enum) | État courant (`GOOD`, `FAIR`, `WORN`, `CRITICAL`, `UNKNOWN`). | Oui | Synthèse mise à jour sans effacer les `Observation`s | INT: L/M \| PROP: L \| FOURN: L* |
| `linked_point_code` | `CharField(16)` | Code grille associé (ex. `C07`). | Non | — | INT: L/M \| PROP: — \| FOURN: — |
| `is_active` | `BooleanField` | Faux si remplacé lors d'une rénovation majeure. | Oui | — | INT: L/M \| PROP: L \| FOURN: — |

---

## 5. `Equipment` — Équipement / Système technique

Appareil ou installation possédant ses propres dates de fabrication/garantie, un cycle d'entretien préventif et une traçabilité de remplacement.

| Champ | Type | Description | Obligatoire | Relations | Permissions (INT / PROP / FOURN) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `id` | `UUIDField` (PK) | Identifiant unique. | Oui | — | INT: L \| PROP: L \| FOURN: L* |
| `property` | `ForeignKey(Property)` | Propriété parente (`PROTECT`). | Oui | N:1 `Property` | INT: L/M \| PROP: L \| FOURN: L* |
| `building` | `ForeignKey(Building)` | Bâtiment hébergeant l'appareil. | Non | N:1 `Building` | INT: L/M \| PROP: L \| FOURN: L* |
| `space` | `ForeignKey(Space)` | Emplacement exact (ex. *Salle mécanique*). | Non | N:1 `Space` | INT: L/M \| PROP: L \| FOURN: L* |
| `category` | `CharField(40)` (Enum) | `WATER_HEATER`, `SUMP_PUMP`, `HEATING`, `HEAT_PUMP`, `WOOD_STOVE`, `HRV_VENTILATION`, `ELECTRICAL_PANEL`, `WELL_SYSTEM`, `SEPTIC_SYSTEM`, `POOL_SPA`, `SMOKE_CO_ALARM`. | Oui | — | INT: L/M \| PROP: L \| FOURN: L* |
| `name` | `CharField(120)` | Libellé (ex. *Chauffe-eau 60 gal Giant*). | Oui | — | INT: L/M \| PROP: L \| FOURN: L* |
| `manufacturer` | `CharField(80)` | Fabricant. | Non | — | INT: L/M \| PROP: L \| FOURN: L* |
| `model_number` | `CharField(80)` | Référence modèle. | Non | — | INT: L/M \| PROP: L \| FOURN: L* |
| `serial_number` | `CharField(80)` | Numéro de série. | Non | — | INT: L/M \| PROP: L \| FOURN: L* |
| `manufactured_date` | `DateField` | Date de fabrication (plaque signalétique). | Non | — | INT: L/M \| PROP: L \| FOURN: L* |
| `installed_date` | `DateField` | Date de mise en service. | Non | — | INT: L/M \| PROP: L \| FOURN: L* |
| `warranty_expires_at` | `DateField` | Date de fin de garantie. | Non | — | INT: L/M \| PROP: L \| FOURN: L* |
| `maintenance_interval_months` | `PositiveSmallIntegerField` | Périodicité d'entretien (ex. `12` mois pour ramonage/VRC). | Non | — | INT: L/M \| PROP: L \| FOURN: — |
| `next_service_due_at` | `DateField` | Prochaine date d'entretien préventif planifiée. | Non | — | INT: L/M \| PROP: L \| FOURN: L* |
| `operational_status` | `CharField(20)` (Enum) | `OPERATIONAL`, `WATCH`, `FAULTY`, `OUT_OF_SERVICE`, `REPLACED`. | Oui | — | INT: L/M \| PROP: L \| FOURN: L* |
| `replaced_by` | `ForeignKey('self')` | Pointe vers le nouvel équipement en cas de remplacement. | Non | 1:1 `Equipment` | INT: L/M \| PROP: L \| FOURN: — |

---

## 6. `Visit` — Visite *(Événement daté)*

Capture une visite terrain à une date précise, avec ses conditions, sa synthèse client et ses notes internes confidentielles.

| Champ | Type | Description | Obligatoire | Relations | Permissions (INT / PROP / FOURN) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `id` | `UUIDField` (PK) | Identifiant unique. | Oui | — | INT: L \| PROP: L* \| FOURN: — |
| `visit_code` | `CharField(30)` | Code chronologique par propriété (ex. `V-0101`). | Oui | — | INT: L \| PROP: L* \| FOURN: — |
| `property` | `ForeignKey(Property)` | Propriété visitée (`PROTECT`). | Oui | N:1 `Property` | INT: L/M \| PROP: L* \| FOURN: — |
| `template` | `ForeignKey(InspectionTemplate)` | Modèle de grille appliqué lors de cette visite (`PROTECT`). | Oui | N:1 `InspectionTemplate` | INT: L/M \| PROP: L* \| FOURN: — |
| `inspector` | `ForeignKey(User)` | Intendant ayant réalisé la visite (`PROTECT`). | Oui | N:1 `User` | INT: L/M \| PROP: L* \| FOURN: — |
| `visit_type` | `CharField(25)` (Enum) | `BSI`, `REGULAR_MAINTENANCE`, `SEASONAL_WINTERIZING`, `EMERGENCY`, `FOLLOW_UP`. | Oui | — | INT: L/M \| PROP: L* \| FOURN: — |
| `status` | `CharField(20)` (Enum) | `PLANNED`, `IN_PROGRESS`, `TO_REVIEW`, `VALIDATED_SHARED`, `ARCHIVED`. | Oui | PROP ne voit que `VALIDATED_SHARED` / `ARCHIVED` | INT: L/M \| PROP: L* \| FOURN: — |
| `scheduled_at` | `DateTimeField` | Date/heure planifiée. | Non | — | INT: L/M \| PROP: L \| FOURN: — |
| `visited_at` | `DateTimeField` | Date/heure effective de visite terrain. | Non | — | INT: L/M \| PROP: L* \| FOURN: — |
| `weather_conditions` | `CharField(200)` | Météo constatée. | Non | — | INT: L/M \| PROP: L* \| FOURN: — |
| `positive_highlights` | `TextField` | Section E.1 : Ce qui va bien (rassurant et valorisant). | Non | — | INT: L/M \| PROP: L* \| FOURN: — |
| `owner_summary` | `TextField` | Section E.2 : Résumé partagé au propriétaire (`UC-03`). | Non | — | INT: L/M \| PROP: L* \| FOURN: — |
| `next_visit_recommendation` | `CharField(255)` | Section E.3 : Prochaine visite recommandée. | Non | — | INT: L/M \| PROP: L* \| FOURN: — |
| `internal_notes` | `TextField` | Notes internes Artefact. | Non | — | INT: L/M \| PROP: **—** \| FOURN: **—** |
| `published_to_owner_at` | `DateTimeField` | Horodatage de validation/partage. | Non | — | INT: L \| PROP: L* \| FOURN: — |
| `client_sync_id` | `UUIDField` (Unique null) | Clé d'idempotence générée côté client pour futur brouillon hors-ligne. | Non | — | INT: L/M \| PROP: — \| FOURN: — |
| `revision` | `PositiveIntegerField` | Compteur de version optimiste (anti-écrasement lors de synchro différée). | Oui | — | INT: L \| PROP: — \| FOURN: — |

---

## 7. `InspectionTemplate` — Modèle de grille d'inspection

Référentiel versionné permettant de réutiliser et faire évoluer la grille Artefact sans altérer les visites passées.

| Champ | Type | Description | Obligatoire | Relations | Permissions (INT / PROP / FOURN) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `id` | `UUIDField` (PK) | Identifiant unique. | Oui | — | INT: L \| PROP: — \| FOURN: — |
| `code` | `CharField(40)` (Unique) | Code technique (ex. `ARTEFACT_STANDARD_V1`). | Oui | — | INT: L/M \| PROP: — \| FOURN: — |
| `name` | `CharField(120)` | Nom affiché du modèle. | Oui | — | INT: L/M \| PROP: L* \| FOURN: — |
| `version` | `PositiveSmallIntegerField` | Numéro de version incrémental. | Oui | — | INT: L/M \| PROP: — \| FOURN: — |
| `description` | `TextField` | Périmètre et usage du modèle. | Non | — | INT: L/M \| PROP: — \| FOURN: — |
| `is_default` | `BooleanField` | Sélectionné par défaut lors d'un BSI / visite. | Oui | — | INT: L/M \| PROP: — \| FOURN: — |
| `is_active` | `BooleanField` | Disponible pour les nouvelles visites. | Oui | — | INT: L/M \| PROP: — \| FOURN: — |

---

## 8. `InspectionPoint` — Point de contrôle configurable

Définit chacun des 23 points du Noyau (`C01`–`C23`) et des Modules spécifiques (`D01`–`D13`) rattachés à un `InspectionTemplate`.

| Champ | Type | Description | Obligatoire | Relations | Permissions (INT / PROP / FOURN) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `id` | `UUIDField` (PK) | Identifiant unique. | Oui | — | INT: L \| PROP: — \| FOURN: — |
| `template` | `ForeignKey(InspectionTemplate)` | Modèle parent (`PROTECT`). | Oui | N:1 `InspectionTemplate` | INT: L/M \| PROP: — \| FOURN: — |
| `code` | `CharField(16)` | Code point (`C01`..`C23`, `D01`..`D13`). | Oui | — | INT: L/M \| PROP: L* \| FOURN: — |
| `section` | `CharField(20)` (Enum) | `CORE` (Noyau 23 pts) ou `MODULE` (Module conditionnel). | Oui | — | INT: L/M \| PROP: L* \| FOURN: — |
| `activation_feature_code` | `CharField(16)` | Code de `Property.active_feature_codes` requis pour activer le module (null si `CORE`). | Non | Correspondance logique avec `Property` | INT: L/M \| PROP: — \| FOURN: — |
| `title` | `CharField(120)` | Libellé du point de contrôle. | Oui | — | INT: L/M \| PROP: L* \| FOURN: — |
| `guidance` | `TextField` | Aide-mémoire terrain (éléments à vérifier). | Non | — | INT: L/M \| PROP: L* \| FOURN: — |
| `default_component_category` | `CharField(40)` | Catégorie par défaut pour aider au rattachement. | Non | — | INT: L/M \| PROP: — \| FOURN: — |
| `sort_order` | `PositiveSmallIntegerField` | Ordre d'affichage. | Oui | — | INT: L/M \| PROP: — \| FOURN: — |
| `implementation_wave` | `CharField(25)` (Enum) | `MVP_WAVE_1` (Noyau 23 + 6 modules base) ou `WAVE_2_PLANNED` (7 modules documentés). | Oui | — | INT: L/M \| PROP: — \| FOURN: — |
| `is_active` | `BooleanField` | Activation du point dans le modèle (`False` pour `WAVE_2_PLANNED` au lancement). | Oui | — | INT: L/M \| PROP: — \| FOURN: — |

---

## 9. `Observation` — Constat daté

Enregistrement élémentaire d'un constat à un instant précis. **Jamais écrasé par les visites ultérieures.**

| Champ | Type | Description | Obligatoire | Relations | Permissions (INT / PROP / FOURN) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `id` | `UUIDField` (PK) | Identifiant unique. | Oui | — | INT: L \| PROP: L* \| FOURN: L* |
| `property` | `ForeignKey(Property)` | Propriété concernée (`PROTECT`). | Oui | N:1 `Property` | INT: L/M \| PROP: L* \| FOURN: L* |
| `visit` | `ForeignKey(Visit)` | Visite d'origine (null si constat hors visite). | Non | N:1 `Visit` | INT: L/M \| PROP: L* \| FOURN: — |
| `inspection_point` | `ForeignKey(InspectionPoint)` | Point évalué (`Cxx` / `Dxx`). | Non | N:1 `InspectionPoint` | INT: L/M \| PROP: L* \| FOURN: — |
| `component` | `ForeignKey(Component)` | Composante physique visée. | Non | N:1 `Component` | INT: L/M \| PROP: L* \| FOURN: L* |
| `equipment` | `ForeignKey(Equipment)` | Équipement visé. | Non | N:1 `Equipment` | INT: L/M \| PROP: L* \| FOURN: L* |
| `space` | `ForeignKey(Space)` | Espace localisant le constat. | Non | N:1 `Space` | INT: L/M \| PROP: L* \| FOURN: L* |
| `severity` | `CharField(20)` (Enum) | `RAS`, `INDICE`, `DEFECT`, `SAFETY`, `NOT_INSPECTED`. | Oui | — | INT: L/M \| PROP: L* \| FOURN: L* |
| `title` | `CharField(150)` | Intitulé court du constat. | Non | — | INT: L/M \| PROP: L* \| FOURN: L* |
| `note` | `TextField` | Constat factuel (partageable selon `visibility`). | Non | — | INT: L/M \| PROP: L* \| FOURN: L* |
| `recommendation` | `TextField` | Recommandation formulée par l'intendant. | Non | — | INT: L/M \| PROP: L* \| FOURN: — |
| `internal_note` | `TextField` | Note interne confidentielle Artefact. | Non | — | INT: L/M \| PROP: **—** \| FOURN: **—** |
| `visibility` | `CharField(25)` (Enum) | `INTERNAL_ONLY`, `OWNER_VISIBLE`, `CONTRACTOR_SHARED`. | Oui | — | INT: L/M \| PROP: L* \| FOURN: L* |
| `observed_at` | `DateTimeField` | Date/heure exacte du constat terrain. | Oui | — | INT: L/M \| PROP: L* \| FOURN: L* |
| `author` | `ForeignKey(User)` | Auteur du constat (`PROTECT`). | Oui | N:1 `User` | INT: L \| PROP: L* \| FOURN: L* |
| `client_sync_id` | `UUIDField` (Unique null) | Clé d'idempotence pour soumission différée de brouillons terrain. | Non | — | INT: L/M \| PROP: — \| FOURN: L*/M* |
| `revision` | `PositiveIntegerField` | Version optimiste du constat pour détection de conflit. | Oui | — | INT: L \| PROP: — \| FOURN: — |

---

## 10. `Media` — Photographies et croquis terrain

Médias visuels capturés lors des visites ou interventions, stockés physiquement dans Nextcloud et indexés dans PostgreSQL.

| Champ | Type | Description | Obligatoire | Relations | Permissions (INT / PROP / FOURN) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `id` | `UUIDField` (PK) | Identifiant unique. | Oui | — | INT: L \| PROP: L* \| FOURN: L* |
| `property` | `ForeignKey(Property)` | Propriété parente (`PROTECT`). | Oui | N:1 `Property` | INT: L/M \| PROP: L* \| FOURN: L* |
| `visit` | `ForeignKey(Visit)` | Visite associée (inclut `GENERAL` / croquis). | Non | N:1 `Visit` | INT: L/M \| PROP: L* \| FOURN: — |
| `observation` | `ForeignKey(Observation)` | Constat illustré. | Non | N:1 `Observation` | INT: L/M \| PROP: L* \| FOURN: L* |
| `intervention` | `ForeignKey(Intervention)` | Intervention illustrée (avant/pendant/après). | Non | N:1 `Intervention` | INT: L/M \| PROP: L* \| FOURN: L*/M* |
| `stage` | `CharField(20)` (Enum) | `GENERAL`, `SKETCH`, `INSPECTION`, `BEFORE_WORK`, `DURING_WORK`, `AFTER_WORK`. | Oui | — | INT: L/M \| PROP: L* \| FOURN: L*/M* |
| `caption` | `CharField(200)` | Légende descriptive. | Non | — | INT: L/M \| PROP: L* \| FOURN: L*/M* |
| `original_filename` | `CharField(255)` | Nom du fichier source. | Oui | — | INT: L \| PROP: L* \| FOURN: L* |
| `mime_type` | `CharField(100)` | Type MIME image. | Oui | — | INT: L \| PROP: L* \| FOURN: L* |
| `file_size_bytes` | `BigIntegerField` | Taille en octets. | Oui | — | INT: L \| PROP: L* \| FOURN: L* |
| `nextcloud_path` | `CharField(500)` | Chemin WebDAV dans Nextcloud. | Oui | — | INT: L \| PROP: — \| FOURN: — |
| `nextcloud_file_id` | `CharField(100)` | ID interne Nextcloud (`oc:fileid`). | Non | — | INT: L \| PROP: — \| FOURN: — |
| `sha256` | `CharField(64)` | Empreinte de vérification d'intégrité. | Non | — | INT: L \| PROP: — \| FOURN: — |
| `visibility` | `CharField(25)` (Enum) | `INTERNAL_ONLY`, `OWNER_VISIBLE`, `CONTRACTOR_SHARED`. | Oui | — | INT: L/M \| PROP: L* \| FOURN: L* |
| `captured_at` | `DateTimeField` | Date de prise de vue. | Oui | — | INT: L/M \| PROP: L* \| FOURN: L*/M* |
| `uploaded_by` | `ForeignKey(User)` | Utilisateur déposant (`PROTECT`). | Oui | N:1 `User` | INT: L \| PROP: L* \| FOURN: L*/M* |
| `client_sync_id` | `UUIDField` (Unique null) | Clé d'idempotence empêchant le doublon d'upload photo après reconnexion. | Non | — | INT: L/M \| PROP: — \| FOURN: L*/M* |

---

## 11. `Intervention` — Action corrective, préventive ou demande

Conserve l'enchaînement complet : **constat initial → consignes & exécution → rapport fournisseur → vérification finale**.

| Champ | Type | Description | Obligatoire | Relations | Permissions (INT / PROP / FOURN) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `id` | `UUIDField` (PK) | Identifiant unique. | Oui | — | INT: L \| PROP: L* \| FOURN: L* |
| `code` | `CharField(20)` | Code séquentiel par propriété (ex. `T-0001`). | Oui | — | INT: L \| PROP: L* \| FOURN: L* |
| `property` | `ForeignKey(Property)` | Propriété concernée (`PROTECT`). | Oui | N:1 `Property` | INT: L/M \| PROP: L*/M* \| FOURN: L* |
| `project` | `ForeignKey(Project)` | Projet parent éventuel (`SET_NULL`). | Non | N:1 `Project` | INT: L/M \| PROP: L* \| FOURN: L* |
| `source_observation` | `ForeignKey(Observation)` | Constat initial déclencheur (`PROTECT`). | Non | N:1 `Observation` | INT: L/M \| PROP: L* \| FOURN: L* |
| `component` | `ForeignKey(Component)` | Composante ciblée. | Non | N:1 `Component` | INT: L/M \| PROP: L* \| FOURN: L* |
| `equipment` | `ForeignKey(Equipment)` | Équipement ciblé. | Non | N:1 `Equipment` | INT: L/M \| PROP: L* \| FOURN: L* |
| `intervention_type` | `CharField(25)` (Enum) | `CORRECTIVE`, `PREVENTIVE`, `OWNER_REQUEST`, `INSPECTION_FOLLOWUP`. | Oui | — | INT: L/M \| PROP: L*/M* \| FOURN: L* |
| `priority` | `CharField(20)` (Enum) | `LOW`, `MEDIUM`, `HIGH`, `SAFETY_URGENT`. | Oui | — | INT: L/M \| PROP: L* \| FOURN: L* |
| `status` | `CharField(25)` (Enum) | `REQUESTED`, `TO_PLAN`, `SCHEDULED`, `IN_PROGRESS`, `COMPLETED_TO_VERIFY`, `CLOSED`, `CANCELLED`. | Oui | — | INT: L/M \| PROP: L* \| FOURN: L*/M* |
| `title` | `CharField(150)` | Titre de l'intervention. | Oui | — | INT: L/M \| PROP: L*/M* \| FOURN: L* |
| `description` | `TextField` | Description du problème ou besoin. | Non | — | INT: L/M \| PROP: L*/M* \| FOURN: L* |
| `contractor_instructions` | `TextField` | Consignes techniques et sécurité pour l'exécutant. | Non | — | INT: L/M \| PROP: L* \| FOURN: L* |
| `assigned_participant` | `ForeignKey(Participant)` | Fournisseur / professionnel assigné (`PROTECT`). | Non | N:1 `Participant` | INT: L/M \| PROP: L* \| FOURN: L* |
| `requested_by` | `ForeignKey(User)` | Demandeur initial (`PROTECT`). | Oui | N:1 `User` | INT: L \| PROP: L* \| FOURN: — |
| `due_date` | `DateField` | Échéance souhaitée. | Non | — | INT: L/M \| PROP: L* \| FOURN: L* |
| `scheduled_start` / `scheduled_end` | `DateTimeField` | Créneau planifié d'intervention. | Non | — | INT: L/M \| PROP: L* \| FOURN: L* |
| `completed_at` | `DateTimeField` | Date d'achèvement par le fournisseur. | Non | — | INT: L/M \| PROP: L* \| FOURN: L*/M* |
| `contractor_report` | `TextField` | Rapport des travaux effectués par le fournisseur. | Non | — | INT: L/M \| PROP: L* \| FOURN: L*/M* |
| `verification_outcome` | `TextField` | Validation finale et résultat constaté par l'intendant. | Non | — | INT: L/M \| PROP: L* \| FOURN: L* |
| `estimated_cost` / `actual_cost` | `DecimalField(10,2)` | Montants estimé / facturé. | Non | — | INT: L/M \| PROP: L* (`can_view_financials`) \| FOURN: — |
| `visibility` | `CharField(25)` (Enum) | `INTERNAL_ONLY`, `OWNER_VISIBLE`, `CONTRACTOR_SHARED`. | Oui | — | INT: L/M \| PROP: L* \| FOURN: L* |
| `internal_notes` | `TextField` | Notes confidentielles Artefact. | Non | — | INT: L/M \| PROP: **—** \| FOURN: **—** |
| `client_sync_id` | `UUIDField` (Unique null) | Clé d'idempotence pour saisie terrain différée (ex. rapport fournisseur en zone blanche). | Non | — | INT: L/M \| PROP: — \| FOURN: L*/M* |
| `revision` | `PositiveIntegerField` | Compteur de révision optimiste. | Oui | — | INT: L \| PROP: — \| FOURN: — |

---

## 12. `Project` — Projet patrimonial

Regroupe un ensemble cohérent d'interventions, documents et jalons (rénovation, mise aux normes, agrandissement).

| Champ | Type | Description | Obligatoire | Relations | Permissions (INT / PROP / FOURN) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `id` | `UUIDField` (PK) | Identifiant unique. | Oui | — | INT: L \| PROP: L* \| FOURN: L* |
| `code` | `CharField(20)` | Code projet (ex. `PRJ-001`). | Oui | — | INT: L \| PROP: L* \| FOURN: L* |
| `property` | `ForeignKey(Property)` | Propriété concernée (`PROTECT`). | Oui | N:1 `Property` | INT: L/M \| PROP: L \| FOURN: L* |
| `title` | `CharField(150)` | Intitulé du projet. | Oui | — | INT: L/M \| PROP: L \| FOURN: L* |
| `objective` | `TextField` | Objectifs patrimoniaux et portée. | Non | — | INT: L/M \| PROP: L \| FOURN: L* |
| `status` | `CharField(25)` (Enum) | `IDEA`, `SCOPING`, `APPROVED`, `IN_PROGRESS`, `ON_HOLD`, `COMPLETED`, `ARCHIVED`. | Oui | — | INT: L/M \| PROP: L \| FOURN: L* |
| `target_start_date` / `target_end_date` | `DateField` | Dates prévisionnelles. | Non | — | INT: L/M \| PROP: L \| FOURN: L* |
| `actual_end_date` | `DateField` | Date réelle de fin de projet. | Non | — | INT: L/M \| PROP: L \| FOURN: — |
| `budget_estimated` | `DecimalField(12,2)` | Budget estimatif global. | Non | — | INT: L/M \| PROP: L* (`can_view_financials`) \| FOURN: — |
| `lead_steward` | `ForeignKey(User)` | Intendant responsable (`PROTECT`). | Oui | N:1 `User` | INT: L/M \| PROP: L \| FOURN: L* |
| `visibility` | `CharField(25)` (Enum) | `INTERNAL_ONLY`, `OWNER_VISIBLE`. | Oui | — | INT: L/M \| PROP: L* \| FOURN: — |
| `internal_notes` | `TextField` | Notes internes de pilotage. | Non | — | INT: L/M \| PROP: **—** \| FOURN: **—** |

---

## 13. `Participant` — Participant lié à une propriété

Toute personne ou entité rattachée à une propriété (propriétaire, occupant, intendant, fournisseur, professionnel), avec lien vers Twenty CRM.

| Champ | Type | Description | Obligatoire | Relations | Permissions (INT / PROP / FOURN) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `id` | `UUIDField` (PK) | Identifiant unique. | Oui | — | INT: L \| PROP: L* \| FOURN: — |
| `property` | `ForeignKey(Property)` | Propriété associée (`PROTECT`). | Oui | N:1 `Property` | INT: L/M \| PROP: L* \| FOURN: — |
| `user` | `ForeignKey(User)` | Compte ARTEC associé si la personne se connecte (`SET_NULL`). | Non | N:1 `User` | INT: L/M \| PROP: — \| FOURN: — |
| `participant_category` | `CharField(25)` (Enum) | `OWNER`, `OCCUPANT`, `STEWARD`, `CONTRACTOR`, `PROFESSIONAL`. | Oui | — | INT: L/M \| PROP: L* \| FOURN: — |
| `display_name` | `CharField(150)` | Nom public ou raison sociale *(RP direct si personne physique — soumis au registre Loi 25)*. | Oui | — | INT: L/M \| PROP: L* \| FOURN: L* (soi-même) |
| `specialty_or_role` | `CharField(120)` | Corps de métier ou fonction (ex. *Électricien maître*). | Non | — | INT: L/M \| PROP: L* \| FOURN: — |
| `twenty_contact_id` | `CharField(100)` | ID fiche Twenty CRM (détient téléphone, courriel, adresse de facturation — Loi 25). | Non | — | INT: L/M \| PROP: — \| FOURN: — |
| `is_primary` | `BooleanField` | Contact principal de sa catégorie pour ce bien. | Oui | — | INT: L/M \| PROP: L* \| FOURN: — |
| `is_active` | `BooleanField` | Indique si le participant est toujours actif sur le dossier (révocation sans perte d'historique). | Oui | — | INT: L/M \| PROP: L* \| FOURN: — |
| `anonymized_at` | `DateTimeField` | Date d'anonymisation Loi 25 du participant tout en conservant le lien sur les travaux passés. | Non | — | Admin / INT |
| `visibility` | `CharField(25)` (Enum) | `INTERNAL_ONLY`, `OWNER_VISIBLE`. | Oui | — | INT: L/M \| PROP: L* \| FOURN: — |
| `notes` | `TextField` | Notes opérationnelles non sensibles. | Non | — | INT: L/M \| PROP: L* \| FOURN: — |
| `internal_notes` | `TextField` | Appréciation interne Artefact. | Non | — | INT: L/M \| PROP: **—** \| FOURN: **—** |

---

## 14. `Document` — Archive documentaire Nextcloud

Contrats, plans, factures, garanties, tests d'eau, permis et rapports générés, indexés dans PostgreSQL et stockés dans Nextcloud.

| Champ | Type | Description | Obligatoire | Relations | Permissions (INT / PROP / FOURN) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `id` | `UUIDField` (PK) | Identifiant unique. | Oui | — | INT: L \| PROP: L* \| FOURN: L* |
| `property` | `ForeignKey(Property)` | Propriété racine (`PROTECT`). | Oui | N:1 `Property` | INT: L/M \| PROP: L* \| FOURN: L* |
| `category` | `CharField(30)` (Enum) | `CONTRACT`, `PLAN_DRAWING`, `INVOICE`, `WARRANTY`, `INSPECTION_REPORT`, `WATER_TEST`, `PERMIT`, `ARCHIVE`, `OTHER`. | Oui | — | INT: L/M \| PROP: L* \| FOURN: L* |
| `title` | `CharField(180)` | Titre clair du document. | Oui | — | INT: L/M \| PROP: L* \| FOURN: L* |
| `description` | `TextField` | Contexte / résumé. | Non | — | INT: L/M \| PROP: L* \| FOURN: L* |
| `document_date` | `DateField` | Date métier du document. | Non | — | INT: L/M \| PROP: L* \| FOURN: L* |
| `expires_at` | `DateField` | Date d'échéance (garantie, test annuel, permis). | Non | — | INT: L/M \| PROP: L* \| FOURN: — |
| `version_number` | `PositiveSmallIntegerField` | Numéro de version logique. | Oui | — | INT: L/M \| PROP: L* \| FOURN: L* |
| `supersedes` | `ForeignKey('self')` | Lien vers la version précédente archivée (`SET_NULL`). | Non | N:1 `Document` | INT: L/M \| PROP: L* \| FOURN: — |
| `building` / `component` / `equipment` | `ForeignKey` (optionnels) | Rattachements patrimoniaux ciblés (`SET_NULL`). | Non | N:1 | INT: L/M \| PROP: L* \| FOURN: L* |
| `visit` / `intervention` / `project` | `ForeignKey` (optionnels) | Rattachements opérationnels ciblés (`SET_NULL`). | Non | N:1 | INT: L/M \| PROP: L* \| FOURN: L* |
| `original_filename` | `CharField(255)` | Nom du fichier déposé. | Oui | — | INT: L \| PROP: L* \| FOURN: L* |
| `mime_type` | `CharField(100)` | Type MIME (`application/pdf`, etc.). | Oui | — | INT: L \| PROP: L* \| FOURN: L* |
| `file_size_bytes` | `BigIntegerField` | Taille en octets. | Oui | — | INT: L \| PROP: L* \| FOURN: L* |
| `nextcloud_path` | `CharField(500)` | Chemin WebDAV Nextcloud. | Oui | — | INT: L \| PROP: — \| FOURN: — |
| `nextcloud_file_id` | `CharField(100)` | ID Nextcloud. | Non | — | INT: L \| PROP: — \| FOURN: — |
| `visibility` | `CharField(25)` (Enum) | `INTERNAL_ONLY`, `OWNER_VISIBLE`, `CONTRACTOR_SHARED`. | Oui | — | INT: L/M \| PROP: L* \| FOURN: L* |
| `is_archived` | `BooleanField` | Classement en archive historique. | Oui | — | INT: L/M \| PROP: L* \| FOURN: — |
| `uploaded_by` | `ForeignKey(User)` | Utilisateur déposant (`PROTECT`). | Oui | N:1 `User` | INT: L \| PROP: L* \| FOURN: L* |

---

## 15. `ActivityLog` — Activité & Historique immuable

Table en ajout seul (*append-only*) conservant la trace chronologique complète de la propriété.

| Champ | Type | Description | Obligatoire | Relations | Permissions (INT / PROP / FOURN) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `id` | `UUIDField` (PK) | Identifiant unique. | Oui | — | INT: L \| PROP: L* \| FOURN: L* |
| `property` | `ForeignKey(Property)` | Propriété concernée (`PROTECT`). | Oui | N:1 `Property` | INT: L \| PROP: L* \| FOURN: L* |
| `actor` | `ForeignKey(User)` | Auteur de l'action (`SET_NULL` si système). | Non | N:1 `User` | INT: L \| PROP: L* \| FOURN: L* |
| `event_type` | `CharField(50)` (Enum) | `PROPERTY_CREATED`, `VISIT_VALIDATED`, `OBSERVATION_FLAGGED`, `INTERVENTION_CREATED`, `INTERVENTION_STATUS_CHANGED`, `PROJECT_UPDATED`, `DOCUMENT_SHARED`, `EQUIPMENT_REPLACED`, `OWNER_REQUEST_SUBMITTED`. | Oui | — | INT: L \| PROP: L* \| FOURN: L* |
| `target_model` | `CharField(50)` | Nom du modèle concerné (`Visit`, `Intervention`, etc.). | Oui | — | INT: L \| PROP: L* \| FOURN: L* |
| `target_object_id` | `UUIDField` | UUID de l'objet concerné. | Oui | — | INT: L \| PROP: L* \| FOURN: L* |
| `summary` | `CharField(255)` | Description humaine de l'événement. | Oui | — | INT: L \| PROP: L* \| FOURN: L* |
| `payload` | `JSONField` | Détails structurés (ex. ancien/nouveau statut). | Non | — | INT: L \| PROP: L* \| FOURN: — |
| `visibility` | `CharField(25)` (Enum) | `INTERNAL_ONLY`, `OWNER_VISIBLE`, `CONTRACTOR_SHARED`. | Oui | — | INT: L \| PROP: L* \| FOURN: L* |
| `occurred_at` | `DateTimeField` | Horodatage exact de l'événement. | Oui | — | INT: L \| PROP: L* \| FOURN: L* |

---

## 16. `User` / `Role` / `Permission` — Comptes et habilitations

L'authentification repose sur `User` (`AbstractUser` étendu), et l'autorisation contextuelle sur `PropertyMembership` + `Role`.

### 16.a `User`
| Champ | Type | Description | Obligatoire | Relations | Permissions |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `id` | `UUIDField` (PK) | Identifiant unique. | Oui | — | Admin / Soi-même |
| `email` | `EmailField` (Unique) | Identifiant de connexion. | Oui | — | Admin / INT / Soi-même |
| `first_name` / `last_name` | `CharField(100)` | Identité affichée. | Oui | — | Membres autorisés |
| `global_role` | `CharField(20)` (Enum) | `ARTEFACT_ADMIN`, `STEWARD`, `OWNER`, `CONTRACTOR`. | Oui | — | Admin |
| `twenty_contact_id` | `CharField(100)` | Référence optionnelle Twenty CRM. | Non | — | Admin / INT |
| `is_active` | `BooleanField` | Activation/suspension immédiate du compte. | Oui | — | Admin / INT |
| `anonymized_at` | `DateTimeField` | Date d'anonymisation Loi 25 (remplacement nom/email après expiration de rétention). | Non | — | Admin |

### 16.b `Role`
| Champ | Type | Description | Obligatoire | Relations | Permissions |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `id` | `UUIDField` (PK) | Identifiant unique. | Oui | — | Admin |
| `code` | `CharField(30)` (Unique) | `ARTEFACT_ADMIN`, `STEWARD_LEAD`, `STEWARD_SUPPORT`, `OWNER`, `OCCUPANT_READONLY`, `CONTRACTOR`. | Oui | — | Admin |
| `name` | `CharField(80)` | Libellé du rôle. | Oui | — | Tous |
| `permission_codes` | `JSONField` | Capacités atomiques (`view_property`, `conduct_visit`, `view_internal_notes`, `validate_visit`, `assign_contractor`, `upload_work_report`, `view_documents`, `manage_participants`). | Oui | — | Admin |

### 16.c `PropertyMembership` *(Lien d'habilitation User ↔ Property ↔ Role)*
| Champ | Type | Description | Obligatoire | Relations | Permissions |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `id` | `UUIDField` (PK) | Identifiant unique. | Oui | — | INT: L/M \| PROP: L \| FOURN: — |
| `user` | `ForeignKey(User)` | Utilisateur autorisé (`CASCADE`). | Oui | N:1 `User` | INT: L/M \| PROP: L \| FOURN: — |
| `property` | `ForeignKey(Property)` | Propriété concernée (`CASCADE`). | Oui | N:1 `Property` | INT: L/M \| PROP: L \| FOURN: — |
| `role` | `ForeignKey(Role)` | Rôle exercé sur cette propriété (`PROTECT`). | Oui | N:1 `Role` | INT: L/M \| PROP: L \| FOURN: — |
| `can_view_financials` | `BooleanField` | Droit d'accès aux factures, coûts et budgets. | Oui | — | INT: L/M \| PROP: L \| FOURN: — |
| `can_submit_requests` | `BooleanField` | Droit de créer une demande `OWNER_REQUEST`. | Oui | — | INT: L/M \| PROP: L \| FOURN: — |
| `valid_from` / `valid_until` | `DateField` | Période de validité (mandat temporaire). | Non | — | INT: L/M \| PROP: L \| FOURN: — |
| `is_active` | `BooleanField` | Statut actif de l'habilitation. | Oui | — | INT: L/M \| PROP: L \| FOURN: — |
