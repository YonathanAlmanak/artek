# ARTEC — Audit de réconciliation du plan de développement et de l'application actuelle

> **Nature du document :** Audit strictement READ-ONLY (aucune modification de code, aucune migration créée ou appliquée, aucune écriture en base de données, aucune donnée du dossier pilote touchée).  
> **Date de l'audit :** 2026-12-02  
> **État du dépôt inspecté :** branche `main` sur le commit `aa9e69a` (Cycle `3.3A` clôturé et migré en local) + lanceurs Windows en un clic présents dans l'arbre de travail (`Demarrer-ARTEC.bat`, `Arreter-ARTEC.bat`, `scripts/`, `docs/GUIDE-DEMARRAGE-WINDOWS.md`).  
> **Base PostgreSQL locale constatée :** PostgreSQL 16 (`artec_postgres`, `127.0.0.1:5432`, base `artec`), migrations appliquées jusqu'à `timeline.0004_activity_event_types_captures` et `inspections.0005_capture_media_asset`.  
> **Suite de tests automatisés recensée dans le code :** 107 tests (14 `accounts`, 16 `properties`, 4 `timeline`, 73 `inspections`). *Un test backend réussi n'est jamais assimilé dans ce rapport à un parcours utilisateur utilisable.*

---

## 1. Résumé exécutif

L'audit met en évidence un **décalage majeur entre la maturité du moteur backend et ce qui est réellement utilisable dans le navigateur** :

1. **Socle patrimonial utilisable aujourd'hui (`S1` / `S2`)** : les **Phases 0, 1 et 2** sont livrées et utilisables dans le navigateur. Un intendant (ou un propriétaire selon son rôle) peut se connecter, consulter ses propriétés, éditer le **Portrait & Histoire** (Section A), ajouter des **Bâtiments**, **Espaces**, **Composantes** et **Équipements**, configurer le **Profil technique `D01`–`D13`**, consulter la **Chronologie patrimoniale** (`ActivityLog`) et gérer les **Notes internes confidentielles 🔒**. La sécurité serveur RBAC / anti-IDOR est en place et vérifiée.
2. **Moteur d'inspections et de capture terrain très avancé en backend, mais invisible en interface (`S4`)** : les cycles **`3.1`, `3.2A`, `3.2B`, `3.2C`, `3.2D` et `3.3A`** ont livré un cœur métier PostgreSQL extrêmement solide (grille 23 points `C01`–`C23` + 13 modules `D01`–`D13`, visites, observations, workflow `PLANNED → IN_PROGRESS → TO_REVIEW → VALIDATED_SHARED → ARCHIVED`, réouverture contrôlée, snapshots publiés immuables, synchronisation hors-ligne idempotente, captures multimédias, proxy streaming anti-IDOR et triggers PostgreSQL de protection des originaux — **73 tests sur 107**). En revanche, l'application [apps/inspections/](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/models.py) ne possède **aucune vue HTTP (`views.py` absent), aucune route (`urls.py` absent) et aucun template HTML**. **0 % du moteur d'inspection et de BSI n'est aujourd'hui exploitable depuis l'interface web utilisateur** (hors Django Admin technique `/admin/`).
3. **Le message « Dossier initialisé avant la première visite BSI » n'est pas un verrou fonctionnel** : il s'agit uniquement du texte par défaut injecté dans `Property.story_roots` par le jeu d'essai initial (`seed_pilot_data`) et d'un bandeau informatif sur l'accueil lorsque `Property.status == "ONBOARDING"`. Les onglets de l'Écran 2 sont déjà pleinement accessibles avant le BSI ; inversement, l'absence de boutons « Créer une visite » ou « Ajouter une photo » provient uniquement du fait que **l'interface de visite/capture (Écran 3a — Cycle `3.3C`) n'est pas encore développée**, et non d'un blocage par statut ou permission.
4. **Écart structurel vis-à-vis de la vision « One Stop Shop »** : le plan directeur initial ([02-ARCHITECTURE-FONCTIONNELLE.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/02-ARCHITECTURE-FONCTIONNELLE.md), [05-PARCOURS-UTILISATEURS.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/05-PARCOURS-UTILISATEURS.md)) avait **volontairement exclu** d'ARTEC toute la chaîne commerciale et financière (prospection, CRM, soumissions, estimations détaillées, contrats/signatures, facturation, paiements, comptabilité) au profit de **Twenty CRM**. Ces briques relèvent aujourd'hui du statut **`S7` (Non documentée)** dans ARTEC et nécessitent une décision d'architecture explicite (fédération outillée vs développement natif) avant toute implémentation.

---

## 2. État réel du produit

### 2.1 Vue d'ensemble des 10 applications Django prévues au plan

