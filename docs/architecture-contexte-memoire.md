# ARTEC — Analyse architecturale du contexte, de la mémoire apprenante et de la voûte ARTEC/Almanak

> **Statut :** Analyse architecturale finalisée pré-T3 — Orientations validées (Voie A zéro migration, HTTPS terrain, PostgreSQL source de vérité) — READ-ONLY sur le code et la base  
> **Portée :** Audit vérifié de l'existant, modèle conceptuel de contexte en 5 couches, associations multi-cibles, fondations des mémoires individuelle/organisationnelle, intégration future d'Alma et mutualisation de voûte ARTEC/Almanak  
> **Documents liés :** [doctrine-seamless-alma.md](doctrine-seamless-alma.md) • [cadrage-technique-t3-capture.md](cadrage-technique-t3-capture.md) • [mandat-execution-t3-capture.md](mandat-execution-t3-capture.md) • [02-ARCHITECTURE-FONCTIONNELLE.md](02-ARCHITECTURE-FONCTIONNELLE.md) • [04-MODELE-RELATIONNEL.md](04-MODELE-RELATIONNEL.md)

---

## 1. Audit vérifié du code existant (Faits constatés)

Avant toute conception nouvelle, les modèles, services, politiques d'accès, routes et templates actuels du dépôt ARTEC ont été inspectés directement. Le socle backend livré jusqu'au cycle `3.3B` et à la Tranche 2 de `3.3C` couvre déjà une grande partie des fondations nécessaires à T3.

### 1.1 Modèles patrimoniaux (`apps/properties/models.py`)

- **`Property`** : centre de gravité patrimonial (`reference_code` unique, `status` `ONBOARDING/ACTIVE/SUSPENDED/ARCHIVED`, `active_feature_codes` JSONField indexé GIN pour l'aiguillage `D01`–`D13`, volet humain Section A, `access_instructions` et `internal_notes` protégés Loi 25, références externes `nextcloud_root_path` et `twenty_deal_or_account_id`).
- **`Building`** : structure bâtie permanente rattachée à `Property` (`on_delete=PROTECT`), contraintes de surface et d'étages.
- **`Space`** : espace intérieur, volume technique ou zone extérieure rattaché à `Property`, optionnellement à `Building` et hiérarchiquement à `parent_space` (contrainte `space_no_self_parent` et intégrité même propriété / même bâtiment vérifiée dans `clean()` et `save()`).
- **`Component`** : composante durable du bâtiment (`category`, `material_specs`, `installed_year`, `expected_lifespan_years`, `condition_status`, `linked_point_code`).
- **`Equipment`** : appareil technique à cycle de vie propre (`category`, `manufacturer`, `model_number`, `serial_number`, `next_service_due_at`, `operational_status`, chaîne `replaced_by` en `OneToOneField` sans auto-remplacement).
- **Constat clé :** la hiérarchie patrimoniale complète et ses gardes anti-rattachement inter-propriété sont déjà en place et fiables.

### 1.2 Visites, grille BSI et observations (`apps/inspections/models.py`, `services.py`)

- **`InspectionTemplate` / `InspectionPoint`** : versionnement de la grille BSI (23 points noyau `C01`–`C23` + 13 modules conditionnels activés par `D01`–`D13`).
- **`Visit`** : cycle de vie `PLANNED → IN_PROGRESS → TO_REVIEW → VALIDATED_SHARED → ARCHIVED`, complétude calculée par `compute_visit_completeness()`, verrouillage post-publication (Option B) empêchant toute écriture sur visite `VALIDATED_SHARED` ou `ARCHIVED`.
- **`VisitPublishedSnapshot`** : instantané immuable figé lors de la publication propriétaire contenant `visit_payload` (incluant `media_assets_payload`) et `observations_payload`. Assure la continuité d'accès propriétaire pendant une correction interne `TO_REVIEW`.
- **`Observation`** : constat rattaché à `property`, `visit`, `inspection_point`, `space`, `component`, `equipment`, avec sévérité (`RAS`, `INDICE`, `DEFECT`, `SAFETY`, `NOT_INSPECTED`), visibilité (`INTERNAL_ONLY` / `OWNER_VISIBLE`), contrôle de révision (`revision`) et `client_sync_id`. Comparaison historique `N-1` déjà opérationnelle en T2.

### 1.3 Capture, actifs multimédias et upload résumable (`capture_services.py`, `media_storage.py`, `media_upload_services.py`, `api_views.py`)

| Composant vérifié | Capacités déjà livrées | Réutilisation directe en T3 |
| --- | --- | --- |
| **`Capture`** ([models.py](../apps/inspections/models.py)) | `CaptureKind` (`PHOTO`, `AUDIO`, `VIDEO`, `TEXT`, `MIXED`), `CaptureStatus` (`OPEN`, `CONTEXTUALIZED`, `LINKED`, `ARCHIVED`), `raw_text`, `visibility` (défaut `INTERNAL_ONLY`), `client_captured_at`, `client_sync_id`, `revision`, FK optionnelles `visit`, `building`, `space`, `component`, `equipment`, `inspection_point`, `observation` (`on_delete=PROTECT`), validation d'intégrité inter-propriété et verrouillage visite. | **100 % réutilisable** pour les 5 modalités et la capture libre `OPEN`. |
| **`MediaAsset`** ([models.py](../apps/inspections/models.py)) | Relation `1..N` vers `Capture` avec `sort_order` (support natif des **rafales photo** et séquences `MIXED`), `MediaKind` (`PHOTO` ≤ 25 Mio, `AUDIO` ≤ 50 Mio, `VIDEO` ≤ 150 Mio), validation liste blanche MIME + magic bytes, `sha256`, `original_storage_key`, `duration_ms`/`width`/`height`, `retention_until`, 3 triggers PostgreSQL (`BEFORE UPDATE`, `BEFORE DELETE`, `BEFORE TRUNCATE`). | **100 % réutilisable** sans modification de schéma. |
| **`capture_services.py`** | `create_capture()`, `link_capture_context()` (avec verrouillage `Visit → Capture` et contrôle optimiste `expected_revision`), `store_media_asset()`, `set_media_asset_visibility()`, `delete_media_asset()`. | **Directement appelable** par les nouvelles vues HTTP/HTMX de T3. |
| **`media_upload_services.py` + `api_views.py` (`3.3B`)** | 5 endpoints HTTP déjà montés dans [urls.py](../apps/inspections/urls.py) : `POST /api/media/uploads/init/`, `GET /api/media/uploads/<id>/`, `PUT /api/media/uploads/<id>/chunks/`, `POST /api/media/uploads/<id>/finalize/`, `GET /media/<id>/stream/` (HTTP `Range` 206/416, `nosniff`, `Cache-Control: private, no-store` sur médias internes). Protection CSRF active (`0 @csrf_exempt`). | **Réutilisation intégrale** pour téléverser photos, rafales, audios et vidéos avec reprise après coupure. |
| **`MediaStorageBackend`** ([media_storage.py](../apps/inspections/media_storage.py)) | Protocole abstrait (`stage_bytes`, `append_staged_chunk`, `hash_and_measure_staged`, `promote_staged`, `open_stream`, `delete_key`, `cleanup_stale_staged_files`). Implémenté par `LocalFilesystemMediaStorage`, clé normalisée `<prop>/interne-artefact/captures/<visit>/originals/<media_id><ext>`. | **Aucune refonte nécessaire** ; prêt pour `NextcloudWebDAVMediaStorage` en phase ultérieure (`3.3F`). |

**Lacunes et contraintes techniques vérifiées (faits objectifs) :**
1. **Absence d'endpoints HTTP/HTMX pour `Capture` :** `create_capture()` et `link_capture_context()` existent en couche service, mais aucun endpoint HTTP ne permet encore au navigateur mobile de créer une `Capture` (texte ou conteneur média) ni de modifier son contexte.
2. **Idempotence `client_sync_id` sur `Capture` :** le modèle `Capture` impose déjà une contrainte PostgreSQL unique globale `uniq_capture_client_sync_id` (non null), mais `create_capture()` ne gère pas encore le rejeu idempotent (`200 OK` replay vs `409 CLIENT_SYNC_ID_CONFLICT` anti-IDOR). À encapsuler proprement en T3 sans casser les appels `3.3A`.
3. **Paramètre `context_origin` absent des services `3.3A` :** `create_capture()` et `link_capture_context()` doivent accepter un paramètre optionnel `context_origin` (défaut `None` pour rétrocompatibilité totale) consigné dans `ActivityLog.payload` sans aucune migration.
4. **Sécurité cookies et proxy HTTPS (`config/settings/base.py`, `dev.py`) :** `base.py` impose `CSRF_COOKIE_HTTPONLY = True` (le client JS T3 doit lire le jeton CSRF depuis le DOM `data-csrf-token` et **non** `document.cookie`, sans jamais affaiblir ce réglage). En outre, `dev.py` écrase `ALLOWED_HOSTS` en dur et `base.py` ne lit pas encore `DJANGO_CSRF_TRUSTED_ORIGINS` ni `SECURE_PROXY_SSL_HEADER`, ce qui bloquerait les tests mobile sur reverse-proxy HTTPS tant que ce réglage d'environnement n'est pas ouvert proprement.
5. **Cardinalité mono-cible sur `Capture` :** les 6 FK contextuelles de `Capture` (`building`, `space`, `component`, `equipment`, `inspection_point`, `observation`) sont des clés étrangères simples. Selon la **Voie A retenue**, la table multi-cibles `CaptureContextLink` est officiellement reportée à **T3b**.

### 1.4 Permissions, confidentialité et anti-IDOR (`accounts/policies.py`, `inspections/policies.py`, `media_policies.py`)

- RBAC serveur centralisé (`PERM_CONDUCT_VISIT`, `PERM_VALIDATE_VISIT`, `can_view_internal_notes`, `is_artefact_admin`), respectant les fenêtres de validité `valid_from` / `valid_until` de `PropertyMembership`.
- Cloisonnement strict : `CONTRACTOR` bloqué sur propriétés, visites, captures et médias ; propriétaire/occupant restreint aux projections allow-list du dernier `VisitPublishedSnapshot` (isolation complète des brouillons pendant `TO_REVIEW`, zéro fuite de `original_storage_key` ou de notes internes).
- Anti-IDOR systématique : `get_authorized_property_or_403`, `get_authorized_visit_or_403`, `get_authorized_media_asset_or_403`, `get_authorized_upload_session_or_403`.

### 1.5 Contexte actif dans l'interface (`templates/base.html`, `visit_detail.html`, `point_detail.html`)

- **`visit_detail.html`** : bandeau collant `#visit-context-header` affichant propriété, visite, statut, progression, nombre de bâtiments et sélecteur `#visit-context-space` propagé en JS vers `.context-space-input` et `a[data-point-link]`.
- **`point_detail.html`** : bandeau collant affichant propriété, visite, code et titre du point actif, sélecteur rapide `#quick-point-jump`, historique `N-1` séparé, navigation `Précédent / Suivant`, protection anti-perte `beforeunload`.
- **`base.html`** : barre inférieure fixe `#mobile-bottom-nav` (`fixed inset-x-0 bottom-0 z-40 md:hidden`, hauteur ≥ 56 px, `main` avec `pb-24` en mobile) ; bloc `{% block mobile_bottom_nav %}` déjà surchargeable par les templates enfants !
- **Constat clé :** le bloc `{% block mobile_bottom_nav %}` permet d'installer une barre de capture terrain dédiée sur les écrans de visite sans casser la navigation globale des autres écrans.

### 1.6 Idempotence, révision et audit (`sync.py`, `timeline/models.py`)

- `SyncOperationReceipt` (`operation_id` global unique + `payload_sha256` canonique anti-rejeu divergent + anti-IDOR inter-propriété).
- `client_sync_id` stable côté client (résolu dans `init_media_upload` via `capture_client_sync_id`).
- Contrôle optimiste `expected_revision` / `revision` et verrouillage ordonné (`Visit` puis entité enfant) empêchant tout deadlock et tout écrasement silencieux.
- Tolérance d'horloge `MAX_CLIENT_CLOCK_SKEW = +5 min` avec erreur récupérable `CLOCK_SKEW` (`409`).
- `ActivityLog` strictement `append-only` (`ImmutableActivityLogError`), journalisant déjà `CAPTURE_RECORDED`, `CAPTURE_CONTEXTUALIZED`, `MEDIA_UPLOADED`, `MEDIA_VISIBILITY_CHANGED`, `MEDIA_DELETED`, `SYNC_CONFLICT_DETECTED`.

---

## 2. Modèle conceptuel de contexte en cinq couches

Pour concilier rigueur transactionnelle, fluidité Seamless et apprentissage supervisé d'Alma, le « contexte » ne doit pas être un concept flou mais une architecture stratifiée en **5 couches distinctes** :

```mermaid
flowchart TD
    L1["Couche 1 — Contexte de référence ARTEC (PostgreSQL : Property, Building, Space, Component, Equipment, Visit, InspectionPoint, Observation)"]
    L2["Couche 2 — Contexte courant de session (UI mobile : visite ouverte, bâtiment/espace actif, point/observation actif, mode Hérité ou Libre)"]
    L3["Couche 3 — Associations proposées par Alma (non engageantes : cible, niveau d'incertitude, score interne, justification, version de stratégie)"]
    L4["Couche 4 — Associations confirmées ou corrigées (liens validés par l'intendant : primaire + secondaires multi-cibles)"]
    L5["Couche 5 — Provenance et historique append-only (origine, acteur, décision, écart de correction, lien ActivityLog)"]

    L1 --> L2
    L2 -- "Héritage automatique (ou bascule Capture libre OPEN)" --> L4
    L1 --> L3
    L3 -- "Acceptation ou correction humaine" --> L4
    L4 --> L5
    L3 -. "Proposition rejetée ou remplacée" .-> L5
```

| Couche | Rôle | Stockage / Durée de vie | Source d'autorité |
| --- | --- | --- | --- |
| **1. Contexte de référence** | Décrire la réalité patrimoniale et la grille d'inspection. | PostgreSQL (tables `properties_*`, `inspections_*`). Permanent. | **ARTEC (exclusif).** |
| **2. Contexte courant de session** | Refléter où se trouve l'intendant à l'instant T dans l'UI mobile (ex. `C03` + `Sous-sol`). | État UI (URL, sélecteur `#visit-context-space`, stockage local léger de session). Éphémère. | **Intendant via UI ARTEC.** |
| **3. Associations proposées par Alma** | Formuler des hypothèses de rattachement/structuration sans modifier le dossier validé. | Table dédiée future (hors T3) ou enveloppe de proposition en `INTERNAL_ONLY`. Transitoire puis archivée. | **Alma (non décisionnaire).** |
| **4. Associations confirmées ou corrigées** | Représenter les rattachements effectifs d'une `Capture` aux objets métier. | PostgreSQL (`Capture` FK primaires dès T3 + table multi-cibles `CaptureContextLink` en évolution additive). Permanent. | **Intendant (confirmé via services ARTEC).** |
| **5. Provenance et historique** | Prouver *comment* un lien est né, s'il a été proposé, accepté, corrigé ou annulé. | `ActivityLog` (dès aujourd'hui pour les mutations) + journal structuré des décisions/corrections (évolution dédiée). Immuable (`append-only`). | **ARTEC (audit serveur).** |