Sur les **10 applications Django** prévues dans [02-ARCHITECTURE-FONCTIONNELLE.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/02-ARCHITECTURE-FONCTIONNELLE.md#L94-L112), **5 existent** dans le dépôt et **5 n'ont pas encore été créées** :

| Application (`apps/`) | Phase prévue | Présence dans le dépôt | Modèles / Backend | Routes & UI navigateur | Tests |
|---|---|---|---|---|---|
| `core` | Phase 0 | ✅ Présente | Socle `UUIDModel`, `TimeStampedModel`, enums RBAC & visibilité | Transversal (`base.html`, `403.html`) | Couvert transversalement |
| `accounts` | Phase 1 | ✅ Présente | `User`, `Role`, `PropertyMembership`, RBAC anti-IDOR, révocation, anonymisation Loi 25 | `/`, `/connexion/`, `/deconnexion/`, `/properties/<uuid>/participants/` (stub lecture seule) | 14 |
| `properties` | Phase 2 | ✅ Présente | `Property`, `Building`, `Space`, `Component`, `Equipment`, catalogue `D01`–`D13` | `/properties/`, Écran 2 complet à 7 onglets HTMX (création inventaire + édition histoire/profil/notes) | 16 |
| `timeline` | Phase 2 | ✅ Présente | `ActivityLog` append-only + trigger PostgreSQL + filtrage RBAC | Onglet `Chronologie` intégré dans Écran 2 | 4 |
| `inspections` | Phase 3 | ✅ Présente | **9 modèles** (`InspectionTemplate`, `InspectionPoint`, `Visit`, `Observation`, `VisitStatusTransition`, `VisitPublishedSnapshot`, `SyncOperationReceipt`, `Capture`, `MediaAsset`) + triggers PG + proxy streaming | **Aucune vue, aucune route, aucun template** (Admin Django technique seulement) | 73 |
| `operations` | Phase 4 | ❌ Absente | Aucun | Aucun (placeholder texte fournisseur dans `home.html`) | 0 |
| `participants` | Phase 5 | ❌ Absente | Aucun (`PropertyMembership` utilisé en lecture seule) | Stub minimal `accounts/participants_stub.html` | 0 |
| `documents` | Phase 5 | ❌ Absente | Aucun *(hors médias terrain déplacés dans `inspections` en `3.3A`)* | Aucun | 0 |
| `integrations` | Phases 5–6 | ❌ Absente | Aucun (`MediaStorageBackend` local abstrait dans `inspections/media_storage.py`) | Aucun | 0 |
| `dashboard` | Phase 6 | ❌ Absente | Aucun | Accueil socle minimal dans `accounts/views.py` (`home_view`) | 0 |

### 2.2 Représentation synthétique de la progression globale du produit

La progression réelle doit se lire selon **deux axes distincts** (Backend/Modèles vs Expérience Utilisateur livrée) et selon deux horizons (MVP documenté vs Vision One Stop Shop) :

```text
PROGRESSION PAR PHASE DU PLAN DIRECTEUR (Backend vs Interface Utilisateur)
================================================================================
Phase 0 — Socle Django, PG16, Tailwind/HTMX     Backend [██████████] 100% | UI [██████████] 100%  (S1)
Phase 1 — Utilisateurs, RBAC, Anti-IDOR, Loi 25 Backend [██████████] 100% | UI [██████░░░░]  60%  (S1/S2)
Phase 2 — Dossier Propriété (Écran 2) & Timeline Backend [█████████░]  95% | UI [███████░░░]  75%  (S1/S2)
Phase 3 — Inspections, BSI & Capture (3.1→3.3F) Backend [███████░░░]  70% | UI [░░░░░░░░░░]   0%  (S4/S5)
  ├─ 3.1 à 3.2D (Grille, Visite, Workflow, Sync) Backend [██████████] 100% | UI [░░░░░░░░░░]   0%  (S4)
  ├─ 3.3A (Capture, MediaAsset, Triggers, Proxy) Backend [██████████] 100% | UI [░░░░░░░░░░]   0%  (S4)
  ├─ 3.3B (Upload résumable 3 phases & Synchro)  Backend [░░░░░░░░░░]   0% | UI [░░░░░░░░░░]   0%  (S5)
  ├─ 3.3C (Écran 3a Mobile-First + Hors-ligne)   Backend [░░░░░░░░░░]   0% | UI [░░░░░░░░░░]   0%  (S5)
  └─ 3.3D→3.3F (STT, Alma, Dérivés, Nextcloud)   Backend [░░░░░░░░░░]   0% | UI [░░░░░░░░░░]   0%  (S5)
Phase 4 — Opérations, Travaux & Fournisseurs    Backend [░░░░░░░░░░]   0% | UI [░░░░░░░░░░]   0%  (S5/S3)
Phase 5 — Documents, Participants & Nextcloud   Backend [█░░░░░░░░░]  10% | UI [█░░░░░░░░░]  10%  (S5/S2)
Phase 6 — Tableaux de bord, Twenty & Prod       Backend [█░░░░░░░░░]  10% | UI [██░░░░░░░░]  20%  (S5/S2)
--------------------------------------------------------------------------------
Volet Commercial One Stop Shop (CRM→Facturation) Backend [░░░░░░░░░░]   0% | UI [░░░░░░░░░░]   0%  (S7)
================================================================================
ESTIMATION GLOBALE PONDÉRÉE :
• Périmètre MVP documenté (Phases 0→6) : ~48 % en Backend / ~28 % en Parcours Utilisateur utilisable
• Périmètre Vision One Stop Shop (11 étapes) : ~30 % en Backend / ~18 % en Parcours Utilisateur utilisable
```

| Indicateur consolidé | Valeur mesurée |
|---|---|
| Applications Django créées / prévues au plan | **5 / 10** |
| Écrans fondamentaux utilisables (sur 5 écrans MVP) | **1 complet partiel** (Écran 2), **2 ébauches minimales** (Accueil / Écran 1, Stub Participants / Écran 4), **2 absents** (Écrans 3a/3b, Écran 5) |
| Routes HTTP utilisateur montées dans [config/urls.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/config/urls.py) | **14 routes** (`4` dans `accounts`, `10` dans `properties`, **`0` dans `inspections`**) + `/admin/` |
| Modèles Django persistés en PostgreSQL | **18 modèles** (`3` `accounts`, `5` `properties`, `1` `timeline`, `9` `inspections`) |
| Services métier sans interface utilisateur exposée (`S4`) | Toute l'app `inspections` (`services.py`, `sync.py`, `capture_services.py`, `media_policies.py`) + `archive_building`, `replace_equipment`, `revoke_membership`, `revoke_contractor_access`, `anonymize_user` |
| Tests automatisés recensés | **107 tests** (dont 73 couvrent uniquement le backend `inspections` sans couche HTTP/UI) |

---

## 3. Inventaire fonctionnel exhaustif

> **Légende des statuts obligatoires :**  
> **S1** Fonctionnelle et vérifiée · **S2** Partiellement fonctionnelle · **S3** Interface seulement · **S4** Structure technique préparatoire · **S5** Prévue au plan, non développée · **S6** Conditionnelle · **S7** Non documentée

---

### A. Espace Intendant

#### A.1 Authentification, session et déconnexion
- **Statut :** **`S1` — Fonctionnelle et vérifiée**
- **Fichiers & chemins :** [apps/accounts/views.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/accounts/views.py#L18-L25), [apps/accounts/forms.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/accounts/forms.py), [apps/accounts/urls.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/accounts/urls.py#L14-L15), [templates/accounts/login.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/accounts/login.html), [templates/base.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/base.html#L33-L38)
- **Modèles Django :** `User` ([apps/accounts/models.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/accounts/models.py#L47)) — authentification par courriel (`USERNAME_FIELD = "email"`).
- **Vues & services :** `ArtecLoginView`, `ArtecLogoutView` (POST CSRF).
- **Routes :** `/connexion/` (`accounts:login`), `/deconnexion/` (`accounts:logout`).
- **Tests existants :** Couvert par les connexions HTTP dans [test_permissions_anti_idor.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/accounts/tests/test_permissions_anti_idor.py) (8 tests) et [test_property_screen_htmx.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/tests/test_property_screen_htmx.py) (4 tests).
- **Conditions d'accès :** Utilisateur `is_active=True` non anonymisé.
- **Limites connues :** Pas de parcours UI de réinitialisation de mot de passe, ni d'activation par courriel d'invitation (prévu au Parcours 1 étape 3), ni de MFA.

#### A.2 Tableau de bord Intendant (Écran 1)
- **Statut :** **`S2` — Partiellement fonctionnelle** *(accueil socle livré ; tableau de bord de pilotage prévu en Phase 6 non développé)*
- **Fichiers & chemins :** [apps/accounts/views.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/accounts/views.py#L28-L45), [templates/accounts/home.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/accounts/home.html#L1-L68)
- **Modèles Django :** `Property`, `PropertyMembership`.
- **Vues & services :** `home_view` s'appuyant sur `property_queryset_for_user` et `active_memberships_queryset` ([apps/accounts/policies.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/accounts/policies.py#L44-L54)).
- **Routes :** `/` (`accounts:home`).
- **Tests existants :** Vérifié pour le filtrage des propriétés par rôle dans [test_permissions_anti_idor.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/accounts/tests/test_permissions_anti_idor.py).
- **Conditions d'accès :** `@login_required`. Adaptation visuelle selon `global_role` (`STEWARD`/`ARTEFACT_ADMIN`, `OWNER`, `CONTRACTOR`).
- **Limites connues :** Aucun KPI (propriétés actives, alertes sécurité `SAFETY`, visites `TO_REVIEW`, interventions ouvertes, échéances préventives), aucune barre de filtres, aucun flux d'activité multi-propriétés, aucun bouton `+ Nouvelle visite` ou `+ Nouvelle propriété`. Pour le profil `CONTRACTOR`, l'encart « Mes missions assignées » ([home.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/accounts/home.html#L30-L36)) est **`S3` (Interface seulement)** et affiche explicitement que le module Opérations est prévu en Phase 4.

#### A.3 Liste des propriétés accessibles
- **Statut :** **`S1` — Fonctionnelle et vérifiée** *(lecture/navigation opérationnelle ; pas de création/recherche/filtre UI)*
- **Fichiers & chemins :** [apps/properties/views.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/views.py#L178-L184), [templates/properties/list.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/list.html)
- **Modèles Django :** `Property`, `PropertyMembership`.
- **Vues & services :** `property_list_view` → `property_queryset_for_user(request.user)`.
- **Routes :** `/properties/` (`properties:list`).
- **Tests existants :** [test_permissions_anti_idor.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/accounts/tests/test_permissions_anti_idor.py) (inclut blocage HTTP 403 du `CONTRACTOR` et cloisonnement inter-propriétés).
- **Conditions d'accès :** `@login_required`, `CONTRACTOR` bloqué (`PermissionDenied` → HTTP 403). Filtrage strict aux propriétés avec `PropertyMembership` actif (sauf `ARTEFACT_ADMIN` / `superuser`).
- **Limites connues :** Pas de bouton/formulaire UI pour créer une nouvelle `Property` (actuellement faisable uniquement via `/admin/` ou commande `seed_pilot_data`), pas de recherche textuelle ni filtre par statut/santé.

#### A.4 Accès aux dossiers patrimoniaux, navigation et permissions RBAC
- **Statut :** **`S1` — Fonctionnelle et vérifiée** *(sur le périmètre `accounts` + `properties` + `timeline`)*
- **Fichiers & chemins :** [apps/accounts/policies.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/accounts/policies.py#L1-L165), [templates/base.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/base.html#L21-L26), [templates/403.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/403.html)
- **Modèles Django :** `User`, `Role` (5 rôles seedés : `ARTEFACT_ADMIN`, `STEWARD_LEAD`, `STEWARD_SUPPORT`, `OWNER`, `OCCUPANT_READONLY`, `CONTRACTOR`), `PropertyMembership` (avec `valid_from`/`valid_until`).
- **Vues & services :** `get_authorized_property_or_403`, `has_property_permission`, `can_view_property`, `can_view_internal_notes`, `can_view_access_instructions`, `can_view_participants_directory`, `property_queryset_for_user`.
- **Routes :** Navigation principale dans [base.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/base.html#L22-L25) : `Accueil` (`/`) et `Propriétés` (`/properties/`, masqué au fournisseur).
- **Tests existants :** 14 tests dans [apps/accounts/tests/](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/accounts/tests/test_permissions_anti_idor.py) + tests HTTP dans [test_property_screen_htmx.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/tests/test_property_screen_htmx.py).
- **Conditions d'accès :** Contrôle serveur systématique anti-IDOR sur chaque vue et endpoint HTMX ; aucun lien mort dans la barre supérieure.
- **Limites connues :** La barre de navigation ne comporte encore aucune entrée pour *Visites*, *Interventions*, *Documents* ni *Participants* globaux (ces modules n'ayant pas encore d'écrans).

---

### B. Dossier Propriété (Écran 2)

#### B.1 Consultation du dossier patrimonial & en-tête de fiche
- **Statut :** **`S2` — Partiellement fonctionnelle** *(consultation complète des 7 onglets livrés, mais édition des métadonnées d'identité de la propriété absente en UI)*
- **Fichiers & chemins :** [apps/properties/views.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/views.py#L187-L214), [templates/properties/detail.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/detail.html#L1-L151)
- **Modèles Django :** `Property` ([apps/properties/models.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/models.py#L33)).
- **Vues & services :** `property_detail_view`, `property_tab_view`.
- **Routes :** `/properties/<uuid:property_id>/` (`properties:detail`), `/properties/<uuid:property_id>/tabs/<str:tab_name>/` (`properties:tab`).
- **Tests existants :** [test_property_screen_htmx.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/tests/test_property_screen_htmx.py) (4 tests HTTP).
- **Conditions d'accès :** `get_authorized_property_or_403(..., allow_contractor=False)`. Aucun verrou lié au statut `ONBOARDING`.
- **Limites connues :** Impossible depuis l'interface web de modifier le nom, l'adresse, la municipalité, l'année de construction, les coordonnées GPS, le `status` (`ONBOARDING`/`ACTIVE`/`SUSPENDED`/`ARCHIVED`), le `health_status`, le `nextcloud_root_path` ou le `twenty_deal_or_account_id` (Django Admin uniquement). Aucun indicateur ni onglet *Visites*, *Interventions* ou *Documents* sur l'en-tête.

#### B.2 Portrait, Histoire, Mémoire humaine et enrichissement (Section A)
- **Statut :** **`S1` — Fonctionnelle et vérifiée** *(également **`S6` Conditionnelle** sur l'étendue des champs éditables selon le rôle)*
- **Fichiers & chemins :** [apps/properties/views.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/views.py#L89-L114), [views.py L217-L245](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/views.py#L217-L245), [apps/properties/services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/services.py#L264-L320), [apps/properties/forms.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/forms.py), [templates/properties/partials/tab_portrait.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/partials/tab_portrait.html)
- **Modèles Django :** `Property` (`story_roots`, `owner_attachment_concerns`, `owner_dreams_projects`, `lifestyle_preferences`, `access_instructions`).
- **Vues & services :** `property_story_update_view` → `update_property_story`. Formulaires distincts `PropertyStoryStewardForm` vs `PropertyStoryOwnerForm`.
- **Routes :** `POST /properties/<uuid:property_id>/story/` (`properties:story-update`).
- **Tests existants :** [test_property_screen_htmx.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/tests/test_property_screen_htmx.py).
- **Conditions d'accès :**
  - Intendant (`PERM_EDIT_PROPERTY`) : lit et modifie les 5 champs (Section A + consignes d'accès).
  - Propriétaire (`RoleCode.OWNER`) : lit les consignes d'accès si `PERM_VIEW_ACCESS_INSTRUCTIONS`, modifie uniquement `story_roots` et `owner_dreams_projects`.
  - Occupant lecture seule (`OCCUPANT_READONLY`) : lecture uniquement (`403` sur POST).
  - Fournisseur (`CONTRACTOR`) : bloqué (`403`).
- **Limites connues :** `update_property_story()` n'enregistre pas d'événement dans `ActivityLog` (pas d'historique des révisions successives du récit). Pas de photo de couverture ou galerie façades dans le portrait.

#### B.3 Bâtiments et espaces
- **Statut :** **`S2` — Partiellement fonctionnelle** *(création et affichage `S1` ; édition et archivage UI absents bien que `archive_building` existe en `S4`)*
- **Fichiers & chemins :** [apps/properties/models.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/models.py#L134-L315), [apps/properties/services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/services.py#L39-L109), [apps/properties/views.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/views.py#L115-L123), [views.py L279-L305](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/views.py#L279-L305), [templates/properties/partials/tab_structures.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/partials/tab_structures.html)
- **Modèles Django :** `Building`, `Space` (contraintes DB et validation inter-propriété strictes).
- **Vues & services :** `building_create_view` → `create_building` (enregistre `BUILDING_ADDED` dans `ActivityLog`), `space_create_view` → `create_space`. Service `archive_building` présent en backend uniquement (**`S4`**).
- **Routes :** `POST /properties/<uuid>/buildings/add/`, `POST /properties/<uuid>/spaces/add/`.
- **Tests existants :** [test_buildings_spaces.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/tests/test_buildings_spaces.py) (6 tests) + [test_property_screen_htmx.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/tests/test_property_screen_htmx.py).
- **Conditions d'accès :** Lecture `can_view_property`, création `PERM_EDIT_PROPERTY`.
- **Limites connues :** Aucune route/vue d'édition d'un `Building` ou `Space` existant, aucune action UI pour appeler `archive_building`. `create_space` ne journalise pas dans `ActivityLog`.

#### B.4 Composantes physiques
- **Statut :** **`S2` — Partiellement fonctionnelle** *(création et affichage `S1` ; modification de l'état/désactivation absente en UI)*
- **Fichiers & chemins :** [apps/properties/models.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/models.py#L339-L420), [apps/properties/services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/services.py#L113-L150), [apps/properties/views.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/views.py#L124-L130), [views.py L308-L320](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/views.py#L308-L320), [templates/properties/partials/tab_components.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/partials/tab_components.html)
- **Modèles Django :** `Component` (catégorie, matériaux, année, durée de vie, `condition_status`, `linked_point_code`).
- **Vues & services :** `component_create_view` → `create_component` (enregistre `COMPONENT_ADDED` dans `ActivityLog`).
- **Routes :** `POST /properties/<uuid>/components/add/`.
- **Tests existants :** [test_components_equipment.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/tests/test_components_equipment.py) (6 tests) + [test_property_screen_htmx.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/tests/test_property_screen_htmx.py).
- **Conditions d'accès :** Lecture `can_view_property`, création `PERM_EDIT_PROPERTY`.
- **Limites connues :** Aucune édition/archivage UI d'une composante existante, pas de vue détail liant les observations ou interventions rattachées.

#### B.5 Équipements techniques
- **Statut :** **`S2` — Partiellement fonctionnelle** *(création et affichage `S1` ; remplacement chaîné `replace_equipment` livré en backend **`S4`** mais absent de l'UI)*
- **Fichiers & chemins :** [apps/properties/models.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/models.py#L445-L550), [apps/properties/services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/services.py#L154-L260), [apps/properties/views.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/views.py#L131-L137), [views.py L323-L335](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/views.py#L323-L335), [templates/properties/partials/tab_equipments.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/partials/tab_equipments.html)
- **Modèles Django :** `Equipment` (marque, modèle, n° série, dates fabrication/installation/garantie, `maintenance_interval_months`, `next_service_due_at`, `operational_status`, `replaced_by`).
- **Vues & services :** `equipment_create_view` → `create_equipment` (`EQUIPMENT_ADDED`). `replace_equipment` (`EQUIPMENT_REPLACED`) existe en backend mais n'a ni vue ni bouton UI.
- **Routes :** `POST /properties/<uuid>/equipments/add/`.
- **Tests existants :** [test_components_equipment.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/tests/test_components_equipment.py) (couvre création + `replace_equipment` en backend) + [test_property_screen_htmx.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/tests/test_property_screen_htmx.py).
- **Conditions d'accès :** Lecture `can_view_property`, création `PERM_EDIT_PROPERTY`.
- **Limites connues :** Pas d'édition UI ni de bouton « Remplacer l'équipement » ; le champ `next_service_due_at` est stocké mais aucun moteur d'alerte ou de génération d'entretien préventif n'existe encore (Phase 4).

#### B.6 Profil technique `D01` à `D13` (Section B)
- **Statut :** **`S1` — Fonctionnelle et vérifiée** *(configuration et persistance ; pilotage des points `Dxx` actif en backend `3.1`/`3.2A` mais pas encore visible en UI visite)*
- **Fichiers & chemins :** [apps/properties/catalog.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/catalog.py), [apps/properties/views.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/views.py#L138-L154), [views.py L338-L357](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/views.py#L338-L357), [apps/properties/services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/services.py#L322-L351), [templates/properties/partials/tab_profile.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/partials/tab_profile.html)
- **Modèles Django :** `Property.active_feature_codes` (`JSONField`).
- **Vues & services :** `property_profile_update_view` → `update_property_profile_features` (valide contre `VALID_FEATURE_CODES`, enregistre `PROFILE_UPDATED` dans `ActivityLog`).
- **Routes :** `POST /properties/<uuid>/profile/` (`properties:profile-update`).
- **Tests existants :** [test_property_screen_htmx.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/tests/test_property_screen_htmx.py) + activation dynamique des points vérifiée en backend dans [test_templates_and_points.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/tests/test_templates_and_points.py).
- **Conditions d'accès :** Lecture pour tous les rôles ayant accès à la propriété (onglet libellé « Caractéristiques » côté propriétaire), écriture réservée à `PERM_EDIT_PROPERTY`.
- **Limites connues :** Les 7 modules Vague 2 (`D04`, `D05`, `D06`, `D08`, `D09`, `D11`, `D12`) peuvent déjà être cochés sur le profil, mais leurs `InspectionPoint` correspondants restent à `is_active=False` jusqu'à la Vague 2 Post-MVP.

#### B.7 Chronologie patrimoniale (`ActivityLog`)
- **Statut :** **`S1` — Fonctionnelle et vérifiée** *(lecture filtrée par rôle + journalisation append-only PostgreSQL)*
- **Fichiers & chemins :** [apps/timeline/models.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/timeline/models.py), [apps/timeline/migrations/0002_activitylog_append_only_trigger.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/timeline/migrations/0002_activitylog_append_only_trigger.py), [apps/timeline/policies.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/timeline/policies.py), [apps/timeline/services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/timeline/services.py), [apps/properties/views.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/views.py#L155-L156), [templates/properties/partials/tab_timeline.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/partials/tab_timeline.html)
- **Modèles Django :** `ActivityLog` (append-only protégé par trigger PostgreSQL `BEFORE UPDATE OR DELETE`).
- **Vues & services :** `record_activity`, `activity_queryset_for_user` (filtre strictement les événements `INTERNAL_ONLY` hors vue propriétaire/occupant).
- **Routes :** `GET /properties/<uuid>/tabs/timeline/`.
- **Tests existants :** [test_activity_log.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/timeline/tests/test_activity_log.py) (4 tests), [test_activity_log_integration_32d.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/tests/test_activity_log_integration_32d.py) (10 tests), [test_capture_media_33a.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/tests/test_capture_media_33a.py).
- **Conditions d'accès :** `can_view_property` + cloisonnement `VisibilityLevel` côté serveur.
- **Limites connues :** Affichage plafonné aux 50 derniers événements (`[:50]`) sans pagination ni filtres par type d'événement ou date ; pas de liens cliquables vers les visites/interventions tant que leurs écrans n'existent pas.

#### B.8 Notes internes confidentielles 🔒
- **Statut :** **`S1` — Fonctionnelle et vérifiée** *(également **`S6` Conditionnelle** aux rôles internes Artefact)*
- **Fichiers & chemins :** [apps/properties/views.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/views.py#L157-L162), [views.py L360-L384](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/views.py#L360-L384), [apps/properties/services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/services.py#L341-L351), [templates/properties/partials/internal_notes.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/partials/internal_notes.html)
- **Modèles Django :** `Property.internal_notes`.
- **Vues & services :** `property_internal_notes_partial` → `update_property_internal_notes`.
- **Routes :** `GET/POST /properties/<uuid>/internal-notes/` (`properties:internal-notes`), `GET /properties/<uuid>/tabs/internal_notes/`.
- **Tests existants :** [test_property_screen_htmx.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/tests/test_property_screen_htmx.py) (vérifie le HTTP 403 anti-IDOR pour `OWNER`, `OCCUPANT_READONLY` et `CONTRACTOR`).
- **Conditions d'accès :** `can_view_internal_notes` (strictement `ARTEFACT_ADMIN`, `STEWARD_LEAD`, `STEWARD_SUPPORT` avec `PERM_VIEW_INTERNAL_NOTES`).
- **Limites connues :** Aucune historique/versioning des éditions de `internal_notes`.

#### B.9 Gestion des accès et annuaire Participants (Écran 4)
- **Statut :** **`S2` — Partiellement fonctionnelle** *(consultation lecture seule des `PropertyMembership` actifs ; services de révocation/anonymisation en **`S4`** ; modèle `Participant` et gestion UI en **`S5`**)*
- **Fichiers & chemins :** [apps/accounts/views.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/accounts/views.py#L48-L71), [apps/accounts/services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/accounts/services.py#L1-L199), [templates/accounts/participants_stub.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/accounts/participants_stub.html)
- **Modèles Django :** `PropertyMembership`, `Role`, `User` *(modèle `Participant` dédié absent, prévu en Phase 5)*.
- **Vues & services :** `participants_directory_stub` (lecture seule). Services backend sans UI (`S4`) : `revoke_membership`, `revoke_contractor_access`, `anonymize_user`.
- **Routes :** `GET /properties/<uuid:property_id>/participants/` (`accounts:participants-directory`).
- **Tests existants :** [test_models_and_services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/accounts/tests/test_models_and_services.py) (6 tests), [test_permissions_anti_idor.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/accounts/tests/test_permissions_anti_idor.py) (8 tests, dont 403 fournisseur).
- **Conditions d'accès :** `can_view_participants_directory` (`CONTRACTOR` bloqué 403).
- **Limites connues :** Aucun formulaire UI pour inviter/ajouter un utilisateur, modifier un rôle ou révoquer un accès (tout passe par `/admin/`). Aucune liaison `twenty_contact_id` ni gestion des intervenants sans compte portail (notaire, assureur, entrepreneur référencé).

---

### C. Inspections et BSI (`apps/inspections`)

> **Constat transversal critique :** L'intégralité des 8 capacités ci-dessous dispose d'un **moteur backend PostgreSQL audité et testé (73 tests)** mais **d'aucune vue HTTP, route ou template utilisateur** (`apps/inspections/views.py` et `urls.py` n'existent pas). Toutes sont donc classées **`S4` (Structure technique préparatoire)** — et **`S6` (Conditionnelle)** pour les règles de visibilité/verrouillage — tant que le Cycle `3.3C` n'est pas livré.

#### C.1 Création d'une visite & Initialisation du BSI
- **Statut :** **`S4` — Structure technique préparatoire**
- **Fichiers & chemins :** [apps/inspections/models.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/models.py#L158-L332), [apps/inspections/services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/services.py), [apps/inspections/admin.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/admin.py#L52-L58)
- **Modèles Django :** `Visit` (`visit_type` : `BSI`, `REGULAR_MAINTENANCE`, `SEASONAL_WINTERIZING`, `EMERGENCY`, `FOLLOW_UP` ; `status` : `PLANNED`, `IN_PROGRESS`, `TO_REVIEW`, `VALIDATED_SHARED`, `ARCHIVED` ; `client_sync_id`, `revision`, `completeness_snapshot`).
- **Vues & services :** **Aucune vue utilisateur.** Services backend : `create_visit`, `start_visit`, `update_visit_fields`.
- **Routes :** Aucune route applicative (`/admin/inspections/visit/` technique uniquement).
- **Tests existants :** [test_visit_observation_32a.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/tests/test_visit_observation_32a.py) (10 tests backend), [test_visit_sync_32c.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/tests/test_visit_sync_32c.py) (14 tests backend), [test_activity_log_integration_32d.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/tests/test_activity_log_integration_32d.py) (10 tests backend).
- **Conditions d'accès :** `PERM_CONDUCT_VISIT` (détenu par `ARTEFACT_ADMIN`, `STEWARD_LEAD`, `STEWARD_SUPPORT`).
- **Limites connues :** Impossible pour un intendant de créer ou démarrer un BSI depuis l'interface web. De plus, la création ou validation d'un BSI ne modifie pas encore `Property.status` (`ONBOARDING` → `ACTIVE`).

#### C.2 Gestion des points d'inspection (`C01`–`C23` et `D01`–`D13`)
- **Statut :** **`S4` — Structure technique préparatoire** *(catalogue seedé en PostgreSQL : 36 points présents en base ; aucune interface de saisie)*
- **Fichiers & chemins :** [apps/inspections/models.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/models.py#L66-L156), [apps/inspections/management/commands/seed_artec_template.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/management/commands/seed_artec_template.py), [apps/inspections/services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/services.py) (`get_applicable_points_for_property`, `compute_visit_completeness`).
- **Modèles Django :** `InspectionTemplate`, `InspectionPoint` (23 `CORE` actifs + 6 `MODULE` `MVP_WAVE_1` actifs + 7 `MODULE` `WAVE_2_PLANNED` inactifs).
- **Vues & services :** Aucune vue utilisateur ; gestion technique via Django Admin (`InspectionTemplateAdmin`, `InspectionPointAdmin`).
- **Routes :** Aucune route applicative.
- **Tests existants :** [test_templates_and_points.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/tests/test_templates_and_points.py) (4 tests backend).
- **Conditions d'accès :** Activation dynamique des points `MODULE` pilotée par `Property.active_feature_codes` et `is_active=True`.
- **Limites connues :** Aucune grille mobile-first permettant de parcourir `C01`–`C23` + `Dxx` ni d'afficher la comparaison avec la visite précédente.

#### C.3 Observations terrain (grille & ponctuelles)
- **Statut :** **`S4` — Structure technique préparatoire**
- **Fichiers & chemins :** [apps/inspections/models.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/models.py#L334-L559), [apps/inspections/services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/services.py), [apps/inspections/sync.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/sync.py)
- **Modèles Django :** `Observation` (`severity` : `OK`, `WATCH`, `DEFECT`, `SAFETY`, `NOT_INSPECTED` ; `visibility`, `is_blocking_safety`, `client_sync_id`, `revision`, rattachements `building`/`space`/`component`/`equipment`/`inspection_point`), `SyncOperationReceipt`.
- **Vues & services :** Aucune vue utilisateur. Services backend : `record_observation`, `update_observation`, `sync_visit_payload` / `sync_observation_payload` (idempotence + verrou optimiste + `CLOCK_SKEW`).
- **Routes :** Aucune route applicative.
- **Tests existants :** [test_visit_observation_32a.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/tests/test_visit_observation_32a.py) (10 tests), [test_visit_sync_32c.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/tests/test_visit_sync_32c.py) (14 tests).
- **Conditions d'accès :** `PERM_CONDUCT_VISIT`. Mutation interdite lorsque la visite est `VALIDATED_SHARED` ou `ARCHIVED` (**`S6`**).
- **Limites connues :** Pas d'interface de saisie rapide (`RAS`/`Indice`/`Défectuosité`/`Sécurité`) ni de création d'intervention depuis une observation `DEFECT`/`SAFETY` (Phase 4).

#### C.4 Ajout de photos et documents liés aux visites
- **Statut :** **`S4` — Structure technique préparatoire** *(pour photos/audio/vidéo via `Capture` & `MediaAsset` en `3.3A`)* / **`S5` — Prévue au plan, non développée** *(pour l'upload résumable `3.3B`, l'UI de capture `3.3C` et le modèle `Document` PDF/plans/factures en Phase 5)*
- **Fichiers & chemins :** [apps/inspections/models.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/models.py#L884-L1330), [apps/inspections/capture_services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/capture_services.py), [apps/inspections/media_policies.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/media_policies.py), [apps/inspections/media_storage.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/media_storage.py), [apps/inspections/migrations/0005_capture_media_asset.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/migrations/0005_capture_media_asset.py)
- **Modèles Django :** `Capture`, `MediaAsset` (protégés par 3 triggers PostgreSQL `BEFORE UPDATE`, `BEFORE DELETE`, `BEFORE TRUNCATE`). Modèle `Document` non créé (`S5`).
- **Vues & services :** Aucune route HTTP montée. Services backend livrés : `create_capture`, `update_capture`, `register_media_asset`, `verify_media_asset_upload`, `delete_media_asset`, `build_authorized_media_streaming_response` (support HTTP `Range` + `X-Content-Type-Options: nosniff`).
- **Routes :** Aucune route applicative.
- **Tests existants :** [test_capture_media_33a.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/tests/test_capture_media_33a.py) (22 tests backend + PostgreSQL direct).
- **Conditions d'accès :** Création `PERM_CONDUCT_VISIT` ; suppression contrôlée `PERM_VALIDATE_VISIT` + hors snapshot publié + après `retention_until` (`S6`).
- **Limites connues :** Aucun endpoint HTTP d'upload binaire résumable (`3.3B`), aucun écran de capture (`3.3C`), stockage local de staging uniquement (connecteur Nextcloud WebDAV reporté à `3.3F` / Phase 5), aucun modèle `Document` pour plans/contrats/factures/PDF.

#### C.5 Validation, publication au propriétaire, historique et réouverture contrôlée
- **Statut :** **`S4` — Structure technique préparatoire** + **`S6` — Conditionnelle** *(workflow et snapshots complets en backend ; zéro écran de relecture ni vue rapport propriétaire)*
- **Fichiers & chemins :** [apps/inspections/services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/services.py#L580-L890), [apps/inspections/policies.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/policies.py), [apps/inspections/media_policies.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/media_policies.py), [apps/inspections/migrations/0003_visit_workflow_transitions.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/migrations/0003_visit_workflow_transitions.py)
- **Modèles Django :** `Visit`, `VisitStatusTransition` (append-only PG), `VisitPublishedSnapshot` (append-only PG incluant `observations_payload` et `visit_payload["media_assets_payload"]`).
- **Vues & services :** Aucune vue utilisateur. Services backend : `submit_visit_for_review`, `return_visit_to_progress`, `validate_and_publish_visit`, `reopen_visit_for_correction`, `archive_visit`, `get_authorized_visit_detail_payload`, `list_authorized_visit_media_items`.
- **Routes :** Aucune route applicative.
- **Tests existants :** [test_visit_workflow_32b.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/tests/test_visit_workflow_32b.py) (13 tests), [test_activity_log_integration_32d.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/tests/test_activity_log_integration_32d.py) (10 tests), [test_capture_media_33a.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/tests/test_capture_media_33a.py) (22 tests).
- **Conditions d'accès (`S6`) :**
  - Validation, réouverture (avec motif obligatoire) et archivage : `PERM_VALIDATE_VISIT` (`STEWARD_LEAD` / `ARTEFACT_ADMIN` uniquement ; interdit au `STEWARD_SUPPORT`).
  - Lecture propriétaire/occupant : strictement restreinte au dernier `VisitPublishedSnapshot` (isolation complète des brouillons `IN_PROGRESS` / `TO_REVIEW` et de toute note interne).
- **Limites connues :** Pas d'interface de revue `TO_REVIEW`, pas d'écran Rapport Propriétaire (`3.3C`), pas de génération PDF WeasyPrint (Phase 5/6), pas de notification courriel au propriétaire, et **aucune transition automatique de `Property.status` vers `ACTIVE` lors de la validation du BSI** ([services.py L675-L776](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/services.py#L675-L776)).

---

### D. Capture terrain (`3.3A` → `3.3F`)

| Fonctionnalité | Statut | Preuves & état réel | Limites / Cycle prévu |
|---|---|---|---|
| **Photo** (`PHOTO`, rafale `PHOTO_BURST`) | **`S4`** | Modèles `Capture` (`CaptureKind.PHOTO`, `PHOTO_BURST`) & `MediaAsset` (`MediaKind.PHOTO`), services dans [capture_services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/capture_services.py), stockage local [media_storage.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/media_storage.py), 22 tests dans [test_capture_media_33a.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/tests/test_capture_media_33a.py). **0 route / 0 UI.** | Upload résumable en **`3.3B`**, capture mobile-first + IndexedDB/OPFS en **`3.3C`**, miniatures sans EXIF en **`3.3F`**. |
| **Audio** (`AUDIO`) | **`S4`** | Supporté dans `CaptureKind.AUDIO` et `MediaKind.AUDIO` (`duration_ms`, proxy `Range` 206 prêt dans [media_policies.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/media_policies.py)). **0 route / 0 UI.** | Upload chunké **`3.3B`**, enregistrement `MediaRecorder` en **`3.3C`**. |
| **Vidéo** (`VIDEO`) | **`S4`** | Supporté dans `CaptureKind.VIDEO` et `MediaKind.VIDEO` (`duration_ms`, `width`/`height`, streaming `Range` 206 testé en backend). **0 route / 0 UI.** | Upload chunké résumable **`3.3B`**, capture mobile **`3.3C`**, posters `ffmpeg` en **`3.3F`**. |
| **Texte rapide** (`TEXT`) | **`S4`** | Supporté dans `CaptureKind.TEXT` (`raw_text` sur `Capture` dans [models.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/models.py#L912)). **0 route / 0 UI.** | Saisie fluide en **`3.3C`**. |
| **Association des médias aux observations / captures libres (`OPEN`)** | **`S4`** | `Capture` porte les liens optionnels `visit`, `observation`, `inspection_point`, `building`, `space`, `component`, `equipment` + statuts `OPEN`/`LINKED`/`ARCHIVED` ; `update_capture` permet le triage ultérieur ; `VisitPublishedSnapshot` fige les médias publiés. **0 UI.** | Interface de capture contextuelle et triage en **`3.3C`**. |
| **Gestion des pièces jointes & archivage documentaire (`Document`)** | **`S5`** | Documentée dans [03-DICTIONNAIRE-DONNEES.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/03-DICTIONNAIRE-DONNEES.md#L317) et [07-ROADMAP-MVP.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/07-ROADMAP-MVP.md#L64-L69). Aucun modèle `Document`, aucune app `documents`, aucun proxy WebDAV Nextcloud réel. | Prévue en **Phase 5** (connecteur Nextcloud WebDAV en **`3.3F`** / Phase 5). |
| **Transcription audio/vidéo (STT)** | **`S5`** | Spécifiée dans [ARTEC_Analyse_Cycle_3.3_Capture_Multimedia.md](file:///C:/Users/jonat/.gemini/antigravity/brain/204a9a33-99b4-421f-9166-2f3a71529e01/ARTEC_Analyse_Cycle_3.3_Capture_Multimedia.md) (`Transcription`, `TranscriptionProvider`, `raw_transcript` immuable + `reviewed_transcript`). Aucun code. | Prévue en **Cycle `3.3D`**. Choix du fournisseur STT conforme Loi 25 encore à trancher. |
| **Assistance copilote Alma** | **`S5`** | Spécifiée dans [ARTEC_Analyse_Cycle_3.3_Capture_Multimedia.md](file:///C:/Users/jonat/.gemini/antigravity/brain/204a9a33-99b4-421f-9166-2f3a71529e01/ARTEC_Analyse_Cycle_3.3_Capture_Multimedia.md) (`AlmaSuggestion`, `CompletenessAlert`, modes `SILENT`/`REVIEW` puis `CONVERSATIONAL`/`PROACTIVE`, 6 invariants anti-mutation autonome). Aucun code. | Socle `Silent`/`Review` en **Cycle `3.3E`** ; modes actifs en **Cycle `3.3F`**. Choix LLM souverain à trancher. |

---

### E. Modules commerciaux et opérationnels

| Fonctionnalité | Statut | Situation dans les documents & le code | Preuves |
|---|---|---|---|
| **Prospects et CRM** | **`S7`** *(exclu vers Twenty CRM)* | Explicitement **hors ARTEC** dans [02-ARCHITECTURE-FONCTIONNELLE.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/02-ARCHITECTURE-FONCTIONNELLE.md#L58) et [05-PARCOURS-UTILISATEURS.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/05-PARCOURS-UTILISATEURS.md#L14-L16). Seul un champ `Property.twenty_deal_or_account_id` existe (`CharField(100)`, non éditable en UI). Connecteur léger Twenty prévu en Phase 6 (`S5`). | [apps/properties/models.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/models.py#L33) |
| **Clients et relations** | **`S7`** *(exclu vers Twenty CRM)* / **`S5`** *(annuaire `Participant`)* | Relation commerciale et coordonnées PII déléguées à Twenty CRM. Côté ARTEC, le modèle `Participant` (avec `twenty_contact_id`) est prévu en Phase 5 (`S5`) ; seul `PropertyMembership` en lecture seule existe (`S2`). | [03-DICTIONNAIRE-DONNEES.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/03-DICTIONNAIRE-DONNEES.md#L295-L315) |
| **Soumissions** | **`S7`** | Aucune spécification ni entité `Quote`/`Proposal` dans ARTEC. Mentionné dans [02-ARCHITECTURE-FONCTIONNELLE.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/02-ARCHITECTURE-FONCTIONNELLE.md#L58) comme restant dans Twenty CRM (« devis restent dans Twenty »). | Aucun modèle, aucun doc de spécs ARTEC. |
| **Estimations** | **`S7`** *(module)* / **`S5`** *(champ simple)* | Aucun module de chiffrage/lignes d'estimation. Seuls deux champs scalaires `Intervention.estimated_cost` et `Project.budget_estimated` sont prévus en Phase 4 ([03-DICTIONNAIRE-DONNEES.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/03-DICTIONNAIRE-DONNEES.md#L240-L293)). | Non développé (Phase 4). |
| **Contrats** | **`S7`** *(gestion contractuelle)* / **`S5`** *(stockage PDF)* | Aucune gestion de cycle de vie de contrat ni génération d'entente. Seul l'archivage d'un PDF signé (`Document(doc_type=CONTRACT)`) est prévu en Phase 5. | [03-DICTIONNAIRE-DONNEES.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/03-DICTIONNAIRE-DONNEES.md#L317) |
| **Signatures électroniques** | **`S7`** | Jamais spécifié dans aucun document ARTEC. | Aucun document, aucun code. |
| **Facturation** | **`S7`** *(émission)* / **`S5`** *(archivage PDF)* | Explicitement hors périmètre (adresses de facturation dans Twenty, [02-ARCHITECTURE-FONCTIONNELLE.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/02-ARCHITECTURE-FONCTIONNELLE.md#L129)). ARTEC prévoit seulement le drapeau `PropertyMembership.can_view_financials` (existant en modèle) et l'archivage PDF `Document(doc_type=INVOICE)` en Phase 5. | [apps/accounts/models.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/accounts/models.py#L124) |
| **Paiements** | **`S7`** | Aucun paiement en ligne, encaissement ou suivi de statut payé/impayé n'est documenté dans ARTEC. | Aucun document, aucun code. |
| **Dépenses** | **`S7`** *(suivi comptable)* / **`S5`** *(coût réel par travaux)* | Seul `Intervention.actual_cost` est prévu en Phase 4 ; aucun suivi de dépenses d'exploitation, reçus fournisseurs structurés ou refacturation. | [03-DICTIONNAIRE-DONNEES.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/03-DICTIONNAIRE-DONNEES.md#L240) |
| **Comptabilité** | **`S7`** | Aucune spécification comptable (grand livre, taxes TPS/TVQ, export comptable QuickBooks/Xero/Acomba). | Aucun document, aucun code. |
| **Gestion des travaux (`Intervention`, `Project`)** | **`S5`** | Complètement documentée ([03-DICTIONNAIRE-DONNEES.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/03-DICTIONNAIRE-DONNEES.md#L240-L293), [07-ROADMAP-MVP.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/07-ROADMAP-MVP.md#L56-L62)) : `T-XXXX`, liaison `source_observation`, priorités, statuts, `OWNER_REQUEST`, projets multi-interventions. Aucune app `operations` créée. | Prévue en **Phase 4**. |
| **Sous-traitants / Portail Fournisseur** | **`S3`** *(encart accueil)* / **`S5`** *(portail & missions)* | Le rôle `CONTRACTOR`, son cloisonnement strict anti-IDOR (`S1`) et `revoke_contractor_access` (`S4`) existent. Sur `/`, un encart `S3` indique « module Opérations prévu en Phase 4 ». Aucune affectation ni transmission de rapport fournisseur n'existe. | [templates/accounts/home.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/accounts/home.html#L30-L36), **Phase 4**. |
| **Planification des interventions** | **`S5`** | Documentée via `Intervention.due_date`, `scheduled_at`, `assigned_participant` (Phase 4) et échéances sur Écran 1 (Phase 6). Aucun calendrier ni planificateur développé. | **Phases 4 & 6**. |
| **Entretien préventif** | **`S4`** *(champs `Equipment`)* / **`S5`** *(moteur récurrent)* | `Equipment` stocke déjà `maintenance_interval_months` et `next_service_due_at` (saisissables lors de la création sur Écran 2). En revanche, aucun moteur d'échéancier, d'alerte ni de génération d'interventions `PREVENTIVE` n'existe. | [apps/properties/models.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/models.py#L445), **Phases 4 & 6**. |

---

## 4. Matrice de correspondance plan / application

### 4.1 Tableau central exhaustif

| Module | Fonctionnalité | Prévue au plan | État réel | Cycle prévu | Dépendances |
|---|---|---|---|---|---|
| `core` | Modèles UUID/Timestamps, enums RBAC/Visibilité, design system Tailwind + HTMX | Oui (Phase 0) | **`S1`** | Phase 0 (livré) | PostgreSQL 16 |
| `accounts` | Authentification / déconnexion email, rôles & `PropertyMembership` | Oui (Phase 1) | **`S1`** | Phase 1 (livré) | `core` |
| `accounts` | Politiques RBAC serveur & anti-IDOR | Oui (Phase 1) | **`S1`** | Phase 1 (livré) | `accounts`, `properties` |
| `accounts` | Révocation accès fournisseur & anonymisation Loi 25 non destructive | Oui (Phase 1) | **`S4`** | Phase 1 (backend livré ; UI Phase 5) | `accounts`, futur `participants` |
| `accounts` | Invitation / activation compte propriétaire par lien courriel | Oui (Parcours 1) | **`S5`** | Non découpé explicitement (Phase 5/6) | SMTP / service courriel |
| `properties` | Liste des propriétés accessibles | Oui (Phase 2) | **`S1`** | Phase 2 (livré) | `accounts` |
| `properties` | Création / édition métadonnées `Property` (adresse, statut, santé, Twenty ID) | Oui (Phase 2) | **`S4`** *(Admin seul)* | Phase 2 (incomplet en UI) | `accounts` |
| `properties` | Écran 2 — Portrait & Histoire (Section A) + consignes d'accès | Oui (Phase 2) | **`S1` / `S6`** | Phase 2 (livré) | `accounts`, `properties` |
| `properties` | Écran 2 — Ajout Bâtiments, Espaces, Composantes, Équipements | Oui (Phase 2) | **`S1`** | Phase 2 (livré) | `properties`, `timeline` |
| `properties` | Écran 2 — Édition inventaire, `archive_building`, `replace_equipment` en UI | Oui (Phase 2) | **`S4`** *(services sans UI)* | Phase 2 (incomplet en UI) | `properties` |
| `properties` | Écran 2 — Profil technique `D01`–`D13` (Section B) | Oui (Phase 2) | **`S1`** | Phase 2 (livré) | `properties`, `timeline` |
| `properties` | Écran 2 — Notes internes Artefact 🔒 (`INTERNAL_ONLY`) | Oui (Phase 2) | **`S1` / `S6`** | Phase 2 (livré) | `accounts`, `properties` |
| `timeline` | `ActivityLog` append-only (trigger PG) + onglet Chronologie filtré par rôle | Oui (Phase 2) | **`S1`** | Phase 2 + `3.2D` + `3.3A` (livré) | `accounts`, `properties` |
| `inspections` | Catalogue `InspectionTemplate` / `InspectionPoint` (23 CORE + 6 MVP + 7 Vague 2) | Oui (Phase 3) | **`S4`** | Cycle `3.1` (backend livré) | `properties` (`active_feature_codes`) |
| `inspections` | Moteur `Visit` & `Observation` + complétude 3 états | Oui (Phase 3) | **`S4`** | Cycle `3.2A` (backend livré) | `3.1`, `properties` |
| `inspections` | Workflow visite, `VisitStatusTransition` & `VisitPublishedSnapshot` immuables | Oui (Phase 3) | **`S4` / `S6`** | Cycle `3.2B` (backend livré) | `3.2A`, triggers PG |
| `inspections` | Synchro hors-ligne idempotente (`SyncOperationReceipt`, `revision`, `CLOCK_SKEW`) | Oui (reclassé 3.2C) | **`S4`** | Cycle `3.2C` (backend livré) | `3.2A`, `3.2B` |
| `inspections` | Intégration atomique `Visit` → `ActivityLog` | Oui (Phase 3) | **`S4`** | Cycle `3.2D` (backend livré) | `3.2B`, `timeline` |
| `inspections` | `Capture` & `MediaAsset`, stockage staging, proxy anti-IDOR, triggers PG originaux | Oui (Spec 3.3) | **`S4` / `S6`** | Cycle `3.3A` (backend livré & migré) | `3.2B`, `3.2D`, `timeline.0004` |
| `inspections` | Upload binaire résumable 3 phases (`MediaUploadSession`) + SHA-256 + synchro média | Oui (Spec 3.3) | **`S5`** | **Cycle `3.3B`** | `3.3A`, `3.2C` |
| `inspections` | **Écran 3a Mobile-First** (création visite/BSI, grille `C01`–`C23`/`Dxx`, capture multi-mode, IndexedDB/OPFS, revue `TO_REVIEW`, rapport propriétaire) | Oui (Phase 3 / Spec 3.3) | **`S5`** | **Cycle `3.3C`** | `3.3A`, `3.3B`, `3.2A`–`3.2D` |
| `inspections` | Transition `Property.status` `ONBOARDING` → `ACTIVE` à la validation du BSI | Oui (Parcours 2) | **`S5`** *(oublié en 3.2B)* | À intégrer en **`3.3C`** (ou micro-correctif) | `3.2B`, `properties` |
| `inspections` | `Transcription` audio/vidéo (STT abstrait + brut immuable + relecture humaine) | Oui (Spec 3.3) | **`S5`** | Cycle `3.3D` | `3.3B`, choix STT Loi 25 |
| `inspections` | `AlmaSuggestion` (`SILENT`/`REVIEW`) + `CompletenessAlert` dynamique | Oui (Spec 3.3) | **`S5`** | Cycle `3.3E` | `3.3D`, choix LLM souverain |
| `inspections` | Alma `CONVERSATIONAL`/`PROACTIVE` + dérivés sans EXIF (`Pillow`/`ffmpeg`) + WebDAV Nextcloud | Oui (Spec 3.3) | **`S5`** | Cycle `3.3F` | `3.3E`, Nextcloud, file jobs PG |
| `operations` | `Intervention` (`T-XXXX`), `Project`, extraction depuis `DEFECT`/`SAFETY` | Oui (Phase 4) | **`S5`** | Phase 4 | `inspections` (`Observation`), `properties` |
| `operations` | Entretien préventif récurrent piloté par `Equipment.next_service_due_at` | Oui (Phase 4) | **`S5`** *(champ `S4`)* | Phase 4 | `properties` (`Equipment`), `operations` |
| `operations` | Demandes propriétaire (`OWNER_REQUEST`) | Oui (Phase 4) | **`S5`** | Phase 4 | `operations`, `accounts` |
| `operations` | Portail Fournisseur (missions assignées, statut, `contractor_report`, vérification) | Oui (Phase 4) | **`S3`** *(encart vide)* | Phase 4 | `operations`, `accounts` |
| `participants` | Modèle `Participant` complet + Écran 4 (gestion accès, rôles, lien `twenty_contact_id`) | Oui (Phase 5) | **`S2`** *(stub `PropertyMembership`)* | Phase 5 | `accounts`, `integrations` (Twenty) |
| `documents` | Modèle `Document` + Écran 5 (Mémoire documentaire) + export PDF WeasyPrint | Oui (Phase 5) | **`S5`** | Phase 5 | `integrations` (Nextcloud), `inspections` |
| `integrations` | Connecteur Nextcloud WebDAV prod + projection Markdown/YAML cloisonnée | Oui (Phases 5–6) | **`S5`** | `3.3F` / Phases 5–6 | Instance Nextcloud + `MediaStorageBackend` |
| `integrations` | Connecteur léger Twenty CRM (`twenty_contact_id` / `twenty_deal_or_account_id`) | Oui (Phase 6) | **`S5`** | Phase 6 | Instance & API Twenty CRM |
| `dashboard` | Écran 1 — Tableau de bord multi-rôles (KPIs, alertes `SAFETY`, échéances, filtres) | Oui (Phase 6) | **`S2`** *(accueil socle)* | Phase 6 | `inspections`, `operations`, `timeline` |
| Infra / Sécurité | Durcissement prod : Niveau 2 PG (`artec_migrator` ≠ `artec_app`), CSP, sauvegardes auto | Oui (Phase 6 + 3.3A) | **`S5`** | Phase 6 (avant prod) | Déploiement cible |
| Post-MVP | Activation des 7 modules Vague 2 (`D04`, `D05`, `D06`, `D08`, `D09`, `D11`, `D12`) | Oui (Post-MVP) | **`S4`** *(en base, inactifs)* | Post-MVP Vague 2 | Retour pilote |
| Commercial (OSS) | Prospection, CRM natif, Soumissions/Devis, Contrats & Signatures, Facturation, Paiements, Dépenses, Comptabilité | **Non (exclus vers Twenty)** | **`S7`** | **Non planifié** | Décision d'architecture One Stop Shop |

### 4.2 Synthèse par catégorie d'avancement

- **Déjà livrées et utilisables (`S1`) :** Authentification/déconnexion, contrôle RBAC & anti-IDOR, liste propriétés, onglets Écran 2 (Portrait/Histoire, ajout Bâtiment/Espace/Composante/Équipement, profil `D01`–`D13`, Chronologie filtrée, Notes internes 🔒) + lanceurs Windows en un clic hors-cycle.
- **Partiellement livrées (`S2` / `S3` / `S4`) :** Accueil socle (`S2`), Écran 2 sans édition/archivage d'inventaire ni édition de `Property` (`S2`/`S4`), Participants stub en lecture seule (`S2`/`S4`), encart Fournisseur placeholder (`S3`), et **l'intégralité du moteur `inspections` `3.1`→`3.3A` (`S4` — 73 tests backend, 0 UI)**.
- **Prévues au prochain livrable (`3.3B` puis `3.3C`) :** Protocole d'upload binaire résumable 3 phases + `MediaUploadSession` + synchro média (`3.3B`), suivi immédiatement de l'**Écran 3a Mobile-First** rendant enfin utilisables visites, BSI, grille `C01`–`C23`/`Dxx`, capture terrain multi-mode hors-ligne, revue `TO_REVIEW` et rapport propriétaire (`3.3C`).
- **Phases ultérieures (`3.3D`–`3.3F`, Phases 4–6, Post-MVP) :** Transcription STT (`3.3D`), copilote Alma (`3.3E`/`3.3F`), dérivés EXIF-free et Nextcloud WebDAV (`3.3F`), Opérations/Interventions/Fournisseurs (Phase 4), Documents/PDF/Participants complets (Phase 5), Tableaux de bord KPIs/Twenty CRM/Markdown-YAML/Durcissement prod (Phase 6), activation Vague 2 `D04`–`D12` (Post-MVP).
- **Trous dans la roadmap :**
  1. **Trou commercial majeur (`S7`)** : Prospection, Soumissions, Contrats, Signatures, Facturation, Paiements, Dépenses, Comptabilité — absents de la roadmap car délégués à Twenty CRM dans le plan initial.
  2. **Trou UX sur Phase 2** : Création/édition de `Property`, édition/archivage de `Building`/`Component`/`Equipment` et gestion UI des `PropertyMembership` ne sont rattachés explicitement à aucun cycle restant.
  3. **Trou de transition d'état BSI** : le passage `Property.status: ONBOARDING → ACTIVE` promis dans le Parcours 2 n'est implémenté dans aucun service.
  4. **Trou d'onboarding compte** : envoi de lien d'activation sécurisé / réinitialisation de mot de passe promis dans le Parcours 1 étape 3 n'a pas de cycle dédié.

---

## 5. Analyse des dépendances BSI

### 5.1 Origine exacte du libellé « Dossier initialisé avant la première visite BSI »

L'inspection du code démontre que ce message **n'est pas un verrou logiciel ni un mode restreint** :
1. Dans [apps/accounts/services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/accounts/services.py#L242-L256), la fonction `seed_pilot_dossier()` crée le dossier pilote avec :
   - `status = PropertyStatus.ONBOARDING` *(libellé affiché : « Prise en charge (BSI à venir) »)*,
   - `address_line1 = "À confirmer lors de la première visite BSI"`,
   - `story_roots = "Dossier initialisé avant la première visite BSI."`,
   - `internal_notes = "Dossier pilote — Première visite BSI à planifier."`.
2. Dans [templates/accounts/home.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/accounts/home.html#L53-L57), la condition `{% if prop.status == "ONBOARDING" %}` affiche uniquement un encart informatif : *« Prise en charge initialisée — Première visite BSI à réaliser. »*
3. Dans [apps/properties/views.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/views.py#L1-L384), **aucune vue ne teste `prop.status`** : aucun onglet, aucun formulaire et aucune permission de l'Écran 2 n'est bloqué par l'état `ONBOARDING`.

### 5.2 Réponses directes aux 6 vérifications demandées

1. **Quelles fonctionnalités sont accessibles avant le BSI ?**  
   Dans l'application actuelle, **100 % des écrans existants** sont déjà accessibles en statut `ONBOARDING` : connexion, accueil, liste des propriétés, consultation de l'Écran 2, édition du Portrait & Histoire (Intendant : 5 champs ; Propriétaire : `story_roots` et `owner_dreams_projects`), ajout de Bâtiments/Espaces/Composantes/Équipements, activation/désactivation du Profil `D01`–`D13`, lecture de la Chronologie, lecture/édition des Notes internes 🔒 (intendants) et consultation de l'annuaire Participants stub.  
   *(Dans le plan cible [05-PARCOURS-UTILISATEURS.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/05-PARCOURS-UTILISATEURS.md#L24-L27), le propriétaire en `ONBOARDING` devra en plus voir la date planifiée du BSI et pouvoir déposer ses premiers documents existants — Phase 5.)*
2. **Quelles fonctionnalités deviennent accessibles après le BSI ?**  
   - **Dans l'application actuelle :** **aucune fonctionnalité UI supplémentaire ne se débloque automatiquement**, car le moteur de visite n'a pas encore d'interface et `validate_and_publish_visit()` ne change pas `Property.status`.
   - **Dans le backend déjà codé (`inspections`, `S4`) :** dès qu'une visite (BSI ou autre) atteint `VALIDATED_SHARED` (et génère un `VisitPublishedSnapshot`), le propriétaire et l'occupant accèdent en lecture au **rapport de visite figé** (`visit_payload`, `observations_payload`, `media_assets_payload` — uniquement les éléments `OWNER_VISIBLE`/`CONTRACTOR_SHARED`). En parallèle, la visite validée devient **verrouillée en écriture** (réouverture contrôlée requise pour correction).
   - **Dans le plan cible :** la validation du BSI fait passer la propriété en `ACTIVE`, alimente les interventions correctives `T-XXXX` depuis les observations `DEFECT`/`SAFETY` (Phase 4), archive le rapport PDF dans *Mémoire documentaire* (Phase 5) et sert de point de comparaison (`N-1`) pour toutes les visites ultérieures (`3.3C`).
3. **Existe-t-il des permissions ou conditions spécifiques ?**  
   Oui, mais elles reposent sur **les rôles/capacités RBAC et le statut de la `Visit`**, **pas sur `Property.status`** :
   - Créer/saisir une visite, des observations ou des captures : `PERM_CONDUCT_VISIT` (`ARTEFACT_ADMIN`, `STEWARD_LEAD`, `STEWARD_SUPPORT`), uniquement si la visite n'est ni `VALIDATED_SHARED` ni `ARCHIVED`.
   - Valider/publier, rouvrir (motif obligatoire), archiver une visite ou supprimer un média vérifié : `PERM_VALIDATE_VISIT` (`ARTEFACT_ADMIN` et `STEWARD_LEAD` uniquement ; refusé à `STEWARD_SUPPORT`, `OWNER`, `OCCUPANT_READONLY`, `CONTRACTOR`).
   - Lire un rapport ou un média côté propriétaire : visite ayant un `VisitPublishedSnapshot` existant + `media_asset` en `UPLOADED_VERIFIED` présent dans `media_assets_payload` du dernier snapshot.
4. **Les boutons de création de visite sont-ils absents par conception ou simplement non implémentés ?**  
   **Simplement non implémentés.** `STEWARD_LEAD` possède déjà `PERM_CONDUCT_VISIT` et `PERM_VALIDATE_VISIT` dans `seed_default_roles()`, mais [apps/inspections/](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/models.py) n'a pas encore de vues, d'URLs ni de templates (prévus au **Cycle `3.3C`**).
5. **L'ajout de photos est-il réservé au parcours de capture terrain ?**  
   - **Dans le modèle actuel (`3.3A`) :** `Capture` et `MediaAsset` permettent des captures **rattachées à une visite** mais aussi des **captures libres (`visit=None`, `status=OPEN`)** rattachées seulement à une `Property` (ou à un `Building`/`Space`/`Component`/`Equipment`). En pratique, l'interface de capture photo/audio/vidéo est prévue dans le parcours **Capture terrain (`3.3B` + `3.3C`)**.
   - **Pour les pièces documentaires hors terrain** (plans, garanties, factures, contrats, photos d'archives déposées par le propriétaire avant le BSI), le plan directeur prévoit l'entité distincte `Document` et l'Écran 5 (*Mémoire documentaire*) en **Phase 5**.
6. **Existe-t-il un parcours d'initialisation ou d'activation du dossier ?**  
   - **Actuellement :** uniquement en ligne de commande via `manage.py seed_pilot_data` (jeu d'essai) ou manuellement dans `/admin/`. Il n'existe **aucun parcours UI** pour créer une propriété en `ONBOARDING`, inviter le propriétaire, ni faire passer `Property.status` de `ONBOARDING` à `ACTIVE` lors de la validation du BSI.
   - **Dans le plan cible :** Parcours 1 (création `Property` en `ONBOARDING` + `Participant` + `PropertyMembership` + lien Nextcloud/Twenty) puis Parcours 2 étape 6 (validation du BSI → passage `Property.status = ACTIVE`).

### 5.3 Matrice des fonctionnalités conditionnelles au BSI

| Fonctionnalité | Avant BSI (`Property=ONBOARDING`, 0 visite) | Pendant BSI (`Visit=IN_PROGRESS` / `TO_REVIEW`) | Après validation BSI (`Visit=VALIDATED_SHARED`, `Property=ACTIVE`) | État réel dans le code |
|---|---|---|---|---|
| Édition Portrait & Histoire (Section A) | ✅ Intendant (5 champs) & Propriétaire (`story_roots`, `owner_dreams_projects`) | ✅ Identique | ✅ Identique | **`S1`** (non bloqué par BSI) |
| Ajout Bâtiments, Espaces, Composantes, Équipements | ✅ Intendant (`PERM_EDIT_PROPERTY`) | ✅ Identique | ✅ Identique | **`S1`** (non bloqué par BSI) |
| Configuration Profil `D01`–`D13` | ✅ Intendant (prépare les modules `Dxx` du BSI) | ✅ Ajuste les points `MODULE` applicables | ✅ Met à jour les visites futures | **`S1`** (UI) / **`S4`** (liaison visite) |
| Lecture Chronologie & Notes internes 🔒 | ✅ Selon rôle & `VisibilityLevel` | ✅ Événements de visite `INTERNAL_ONLY` visibles intendants seuls | ✅ `VISIT_VALIDATED` visible du propriétaire | **`S1`** (Écran 2) / **`S4`** (événements visite) |
| Création & saisie de la visite BSI + captures terrain | ⏳ Point d'entrée attendu sur Écran 2 / Accueil | ✅ Saisie `C01`–`C23`/`Dxx`, observations, photos/audio/vidéo (`PERM_CONDUCT_VISIT`) | 🔒 Verrouillé en écriture (sauf réouverture contrôlée `PERM_VALIDATE_VISIT`) | **`S4`** (backend) / **`S5`** (UI `3.3C`) |
| Consultation du rapport BSI & photos par le Propriétaire | ❌ Aucun rapport | ❌ Brouillon strictement masqué (`TO_REVIEW` inclus) | ✅ Lecture du `VisitPublishedSnapshot` figé (zéro note interne) | **`S4`** (backend) / **`S5`** (UI `3.3C`) |
| Comparaison point par point avec visite précédente | ❌ Aucune référence antérieure | ❌ Première visite de référence | ✅ Active sur toutes les visites ultérieures | **`S5`** (`3.3C`) |
| Extraction d'interventions `T-XXXX` depuis `DEFECT`/`SAFETY` | ❌ Aucun constat BSI | ⚠️ En revue `TO_REVIEW` (plan Parcours 2) | ✅ Travaux créés, assignés et suivis | **`S5`** (Phase 4) |
| Passage `Property.status` de `ONBOARDING` à `ACTIVE` | `ONBOARDING` | `ONBOARDING` | `ACTIVE` (prévu Parcours 2 étape 6) | **`S5`** (non codé dans `validate_and_publish_visit`) |
| Archivage PDF BSI + dépôt plans pré-BSI (`Document`) | ⏳ Dépôt plans propriétaire prévu Parcours 1 | ⏳ Brouillon non archivé | ✅ Rapport PDF généré et archivé dans Nextcloud | **`S5`** (Phases 5–6) |

---

## 6. État des cycles de développement

### 6.1 Chronologie vérifiée des cycles livrés

| Phase / Cycle | Périmètre réellement livré | Migrations appliquées en local | Tests recensés | Statut final |
|---|---|---|---|---|
| **Phase 0** | Socle Django 5.2, PostgreSQL 16 Docker, Tailwind CSS 4, HTMX 2.0.4, `apps/core` | — | Transversal | ✅ Clôturé (`S1`) |
| **Phase 1** | `accounts` (`User`, `Role`, `PropertyMembership`), RBAC anti-IDOR, révocation, anonymisation Loi 25, login/accueil/stub participants, `seed_roles`, `seed_pilot_data` | `accounts.0001` | 14 | ✅ Clôturé (`S1`/`S4`) |
| **Phase 2 (`2.1`–`2.3`)** | `properties` (`Property`, `Building`, `Space`, `Component`, `Equipment`, `D01`–`D13`), `timeline` (`ActivityLog` + trigger append-only PG), Écran 2 HTMX (7 onglets) | `properties.0001`→`0003`, `timeline.0001`→`0002` | 20 (16 + 4) | ✅ Clôturé (`S1`/`S2`) |
| **Cycle `3.1`** | `InspectionTemplate`, `InspectionPoint`, commande `seed_artec_template` (23 CORE + 6 MVP + 7 Vague 2) | `inspections.0001` | 4 | ✅ Backend clôturé (`S4`) |
| **Cycle `3.2A`** | `Visit`, `Observation`, complétude 3 états, invariants inter-propriété | `inspections.0002` | 10 | ✅ Backend clôturé (`S4`) |
| **Cycle `3.2B`** | Workflow visite, `VisitStatusTransition`, `VisitPublishedSnapshot` + triggers PG append-only, réouverture contrôlée | `inspections.0003` | 13 | ✅ Backend clôturé (`S4`) |
| **Cycle `3.2C`** | `SyncOperationReceipt`, protocole synchro hors-ligne idempotent, verrou optimiste `revision`, `CLOCK_SKEW` | `inspections.0004` | 14 | ✅ Backend clôturé (`S4`) |
| **Cycle `3.2D`** | Intégration atomique des transitions `Visit` dans `ActivityLog` (cloisonnement `INTERNAL_ONLY` / `OWNER_VISIBLE`) | `timeline.0003` | 10 | ✅ Backend clôturé (`S4`) |
| **Cycle `3.3A`** | `Capture`, `MediaAsset`, `LocalFilesystemMediaStorage`, proxy streaming anti-IDOR `Range`, `media_assets_payload` dans `VisitPublishedSnapshot`, triggers PG `BEFORE UPDATE`/`DELETE`/`TRUNCATE`, suppression physique post-commit (`on_commit`) | `timeline.0004`, `inspections.0005` | 22 | ✅ Backend clôturé & migré (`aa9e69a`, `S4`) |
| **Hors-cycle (Ops Windows)** | Démarrage/arrêt ARTEC en un clic (`Demarrer-ARTEC.bat`, `Arreter-ARTEC.bat`, `scripts/start_artec.ps1`, `scripts/stop_artec.ps1`, raccourcis Bureau, [GUIDE-DEMARRAGE-WINDOWS.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/GUIDE-DEMARRAGE-WINDOWS.md)) | Aucune | 12 scénarios réels validés | ✅ Livré (non commité dans le dépôt Git) |

### 6.2 Contradictions et évolutions documentaires identifiées

L'examen croisé des documents `docs/01` à `docs/08`, de l'ébauche [ARTEC_Architecture_MVP.md](file:///C:/Users/jonat/.gemini/antigravity/brain/204a9a33-99b4-421f-9166-2f3a71529e01/ARTEC_Architecture_MVP.md) et de la spécification approuvée [ARTEC_Analyse_Cycle_3.3_Capture_Multimedia.md](file:///C:/Users/jonat/.gemini/antigravity/brain/204a9a33-99b4-421f-9166-2f3a71529e01/ARTEC_Analyse_Cycle_3.3_Capture_Multimedia.md) révèle **5 divergences** à garder en tête :

1. **Mode terrain hors-ligne (Post-MVP vs MVP 3.3)** :
   - [02-ARCHITECTURE-FONCTIONNELLE.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/02-ARCHITECTURE-FONCTIONNELLE.md#L224) (§7 pt 5) et [07-ROADMAP-MVP.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/07-ROADMAP-MVP.md#L80) reportaient le mode hors-ligne (PWA / IndexedDB) en **Post-MVP Vague 2**.
   - Les décisions ultérieures (`3.2C` livré + [ARTEC_Analyse_Cycle_3.3_Capture_Multimedia.md](file:///C:/Users/jonat/.gemini/antigravity/brain/204a9a33-99b4-421f-9166-2f3a71529e01/ARTEC_Analyse_Cycle_3.3_Capture_Multimedia.md)) l'ont **intégré dès le MVP Phase 3** (`3.2C` synchro texte, `3.3B` upload résumable, `3.3C` îlot JS IndexedDB/OPFS). *C'est la version Cycle 3.3 qui fait désormais foi.*
2. **Place et règles des médias (`documents.Media` en Phase 5 vs `inspections.Capture`/`MediaAsset` en Phase 3)** :
   - [03-DICTIONNAIRE-DONNEES.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/03-DICTIONNAIRE-DONNEES.md#L214), [04-MODELE-RELATIONNEL.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/04-MODELE-RELATIONNEL.md) (§3.2 pt 4) et [07-ROADMAP-MVP.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/07-ROADMAP-MVP.md#L66) plaçaient `Media` dans `apps/documents` en Phase 5 et interdisaient tout média non relié à une visite, une observation ou une intervention.
   - [ARTEC_Analyse_Cycle_3.3_Capture_Multimedia.md](file:///C:/Users/jonat/.gemini/antigravity/brain/204a9a33-99b4-421f-9166-2f3a71529e01/ARTEC_Analyse_Cycle_3.3_Capture_Multimedia.md) et le Cycle `3.3A` ont déplacé la capture terrain dans `apps/inspections` (`Capture` + `MediaAsset`), étendu le support à l'audio/vidéo/rafale, et autorisé les **captures libres (`status=OPEN`, `visit=None`)** à trier ultérieurement. *L'ancienne entité `documents.Media` est donc supplantée pour la capture terrain ; `apps/documents` portera `Document` (PDF, plans, factures, garanties).*
3. **Périmètre commercial (Twenty CRM externe vs Vision « One Stop Shop »)** :
   - [02-ARCHITECTURE-FONCTIONNELLE.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/02-ARCHITECTURE-FONCTIONNELLE.md#L58) (§2.1 & §3.1) et [05-PARCOURS-UTILISATEURS.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/05-PARCOURS-UTILISATEURS.md#L14-L16) excluent explicitement prospection, coordonnées PII complètes, devis et facturation d'ARTEC au profit de Twenty CRM.
   - La vision cible **One Stop Shop** formulée dans le présent mandat couvre les 11 étapes de bout en bout (de la prospection à la facturation/paiements). **Cette contradiction stratégique devra être arbitrée explicitement avant la Phase 6 ou tout module commercial.**
4. **Passage `Property.status` (`ONBOARDING` → `ACTIVE`) après validation du BSI** :
   - Promis dans [05-PARCOURS-UTILISATEURS.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/05-PARCOURS-UTILISATEURS.md#L78), absent de `validate_and_publish_visit()` dans [apps/inspections/services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/services.py#L675-L776).
5. **Écarts mineurs de nommage entre l'ébauche initiale et les docs finalisés** :
   - [ARTEC_Architecture_MVP.md](file:///C:/Users/jonat/.gemini/antigravity/brain/204a9a33-99b4-421f-9166-2f3a71529e01/ARTEC_Architecture_MVP.md) (ébauche pré-docs) mentionnait `twenty_company_or_deal_id` et `CONTRACTOR_ASSIGNED`/`ALL_PARTICIPANTS`, alors que [03-DICTIONNAIRE-DONNEES.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/03-DICTIONNAIRE-DONNEES.md) et le code implémentent `twenty_deal_or_account_id` et `VisibilityLevel.CONTRACTOR_SHARED`. *Les docs `01`–`08` et le code font foi.*

---

## 7. Roadmap des prochains livrables

Sans remettre en cause l'architecture existante ni proposer de refonte, la suite du plan approuvé s'articule ainsi :

```mermaid
flowchart LR
    C33A["3.3A FAIT\nCapture & MediaAsset\n+ Proxy + Triggers PG"] --> C33B["3.3B PROCHAIN\nUpload résumable 3 phases\n+ SHA-256 + Synchro média"]
    C33B --> C33C["3.3C PRIORITAIRE\nÉcran 3a Mobile-First\nBSI + Capture + Rapport\n+ Transition ACTIVE"]
    C33C --> P4["Phase 4\nOpérations & Travaux\nInterventions T-XXXX\n+ Portail Fournisseur"]
    C33B --> C33D["3.3D\nTranscription STT\n+ Relecture humaine"]
    C33D --> C33E["3.3E\nCopilote Alma\nSilent & Review"]
    C33E --> C33F["3.3F\nAlma Actif + Dérivés\n+ Nextcloud WebDAV"]
    P4 --> P5["Phase 5\nDocuments PDF\n+ Participants\n+ Nextcloud"]
    C33F --> P5
    P5 --> P6["Phase 6\nTableaux de bord Écran 1\n+ Twenty CRM\n+ Durcissement Prod PG"]
```

### 7.1 Ce qui appartient exactement au Cycle `3.3B` (prochain livrable du découpage validé)

D'après [ARTEC_Analyse_Cycle_3.3_Capture_Multimedia.md](file:///C:/Users/jonat/.gemini/antigravity/brain/204a9a33-99b4-421f-9166-2f3a71529e01/ARTEC_Analyse_Cycle_3.3_Capture_Multimedia.md) (§6.2 & §8) :
- **Modèle & migration** : `MediaUploadSession` (`inspections/0006_media_upload_session.py`) pour suivre l'état des transferts chunkés et les offsets repris.
- **Protocole d'upload binaire résumable en 3 phases** :
  1. `init_media_upload` : réserve une session, valide taille/type MIME/permissions et retourne l'offset de reprise.
  2. `upload_media_chunk` : reçoit les morceaux séquentiels avec vérification d'offset et reprise exacte après coupure réseau.
  3. `finalize_media_upload` : contrôle *magic bytes* + `SHA-256` complet, déplace vers le stockage vérifié et bascule `MediaAsset` en `UPLOADED_VERIFIED` (verrouillé par les triggers `3.3A`).
- **Idempotence & synchro hors-ligne média** : intégration à `SyncOperationReceipt` (`MEDIA_PHOTO`, `MEDIA_AUDIO`, `MEDIA_VIDEO`), gestion `CLOCK_SKEW` et rattachement hors-ligne par `capture_client_sync_id`.
- **Endpoints HTTP sécurisés** : vues/endpoints anti-IDOR pour les 3 phases + branchement HTTP du proxy de streaming `Range` déjà codé dans `3.3A`.
- **Important à savoir pour l'utilisateur final** : `3.3B` reste un cycle **infrastructure/protocole d'upload fiable**. Il ne donne pas encore à lui seul les boutons de visite BSI dans l'interface web — c'est **`3.3C`** qui exposera l'écran complet immédiatement après.

### 7.2 Ce qui appartient aux cycles suivants

| Cycle | Contenu exact prévu | Prérequis techniques stricts | Peut être reporté sans bloquer le pilote terrain ? |
|---|---|---|---|
| **`3.3C`** | **Écran 3a Mobile-First** : création/démarrage de visite & BSI, grille `C01`–`C23` + `Dxx` actifs, capture fluide photo/rafale/audio/vidéo/texte, bandeau contexte collant, îlot JS léger IndexedDB/OPFS + file d'attente synchro, vue revue `TO_REVIEW`, vue Rapport Propriétaire, et **transition `ONBOARDING → ACTIVE` à la validation du BSI** *(+ compléments rapides Écran 2 : édition `Property`)* | `3.3A`, `3.3B`, `3.2A`–`3.2D` | **NON — C'est le débloqueur #1 d'utilisation réelle sur le terrain.** |
| **Phase 4 (`operations`)** | `Intervention` (`T-XXXX`), `Project`, extraction depuis `DEFECT`/`SAFETY`, entretien préventif (`next_service_due_at`), `OWNER_REQUEST`, Portail Fournisseur complet (Écran 3b) | `3.3C` (pour générer des constats réels) ou utilisable en parallèle après `3.2A` | **Non recommandé à long terme** — indispensable dès que le premier BSI produit des travaux à suivre. |
| **`3.3D`** | `Transcription` audio/vidéo (`TranscriptionProvider` abstrait, brut immuable + relecture humaine) | `3.3B` + décision STT conforme Loi 25 | **Oui** pour un premier BSI pilote (saisie texte + audio stocké sans transcription auto). |
| **`3.3E`** | Copilote Alma (`AlmaSuggestion` `SILENT`/`REVIEW` + `CompletenessAlert`, 6 invariants anti-hallucination) | `3.3D` + décision LLM souverain Loi 25 | **Oui** — valeur ajoutée forte, mais n'empêche pas la tenue d'un BSI complet. |
| **`3.3F`** | Alma `CONVERSATIONAL`/`PROACTIVE`, dérivés WebP sans EXIF / posters vidéo (`Pillow`/`ffmpeg`), connecteur Nextcloud WebDAV prod | `3.3E` + file async PG + Nextcloud prod | **Oui** (Vague 3.3b). |
| **Phase 5** | `Document` (plans, contrats, factures, garanties, rapports PDF WeasyPrint), `Participant` complet (Écrans 4 & 5), Nextcloud WebDAV | `3.3C` / Phase 4 + Nextcloud | Partiellement reportable (export PDF rapport BSI souhaitable tôt après `3.3C`). |
| **Phase 6** | Écran 1 Tableau de bord KPIs multi-rôles, connecteur Twenty CRM, projection Markdown/YAML Nextcloud, **durcissement production (dont Niveau 2 PostgreSQL `artec_migrator ≠ artec_app`)** | Phases 4 & 5 | **Durcissement prod obligatoire avant ouverture client réelle** ; projection Markdown/YAML reportable. |
| **Post-MVP Vague 2** | Activation des 7 modules `D04`, `D05`, `D06`, `D08`, `D09`, `D11`, `D12` | Retour terrain pilote | **Oui** (déjà préparé en base). |

### 7.3 Dépendances critiques à respecter

- **Ne pas inverser `3.3B` et `3.3C`** : l'îlot mobile-first `3.3C` doit pousser ses photos/audio/vidéos hors-ligne sur un protocole d'upload résumable idempotent (`3.3B`). Construire un upload naïf en `3.3C` pour le jeter ensuite violerait le découpage approuvé et risquerait des pertes de médias en zone rurale (chalets sans signal stable).
- **Possible d'avancer `Phase 4 (operations)` avant `3.3D–3.3F`** : une fois `3.3C` livré, l'intendant peut déjà réaliser un BSI complet sur le terrain. Enchaîner alors avec la **Phase 4** (transformer les constats en travaux et assigner les sous-traitants) crée plus de valeur opérationnelle immédiate que l'IA/transcription (`3.3D`–`3.3E`), sans casser l'architecture — les deux branches restent totalement indépendantes.

---

## 8. Analyse du One Stop Shop

### 8.1 Cartographie des 11 étapes et flux de données inter-étapes

```mermaid
flowchart TD
    E1["1. Prospection\n[S7 — Hors ARTEC / Twenty]"] -->|"Prospect qualifié"| E2["2. Relation client\n[S7/S5 — Twenty + Participant]"]
    E2 -->|"Mandat + Property ONBOARDING"| E3["3. Découverte et BSI\n[S1 Écran 2 / S4-S5 Visite BSI]"]
    E3 -->|"Observations + Inventaire + D01-D13"| E4["4. Diagnostic et inspections\n[S4 Backend / S5 UI 3.3C]"]
    E4 -->|"Observations DEFECT / SAFETY + Photos"| E5["5. Soumissions\n[S7 — Non documenté]"]
    E5 -->|"Devis accepté + Portée + Budget"| E6["6. Approbations et contrats\n[S7 — Non documenté]"]
    E6 -->|"Mandat travaux validé"| E7["7. Planification des travaux\n[S5 — Phase 4 operations]"]
    E7 -->|"Interventions T-XXXX + Fournisseur"| E8["8. Exécution et suivi\n[S5/S3 — Phase 4 Portail]"]
    E8 -->|"Rapport travaux + Coût réel + Preuves"| E9["9. Facturation et paiements\n[S7 — Non documenté]"]
    E8 -->|"Équipements remplacés + Dates garantie"| E10["10. Entretien préventif continu\n[S4 Champs / S5 Moteur Ph.4]"]
    E9 -->|"Factures PDF + Coût historique"| E11["11. Mémoire patrimoniale\n[S1-S4 Construit / S5 Docs Ph.5]"]
    E4 -->|"Rapports validés + Snapshots + Médias"| E11
    E10 -->|"Visites périodiques + ActivityLog"| E11
```

### 8.2 Chaîne de valeur type (exemple de flux de données de bout en bout)

Prenons un cas terrain concret : *une fuite détectée sur un chauffe-eau de 2014 lors du BSI* :
1. **Constat (`Observation`, `severity=DEFECT`) + Preuve (`Capture` + `MediaAsset`)** → *Déjà modélisé en `3.2A`/`3.3A` (`S4`), UI en `3.3C`.*
2. **Lien équipement (`Equipment`)** → *Modèle & création UI livrés (`S1`), remplacement chaîné `replace_equipment` prêt en backend (`S4`).*
3. **Action corrective (`Intervention` `T-0001` via `source_observation`)** → *Documenté, non codé (`S5`, Phase 4).*
4. **Soumission / Estimation chiffrée détaillée (`Quote` / lignes main-d'œuvre & matériaux)** → *Non documenté dans ARTEC (`S7`).*
5. **Approbation client traçable & Contrat / Bon de commande signé** → *Non documenté dans ARTEC (`S7` ; seul archivage PDF `Document` prévu en Phase 5).*
6. **Planification & Exécution sous-traitant (`CONTRACTOR` + `contractor_report` + photos après)** → *Rôle et anti-IDOR livrés (`S1`), workflow travaux non codé (`S5`, Phase 4).*
7. **Facturation client, paiement, taxes & écriture comptable** → *Non documenté dans ARTEC (`S7`).*
8. **Mise à jour préventive (`replace_equipment` + nouvelle `warranty_expires_at` + `next_service_due_at`) & Mémoire patrimoniale (`ActivityLog`, `VisitPublishedSnapshot`, `Document`)** → *`ActivityLog`, `replace_equipment` et snapshots livrés en backend (`S1`/`S4`), `Document` en Phase 5 (`S5`).*

### 8.3 Bilan « Construit vs À développer » sur les 11 étapes

| # | Étape One Stop Shop | Capacités déjà construites | Ce qui reste à développer | Statut global |
|---|---|---|---|---|
| **1** | **Prospection** | Aucune *(hors champ `twenty_deal_or_account_id`)* | Arbitrage Twenty CRM vs module natif + connecteur/écran | **`S7`** |
| **2** | **Relation client** | `User`, `Role`, `PropertyMembership`, stub Participants | Modèle `Participant` (Phase 5), connecteur Twenty (Phase 6), historique relationnel | **`S2` / `S5` / `S7`** |
| **3** | **Découverte et BSI** | Portrait & Histoire (Section A), inventaire, profil `D01`–`D13`, moteur `Visit` BSI en backend | Upload `3.3B`, Écran 3a BSI `3.3C`, transition `ONBOARDING → ACTIVE`, création `Property` UI | **`S1`** *(Écran 2)* / **`S4`–`S5`** *(BSI)* |
| **4** | **Diagnostic et inspections** | Grille 23+13 pts, `Observation`, workflow, snapshots, synchro, `Capture`/`MediaAsset`, triggers PG | Upload `3.3B`, UI mobile-first `3.3C`, STT `3.3D`, Alma `3.3E`–`3.3F` | **`S4`** *(backend)* / **`S5`** *(UI)* |
| **5** | **Soumissions** | Aucune | Spécification complète + arbitrage (outil externe connecté vs module ARTEC) | **`S7`** |
| **6** | **Approbations et contrats** | Aucune | Spécification (approbation devis/travaux, contrats, signature) ou intégration externe + `Document(CONTRACT)` Phase 5 | **`S7` / `S5`** |
| **7** | **Planification des travaux** | Aucune | App `operations` (`Intervention`, `Project`, dates, assignations) — Phase 4 | **`S5`** |
| **8** | **Exécution et suivi** | Rôle `CONTRACTOR` cloisonné, `revoke_contractor_access` | Portail Fournisseur (Écran 3b), suivi d'avancement, `contractor_report`, vérification intendant — Phase 4 | **`S3` / `S5`** |
| **9** | **Facturation et paiements** | Flag `can_view_financials` sur `PropertyMembership` | Spécification complète + arbitrage (QuickBooks/Stripe/Twenty vs natif) + `Document(INVOICE)` Phase 5 | **`S7` / `S5`** |
| **10** | **Entretien préventif & intendance continue** | Champs `maintenance_interval_months` & `next_service_due_at` sur `Equipment` | Moteur de récurrence, rappels d'échéances, visites périodiques/saisonnières en UI, Écran 1 KPIs | **`S4` / `S5`** |
| **11** | **Mémoire patrimoniale de la propriété** | `Property`, `Building`, `Space`, `Component`, `Equipment`, `ActivityLog` append-only, `VisitPublishedSnapshot`, `MediaAsset` protégés par triggers PG | Édition/archivage UI inventaire, Écran 5 `Document` + Nextcloud WebDAV, export PDF, projection Markdown/YAML | **`S1`–`S4`** *(cœur solide)* / **`S5`** *(docs)* |

> **Constat stratégique One Stop Shop :** ARTEC a déjà posé des fondations **très solides sur le cœur patrimonial (étapes 3, 4 et 11)**, mais **0 % de la boucle commerciale/financière (étapes 1, 5, 6, 9)** et **0 % de la boucle travaux/fournisseurs (étapes 7, 8)** ne sont encore utilisables. Devenir un *One Stop Shop* peut suivre deux stratégies cohérentes à trancher avant la Phase 5 :
> - **Option A (Fédération maîtrisée — fidèle au plan initial Loi 25) :** ARTEC reste le *poste de pilotage patrimonial et opérationnel* et s'intègre par API/liens profonds avec **Twenty CRM** (prospection/CRM) et un outil dédié de **soumissions/facturation/comptabilité** (ex. QuickBooks/Wave/Stripe/DocuSeal), tout en affichant les statuts et PDF dans ARTEC.
> - **Option B (Suite tout-en-un native) :** concevoir des modules dédiés (`commercial`, `billing`) dans ARTEC — ce qui multiplie l'effort, introduit des exigences comptables/fiscales (TPS/TVQ) et modifie le périmètre Loi 25 initialement isolé dans Twenty.

---

## 9. Risques et lacunes identifiés

| Priorité | Risque / Lacune | Preuve factuelle | Impact |
|---|---|---|---|
| **Élevée** | **Effet « iceberg backend » : 73 tests verts sur `inspections` mais 0 écran utilisable** | `apps/inspections/` sans `views.py`, `urls.py` ni templates ; Écran 2 sans entrée *Visites*. | Yonathan ne peut toujours pas exécuter un vrai BSI dans ARTEC malgré 6 sous-cycles backend réussis (`3.1`→`3.3A`). |
| **Élevée** | **Contradiction stratégique non arbitrée : Twenty CRM vs One Stop Shop natif** | [02-ARCHITECTURE-FONCTIONNELLE.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/02-ARCHITECTURE-FONCTIONNELLE.md#L58) exclut devis/facturation/PII, alors que la vision cible demande 11 étapes commerciales incluses. | Risque de développer dans la mauvaise direction ou de sur-ingénierer avant la Phase 5/6. |
| **Élevée** | **Cycle de vie `Property.status` (`ONBOARDING` → `ACTIVE`) non câblé** | `validate_and_publish_visit()` ([services.py L675-L776](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/services.py#L675-L776)) ne met jamais à jour `Property.status`, et aucun formulaire UI n'édite `Property`. | Même après `3.3C`, une propriété resterait bloquée visuellement en « Prise en charge (BSI à venir) » sans intervention `/admin/`. |
| **Moyenne** | **Complétude UI inachevée sur l'Écran 2 (Phase 2)** | `archive_building` et `replace_equipment` existent en `S4` sans boutons UI ; pas de création/édition UI de `Property`, `Building`, `Component`, `Equipment` ni de `PropertyMembership`. | Oblige encore l'intendant à passer par Django Admin (`/admin/`) pour des opérations quotidiennes simples. |
| **Moyenne** | **Durcissement PostgreSQL Niveau 2 requis avant toute mise en production** | Identifié lors de l'audit 3.3A : en dev local, l'utilisateur applicatif est propriétaire des tables (un superutilisateur SQL pourrait désactiver un trigger). | En production, séparer strictement `artec_migrator` (DDL/propriétaire) et `artec_app` (`SELECT/INSERT/UPDATE/DELETE` uniquement) — à verrouiller en Phase 6. |
| **Moyenne** | **Réconciliation des fichiers binaires orphelins sur échec I/O post-commit** | En `3.3A`, la suppression physique du fichier s'exécute via `transaction.on_commit()` : en cas de panne disque/réseau après commit, la DB est cohérente mais un fichier orphelin peut subsister jusqu'à une tâche de réconciliation périodique. | Prévoir une commande de réconciliation/nettoyage staging lors de `3.3B`/`3.3F`. |
| **Moyenne** | **Décisions Loi 25 IA & Infra en attente pour `3.3D`–`3.3F`** | Choix non tranchés dans [ARTEC_Analyse_Cycle_3.3_Capture_Multimedia.md](file:///C:/Users/jonat/.gemini/antigravity/brain/204a9a33-99b4-421f-9166-2f3a71529e01/ARTEC_Analyse_Cycle_3.3_Capture_Multimedia.md) : fournisseur STT (`3.3D`), LLM souverain (`3.3E`), file de jobs async PostgreSQL, hébergement Nextcloud/Twenty. | Ne bloque pas `3.3B`/`3.3C`, mais devra être décidé avant `3.3D`. |
| **Faible** | **Hygiène du dépôt Git local** | Les lanceurs Windows (`Demarrer-ARTEC.bat`, `Arreter-ARTEC.bat`, `scripts/`, `GUIDE-DEMARRAGE-WINDOWS.md`, `.gitignore`) ne sont pas encore commités dans Git ; les derniers commits portent un message générique `feat(...): ...`. | Commiter proprement les lanceurs Windows séparément avant d'ouvrir le prochain cycle de code. |

---

## 10. Recommandations priorisées

### Priorité 1 — Débloquer l'usage terrain réel du BSI sans casser le découpage validé : **`3.3B` → `3.3C`**
1. **Exécuter le Cycle `3.3B` (court, ciblé — upload binaire résumable 3 phases + `MediaUploadSession` + synchro média + routes HTTP proxy/upload)** : c'est le prérequis technique direct de `3.3C` pour garantir zéro perte de photo/audio/vidéo sur le terrain.
2. **Enchaîner immédiatement avec le Cycle `3.3C` (Écran 3a Mobile-First)** en y incluant deux micro-compléments indispensables identifiés par cet audit :
   - le **câblage `Property.status: ONBOARDING → ACTIVE`** lors de la validation d'une visite `BSI` (avec option explicite de confirmation intendant),
   - les **points d'entrée visibles** sur l'Accueil et l'Écran 2 (« Nouvelle visite / Lancer le BSI », onglet « Visites » listant l'historique et le rapport propriétaire).
   - *Résultat immédiat* : l'ensemble des 6 cycles backend déjà payés (`3.1` à `3.3B`) devient enfin utilisable de bout en bout sur un vrai BSI (dont le dossier pilote).

### Priorité 2 — Boucler le cycle opérationnel post-BSI et éliminer le recours à Django Admin
- **Lancer la Phase 4 (`operations`) juste après `3.3C`** (avant `3.3D`/`3.3E` IA si l'objectif est d'exploiter ARTEC rapidement sur de vrais clients) : transformer les constats `DEFECT`/`SAFETY` du BSI en interventions `T-XXXX`, activer le Portail Fournisseur (qui affiche aujourd'hui un encart vide) et amorcer l'entretien préventif.
- **Fermer les petits trous UX de l'Écran 2** dans un micro-lot dédié : création/édition UI de `Property`, édition/archivage de `Building`/`Component`/`Equipment` (brancher `archive_building` et `replace_equipment` déjà écrits) et gestion simple des `PropertyMembership`.

### Priorité 3 — Arbitrer la frontière « One Stop Shop » et les choix Loi 25 avant `3.3D` et la Phase 5
- Tenir une **courte session de décision d'architecture** (avant tout développement commercial) pour trancher :
  1. **One Stop Shop** : *Fédération* (ARTEC + Twenty CRM + outil facturation/signature connecté par API) **ou** *développement natif* (Soumissions/Contrats/Facturation dans ARTEC).
  2. **Souveraineté IA Loi 25** pour `3.3D` (STT) et `3.3E` (Alma) : moteurs locaux/canadiens vs API certifiées.
- **Avant toute ouverture en production client** : appliquer le **Niveau 2 PostgreSQL** (`artec_migrator` ≠ `artec_app`) et la commande de réconciliation des fichiers médias orphelins.

### Recommandation explicite sur le prochain cycle de développement

> **Prochain cycle recommandé : Cycle `3.3B` (Upload binaire résumable 3 phases & synchronisation média), suivi immédiatement du Cycle `3.3C` (Écran 3a Mobile-First Visite/BSI/Capture + Rapport Propriétaire + transition `ONBOARDING → ACTIVE`).**
>
> *Avant de démarrer `3.3B`, il est également recommandé (sur autorisation distincte) de commiter proprement les fichiers déjà validés du démarrage Windows en un clic afin de partir sur un arbre Git parfaitement propre.*