---

## 3. Évaluation architecturale : associations multi-cibles d'une capture

### 3.1 Le problème métier réel

Sur le terrain, une **même capture** porte souvent sur plusieurs objets métier :
- Une **photo panoramique** d'une façade montre à la fois le revêtement (`C03`), les fenêtres (`C04`) et le drainage périphérique (`C06`).
- Une **note audio de 45 secondes** dictée en salle mécanique évoque le chauffe-eau (`Equipment #1`), la pompe de puisard (`Equipment #2`) et un indice d'humidité (`Observation A` + `Observation B`).
- Une **rafale photo** peut être prise dans un espace unique mais illustrer deux observations distinctes.

### 3.2 Comparaison des trois options architecturales

| Option | Description | Avantages | Limites / Risques | Verdict |
| --- | --- | --- | --- | --- |
| **Option 1 — Dupliquer `Capture` ou `MediaAsset`** | Copier l'entrée pour chaque cible supplémentaire. | Aucune nouvelle table. | Casse l'unicité logique de la capture, duplique les métadonnées ou binaires, complique la revue `TO_REVIEW` et les suppressions contrôlées. | **Rejetée.** |
| **Option 2 — Table de liaison typée `CaptureContextLink` (additive)** | Table relationnelle dédiée liant 1 `Capture` à `N` cibles métier (`building`, `space`, `component`, `equipment`, `inspection_point`, `observation`) avec `property` (intégrité), `link_role` (`PRIMARY`/`SECONDARY`), `status` (`PROPOSED`/`CONFIRMED`/`REJECTED`/`SUPERSEDED`), `provenance`, `confidence`, `rationale`, `decided_by`, `decided_at`. | Intégrité référentielle `on_delete=PROTECT` intacte ; zéro duplication binaire ; supporte à la fois le multi-cibles **et** le cycle de vie des propositions Alma ; 100 % rétrocompatible avec les FK primaires existantes de `Capture`, les 3 triggers `MediaAsset` et `VisitPublishedSnapshot`. | Requiert une migration additive contrôlée (`0007_capture_context_link`) et des contraintes `CHECK` garantissant exactement une cible non nulle par ligne. | **Recommandée comme architecture cible.** |
| **Option 3 — Tableau JSON sur `Capture`** | Stocker les UUID liés dans un `JSONField`. | Rapide à coder. | Aucune contrainte `FK/PROTECT` PostgreSQL, risques d'UUID orphelins, requêtes inverses lentes et complexes pour `VisitPublishedSnapshot` et les policies RBAC. | **Rejetée pour les liens métier.** |

### 3.3 Invariants d'intégrité à préserver avec `CaptureContextLink`

Si `CaptureContextLink` est introduite dans une migration additive dédiée (`0007`), les invariants suivants sont impératifs :
1. **Cloisonnement strict par `property_id` :** chaque cible référencée doit appartenir à la même `Property` que la `Capture` (et à la même `Visit` si la cible est une `Observation`, et au même `InspectionTemplate` si la cible est un `InspectionPoint`).
2. **Contrainte cible unique par lien (`CheckConstraint`) :** chaque ligne de `CaptureContextLink` pointe vers exactement **un** type d'objet métier (et unicité partielle par `(capture_id, cible)` pour les liens actifs afin d'éviter les doublons).
3. **Verrouillage post-publication (Option B) :** impossible d'ajouter, confirmer ou retirer un lien sur une capture rattachée à une visite `VALIDATED_SHARED` ou `ARCHIVED`.
4. **Synchronisation cohérente avec les FK primaires de `Capture` :** le lien marqué `PRIMARY` reflète (ou synchronise atomiquement) les FK directes existantes de `Capture` pour préserver 100 % de compatibilité descendante avec `media_policies.py`, `capture_services.py` et les tests `3.3A`/`3.3B`.
5. **Impact sur `VisitPublishedSnapshot` :** la projection `media_assets_payload` conserve ses clés actuelles et pourra exposer un champ additif optionnel `linked_observation_ids` / `linked_point_codes` (rétrocompatible avec les anciens snapshots grâce au fail-closed déjà en place dans `media_policies.py`).

### 3.4 Décision de séquencement T3 (Actée : Voie A)

- **Voie A retenue (T3 zéro migration, `CaptureContextLink` reporté à T3b) :** T3 s'appuie immédiatement sur `Capture` et `MediaAsset` existants (contexte primaire hérité + capture libre `OPEN` + ré-association via `link_capture_context()`), sans aucune migration PostgreSQL. L'interface encapsule l'affichage du contexte dans un composant partiel modulaire (`capture_context_badges.html`) prêt à accueillir les liens multiples `CaptureContextLink` (`0007`) lors de **T3b**.
- **Voie B (écartée pour T3) :** la migration additive `0007_capture_context_link` ne sera ni créée ni appliquée pendant T3 ; elle fera l'objet d'un mandat dédié en T3b.

---

## 4. Fondations architecturales de la mémoire d'apprentissage

Pour respecter le Principe 2 (traçabilité, réversibilité, non-confusion avec les règles métier et le fine-tuning) et le Principe 3 (étanchéité individuel / organisationnel, Loi 25), trois briques conceptuelles distinctes sont définies — **sans être créées en base dès T3** afin d'éviter toute sur-ingénierie prématurée.

### 4.1 Architecture cible des trois registres

| Registre conceptuel | Responsabilité | Clé de cloisonnement | Lien avec `Property` / PII | Révocabilité |
| --- | --- | --- | --- | --- |
| **1. Journal des propositions et décisions (`ProposalDecisionLog`)** | Tracer toute proposition d'Alma (ou suggestion de contexte) et la réponse humaine : `PROPOSED → ACCEPTED / CORRECTED / REJECTED / SUPERSEDED / REVERTED`, avec incertitude, justification et motif de correction. | `property_id` + `actor_id` (strictement `INTERNAL_ONLY`). | Oui, borné à la propriété via RBAC serveur. | Append-only pour l'audit ; la *conséquence* métier reste réversible (`REVERTED`). |
| **2. Mémoire individuelle (`StewardMemoryEntry`)** | Conserver les préférences et ajustements personnels dérivés des décisions d'un intendant (ex. terminologie favorite, raccourcis de classement, seuil de proactivité souhaité). | `user_id` (+ `property_id` optionnel vérifié dynamiquement par membership actif). | Jamais lisible par un autre intendant ; filtrage RBAC dynamique à chaque lecture. | Consultable, désactivable (`is_active=False`) ou purgeable par l'intendant. |
| **3. Mémoire organisationnelle (`OrgKnowledgePattern`)** | Capitaliser les enseignements collectifs qualifiés : ambiguïtés fréquentes entre points BSI, guides terrain enrichis, formulations types, points d'attention saisonniers. | Organisation Artefact (transverse interne). | **AUCUNE FK vers `Property`, `Visit`, `Capture`, `MediaAsset` ni `User` client.** Anonymisation vérifiée avant création. | Cycle `CANDIDATE → REVIEWED → PUBLISHED → RETIRED`, révocable à tout moment. |

### 4.2 Ce qui est préparé dès T3 (sans table IA prématurée)

Dès T3, sans ajouter de complexité inutile :
- Chaque appel à `create_capture()` et `link_capture_context()` continue d'alimenter `ActivityLog` (`CAPTURE_RECORDED`, `CAPTURE_CONTEXTUALIZED`) avec un `payload` enrichi de métadonnées propres de provenance (`context_origin`: `INHERITED_UI` | `FREE_OPEN` | `USER_REASSIGNED` | `ALMA_CONFIRMED` | `ALMA_CORRECTED`).
- Cela offre immédiatement un **historique exploitable dès la Phase 1** pour mesurer combien de captures sont prises en mode libre, combien de fois un contexte hérité est corrigé, et sur quels points BSI surviennent le plus d'ambiguïtés — **avec zéro migration et zéro dette**.

---

## 5. Intégration future d'Alma : contrat découplé et non bloquant

Lorsque les cycles `3.3D`–`3.3F` introduiront la transcription audio (STT) et les premières assistances contextuelles d'Alma, l'intégration devra obéir à quatre règles d'architecture :

1. **Protocole abstrait `AlmaContextAdvisor` :** les vues et services ARTEC ne dépendent jamais directement d'un fournisseur LLM ou d'un SDK externe. En T3 (Phase 0), un adaptateur neutre (`NoopAlmaAdvisor`) retourne une liste vide de propositions en 0 ms.
2. **Lecture strictement filtrée par les politiques ARTEC :** Alma reçoit uniquement des projections allow-list produites par les policies serveur pour l'utilisateur courant (jamais de requêtes SQL brutes ni de données d'autres propriétés).
3. **Écriture exclusivement via services métier ARTEC :** Alma n'écrit jamais directement sur `Observation`, `Capture` ou `MediaAsset`. Ses sorties sont des **propositions** (`Couche 3`) ; seule la validation humaine appelle `link_capture_context()` ou `save_grid_point_observation()`.
4. **Exécution asynchrone et résilience :** transcription et analyse s'exécutent hors du chemin critique de capture terrain. Si le service Alma est lent, hors ligne ou désactivé, la capture et la visite fonctionnent sans aucune dégradation.

---

## 6. Relations avec Nextcloud et architecture commune de voûte ARTEC / Almanak

### 6.1 Invariant non négociable : PostgreSQL reste la source de vérité opérationnelle

> **Décision structurante :** ARTEC **ne migre pas** vers Markdown ni vers Nextcloud comme source de vérité des données opérationnelles.

Pourquoi cet invariant est vital :
- Les garanties déjà construites et testées sur PostgreSQL (`PropertyMembership` temporel, anti-IDOR, verrous `SELECT ... FOR UPDATE`, `SyncOperationReceipt`, contrôle optimiste `revision`, triggers d'immuabilité `MediaAsset`, `VisitPublishedSnapshot`, `ActivityLog` append-only) **ne peuvent pas être garanties** par des fichiers Markdown éditables à la main dans un dossier synchronisé.
- Toute confusion entre **base transactionnelle** et **projection documentaire** créerait des conflits silencieux, des fuites Loi 25 et une perte de traçabilité juridique.

### 6.2 Architecture de cohabitation et mutualisation du moteur de voûte

La mutualisation avec **Almanak** a une vraie valeur stratégique, à condition de **mutualiser le moteur de voûte et les contrats transverses sans fusionner les modèles de données métier** :

```mermaid
flowchart LR
    subgraph ARTEC["ARTEC (Intendance patrimoniale)"]
        PG["PostgreSQL ARTEC (Source de vérité : Property, Visit, Observation, Capture, RBAC, Audit)"]
        SVC["Services métier Django + Policies RBAC/Loi 25"]
        PG <--> SVC
    end

    subgraph VAULT["Moteur de voûte mutualisable ARTEC / Almanak"]
        STOR["Adaptateur stockage binaire atomique (MediaStorageBackend : LocalFS / Nextcloud WebDAV)"]
        PROJ["Projecteur unidirectionnel Markdown + YAML frontmatter (cloisonné par visibilité)"]
        ENV["Conventions communes : provenance, visibilité, incertitude, cycle de propositions"]
    end

    subgraph ALMANAK["Almanak (Connaissance et compagnonnage)"]
        ALM_DB["Domaine propre Almanak (schéma et espace distincts)"]
    end

    subgraph NC["Nextcloud / Espace fichiers"]
        INT["interne-artefact/ (originaux médias + projections internes)"]
        CLI["dossier-client/ (uniquement exports issus de VisitPublishedSnapshot)"]
    end

    SVC --> STOR
    SVC -- "Projection lecture seule" --> PROJ
    STOR --> INT
    PROJ --> INT
    PROJ --> CLI
    ALM_DB --> STOR
    ALM_DB --> PROJ
    ENV -. "Contrats partagés (pas de tables fusionnées)" .-> ARTEC
    ENV -. "Contrats partagés (pas de tables fusionnées)" .-> ALMANAK
```

| Brique | Mutualisable ARTEC / Almanak ? | Modalité recommandée |
| --- | --- | --- |
| **Stockage binaire & WebDAV (`MediaStorageBackend`)** | **Oui (fort levier).** | Librairie / contrat commun : staging atomique, vérification SHA-256, anti-traversée de chemin, nettoyage des `.part` orphelins, adaptateur `NextcloudWebDAV`. |
| **Projection Markdown + YAML frontmatter** | **Oui (fort levier).** | Moteur de rendu unidirectionnel idempotent générant des fichiers lisibles (Obsidian, Nextcloud, agents) à partir de DTO typés, en respectant le cloisonnement `interne-artefact/` vs `dossier-client/`. |
| **Conventions de provenance & propositions IA** | **Oui (standard logique).** | Vocabulaire commun (`provenance`, `confidence`, `uncertainty_band`, `decision`, `occurred_at`) facilitant le travail d'Alma sur les deux écosystèmes sans coupler leurs bases. |
| **Modèle de données opérationnel** | **Non (séparation stricte).** | ARTEC garde ses tables patrimoniales PostgreSQL ; Almanak garde son propre modèle et son propre namespace. Aucune base unique hybride. |
| **Flux retour Markdown → PostgreSQL** | **Non en écriture directe.** | Les fichiers projetés dans Nextcloud sont **en lecture seule vis-à-vis de la vérité ARTEC** ; tout import éventuel depuis un document externe doit passer par une importation explicite, validée et journalisée. |

---

## 7. Décisions architecturales (ADR pré-T3) et conséquences

| ID | Décision proposée | Statut | Conséquences positives | Points de vigilance / Coût |
| --- | --- | --- | --- | --- |
| **ADR-01** | **Maintenir PostgreSQL comme unique source de vérité opérationnelle** et cantonner Nextcloud/Markdown au stockage binaire (`MediaStorageBackend`) et à la projection unidirectionnelle. | **Acté** | Préserve RBAC, triggers, snapshots, idempotence et conformité Loi 25. | Nécessite de documenter clairement pour l'équipe que les fichiers Nextcloud projetés ne doivent pas être édités pour modifier ARTEC. |
| **ADR-02** | **Réutiliser intégralement `Capture`, `MediaAsset`, `capture_services.py` et les 5 endpoints `3.3B`** en ajoutant uniquement les vues HTTP/HTMX manquantes de création/liaison de `Capture` et un helper idempotent `create_or_replay_capture()`. | **Acté** | Zéro duplication, sécurité CSRF/anti-IDOR/magic-bytes déjà prouvée par 132 tests. | Le client JS T3 lit le jeton CSRF via DOM (`data-csrf-token`) afin de préserver intact `CSRF_COOKIE_HTTPONLY = True`. |
| **ADR-03** | **Lancer T3 sans migration (Voie A)** sur les FK primaires existantes de `Capture`, et reporter la table additive `CaptureContextLink` (`0007`) à **T3b**. | **Acté (Voie A)** | Accélère la livraison terrain T3 sans risque schéma ; préserve un design propre vers le multi-cibles. | Le rattachement simultané d'une même capture à ≥ 2 points BSI est reporté à T3b. |
| **ADR-04** | **Utiliser `ActivityLog` (`payload.context_origin`) dès T3** comme première trace de provenance (`CaptureContextOrigin`), et différer les tables `ProposalDecisionLog` / `StewardMemoryEntry` / `OrgKnowledgePattern` à l'arrivée d'Alma (`3.3E`). | **Acté** | Évite la sur-ingénierie de tables vides dans le MVP tout en collectant déjà la télémétrie réelle d'usage. | Standardiser dès T3 les valeurs de `CaptureContextOrigin` dans le payload `ActivityLog`. |
| **ADR-05** | **Séparer structurellement la mémoire individuelle (`user_id`) et la mémoire organisationnelle (zéro FK vers `Property`/`Capture`/`User` client) avec qualification humaine obligatoire.** | **Acté** | Garantit *by design* l'impossibilité de fuite PII ou de diffusion automatique d'une correction individuelle. | Exige un flux humain de qualification/anonymisation avant publication organisationnelle. |
| **ADR-06** | **Encapsuler toute interaction future d'Alma derrière `AlmaContextAdvisor` (`NoopAlmaAdvisor` en T3).** | **Acté** | Zéro couplage LLM en T3, testabilité totale, activation progressive par feature flag et kill-switch. | Maintenir une discipline de contrat DTO strict entre `inspections` et le futur module `alma`. |
| **ADR-07** | **Ouvrir la configuration d'environnement HTTPS (`DJANGO_ALLOWED_HOSTS` en `dev.py`, `DJANGO_CSRF_TRUSTED_ORIGINS`, `DJANGO_USE_X_FORWARDED_PROTO`)** pour les essais sur téléphone réel derrière reverse-proxy TLS, sans affaiblir `CSRF_COOKIE_HTTPONLY`. | **Acté** | Permet `MediaRecorder` et `crypto.subtle` sur iOS/Android réel sans bricolage non sécurisé ni `403 CSRF`. | Les essais terrain mobiles exigent l'utilisation effective du point d'entrée HTTPS préparé avant validation finale. |

---

## 8. Synthèse méthodologique : Faits, Hypothèses et Décisions actées

- **Faits constatés :**
  - L'essentiel du moteur de capture, de stockage abstrait, d'upload résumable 3 phases, de streaming `Range`, d'idempotence, de permissions RBAC et de contexte collant mobile est déjà implémenté et couvert par 132 tests PostgreSQL verts.
  - La vérification finale du code a permis de verrouiller 4 points critiques avant T3 : `CSRF_COOKIE_HTTPONLY = True`, configuration HTTPS en `base.py`/`dev.py`, idempotence `client_sync_id` sur `Capture` et paramètre optionnel `context_origin` dans `capture_services.py`.
- **Hypothèses :**
  - Un point d'entrée HTTPS (reverse-proxy TLS local ou staging) sera activé avant la séance de validation sur téléphone réel.
  - La convergence ARTEC/Almanak vise une mutualisation d'infrastructure de voûte et de standards d'agents, pas une fusion des bases de données métier.
- **Décisions actées pour l'exécution :**
  - **Voie A** retenue (0 migration en T3 ; `CaptureContextLink` en T3b) — formalisée dans [mandat-execution-t3-capture.md](mandat-execution-t3-capture.md).
  - Contrats de mutualisation de voûte (`MediaStorageBackend`, projecteur Markdown+YAML unidirectionnel, enveloppe commune de provenance) et schéma cible `CaptureContextLink` prêts à soumettre à **Steve**.
