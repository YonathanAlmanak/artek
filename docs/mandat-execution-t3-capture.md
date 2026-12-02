# ARTEC — Mandat d'exécution définitif : Cycle 3.3C, Tranche 3 (Capture multimédia terrain Seamless)

> **Statut :** Prêt pour exécution — **EN ATTENTE D'AUTORISATION EXPLICITE DE DÉMARRAGE**  
> **Cycle / Tranche :** Cycle 3.3C — Tranche 3 (Capture multimédia terrain Seamless)  
> **Voie retenue :** **Voie A — 0 migration PostgreSQL en T3** (`CaptureContextLink` officiellement reporté à **T3b**)  
> **Méthodologie obligatoire :** TDD strict `RED → GREEN → REFACTOR` sur PostgreSQL  
> **Documents de référence validés :** [doctrine-seamless-alma.md](doctrine-seamless-alma.md) • [architecture-contexte-memoire.md](architecture-contexte-memoire.md) • [cadrage-technique-t3-capture.md](cadrage-technique-t3-capture.md) • [08-METHODOLOGIE-TDD.md](08-METHODOLOGIE-TDD.md)

---

## 1. Vérification de compatibilité des huit décisions pré-T3

Les 8 orientations retenues ont été vérifiées directement face au code existant (`apps/inspections/*`, `apps/accounts/policies.py`, `config/settings/*`, `templates/*`) et aux documents fondateurs : **compatibilité 100 % confirmée**, sans remise en cause d'aucun livrable `3.2x`, `3.3A`, `3.3B` ni `3.3C` (T1–T2).

| # | Décision validée | Compatibilité vérifiée avec l'existant | Point d'attention intégré au mandat |
| --- | --- | --- | --- |
| **1** | **Voie A (0 migration en T3 ; `CaptureContextLink` reporté à T3b)** | **Compatible.** `Capture` et `MediaAsset` (`sort_order`, `CaptureKind`, `CaptureStatus`, `client_sync_id`, `revision`) couvrent déjà les 5 modalités et la capture libre `OPEN`. | Composant UI modulaire `capture_context_badges.html` prêt pour les liens multiples en T3b ; contrôle `makemigrations --check --dry-run` obligatoire (`No changes detected`). |
| **2** | **HTTPS préparé avant validation sur téléphone réel** | **Compatible avec ajustement ciblé.** `config/settings/dev.py` écrase actuellement `ALLOWED_HOSTS` en dur et `base.py` ne lit ni `DJANGO_CSRF_TRUSTED_ORIGINS` ni `SECURE_PROXY_SSL_HEADER`. | Ouverture propre par variables d'environnement dans `base.py`, `dev.py` et `.env.example` (défauts inchangés en local). |
| **3** | **PostgreSQL demeure source de vérité opérationnelle** | **100 % conforme** aux modèles, triggers `MediaAsset`, `VisitPublishedSnapshot` et `ActivityLog` append-only. | Zéro dépendance Markdown/Nextcloud en T3. |
| **4** | **`NoopAlmaAdvisor` en T3, sans dépendance IA** | **100 % compatible.** Aucune dépendance ajoutée à `requirements.txt`. | Création de `apps/inspections/alma_advisor.py` (protocole + adaptateur `Noop` renvoyant `[]`) + bloc UI conditionnel dormant. |
| **5** | **Séparation stricte mémoire individuelle / connaissance organisationnelle + qualification humaine** | **100 % conforme** à la doctrine validée. | En T3 (Phase 0), seule la provenance structurée (`CaptureContextOrigin`) est consignée dans `ActivityLog.payload` (`INTERNAL_ONLY`) ; aucune table mémoire prématurée. |
| **6** | **Réutilisation des services `3.3A` et protocole `3.3B` sans duplication** | **100 % compatible.** Les 5 endpoints `3.3B` dans `api_views.py` et `capture_services.py` sont réutilisés tels quels. | Ajout uniquement de 3 routes fines de gestion `Capture` (`capture_views.py`) + un helper idempotent `create_or_replay_capture()`. |
| **7** | **Sécurité : `INTERNAL_ONLY`, RBAC, anti-IDOR, CSRF, visites verrouillées** | **Compatible avec précaution CSRF vérifiée.** `config/settings/base.py` impose `CSRF_COOKIE_HTTPONLY = True`. | Conserver `CSRF_COOKIE_HTTPONLY = True` intact : lire le jeton CSRF depuis le DOM (`data-csrf-token`) et l'envoyer via `X-CSRFToken`. Isolation totale de la vue propriétaire. |
| **8** | **TDD strict `RED → GREEN → REFACTOR` sur PostgreSQL** | **100 % aligné** avec les 132 tests verts existants. | Exécution structurée en 5 incréments TDD atomiques (section 3). |

---

## 2. Spécifications techniques fermées (ambiguïtés levées avant codage)

Toutes les zones d'ombre techniques relevées lors de l'audit du code sont tranchées de manière univoque :

1. **CSRF sans affaiblir `CSRF_COOKIE_HTTPONLY = True` :**  
   Le conteneur authentifié de la barre de capture (`capture_action_bar.html`) porte `data-csrf-token="{{ csrf_token }}"`. `static/js/field_capture.js` lit ce jeton (jamais `document.cookie`) et positionne `X-CSRFToken` sur chaque `POST` / `PUT` vers T3 et `3.3B`. Zéro `@csrf_exempt`.
2. **Idempotence `client_sync_id` sur `Capture` (`create_or_replay_capture`) :**  
   La table `Capture` possède une contrainte unique globale `uniq_capture_client_sync_id`. Pour absorber les coupures réseau juste après la création de capture sans casser `create_capture()` existant (`3.3A`) :
   - Si `client_sync_id` est absent → délégation directe à `create_capture()`.
   - Si `client_sync_id` existe déjà sur la **même propriété**, la **même visite** et le **même `capture_kind`** → retour idempotent `(existing_capture, created=False)` (`200 OK`, 0 doublon `Capture`, 0 doublon `ActivityLog`).
   - Si `client_sync_id` existe sur une **autre propriété** ou avec une visite / un type différent → `SyncConflictError(code="CLIENT_SYNC_ID_CONFLICT")` → HTTP `409` sans divulguer aucune information de l'autre propriété (anti-IDOR strict).
3. **Provenance `CaptureContextOrigin` dans `ActivityLog.payload` (zéro migration) :**  
   Un `StrEnum CaptureContextOrigin` (`INHERITED_UI`, `FREE_OPEN`, `USER_REASSIGNED`, `ALMA_CONFIRMED`, `ALMA_CORRECTED`) est ajouté dans `capture_services.py`. Les fonctions `create_capture()` et `link_capture_context()` acceptent un paramètre optionnel `context_origin: str | None = None` (défaut `None` → 100 % rétrocompatible avec les tests `3.3A`/`3.3B`). Lorsqu'il est renseigné, `payload["context_origin"]` est consigné dans `ActivityLog`.
4. **Contrat HTTP bimodal sur `POST /visits/<uuid:visit_id>/captures/` :**
   - **Requête JSON (`application/json`)** — flux Photo / Rafale / Audio / Vidéo / Mixte : valide les UUID, `capture_kind`, `client_captured_at` (via `_validate_client_timestamp`, tolérance `+5 min` → `409 CLOCK_SKEW`), dérive `building = space.building` si `space` fourni, appelle `create_or_replay_capture()` et renvoie JSON (`201 Created` ou `200 OK` replay) `{capture_id, revision, status, capture_kind, client_sync_id, replayed}`.
   - **Requête Form / HTMX (`capture_kind=TEXT`)** — tiroir Note texte rapide : exige `raw_text.strip()` non vide (`422` avec message clair en français si vide), crée la capture en `INTERNAL_ONLY` et renvoie le fragment HTML du fil captures actualisé + compteur OOB (`200 OK`).
5. **Contrat `POST /visits/<uuid:visit_id>/captures/<uuid:capture_id>/link/` :**
   - Exige `expected_revision` (entier ≥ 1) et appelle `link_capture_context(..., context_origin=CaptureContextOrigin.USER_REASSIGNED)`.
   - Dérive automatiquement `building = space.building` lorsqu'un espace est sélectionné, et remet `building = None` lorsque toutes les cibles sont vidées (retour réversible à `CaptureStatus.OPEN`).
   - Retourne `200 OK` (fragment `capture_card.html` + compteur `OPEN` OOB), `409` (`REVISION_CONFLICT`, rendu proprement grâce au listener HTMX `409/422` déjà présent dans `base.html`) ou `422` (`ValidationError`, ex. visite verrouillée).
6. **Cloisonnement strict Intendant vs Propriétaire :**
   - Sur `visit_detail_view`, les captures internes, la barre de capture et `static/js/field_capture.js` ne sont **jamais** chargés lorsque `is_steward_view` est faux.
   - Sur `visit_detail.html` et `point_detail.html`, la barre mobile surcharge `{% block mobile_bottom_nav %}` **uniquement** si `is_steward_view and can_conduct_visit` (visite non verrouillée `VALIDATED_SHARED` / `ARCHIVED`).
   - Les endpoints `GET /visits/<id>/captures/`, `POST /visits/<id>/captures/` et `POST /visits/<id>/captures/<cap_id>/link/` appliquent systématiquement `_require_steward_visit_edit` (`PERM_CONDUCT_VISIT` + `can_view_internal_notes`) et renvoient `403` aux propriétaires, occupants, fournisseurs et intendants non habilités.
7. **Configuration HTTPS terrain (`config/settings/base.py`, `dev.py`, `.env.example`) :**
   - `base.py` lit `CSRF_TRUSTED_ORIGINS = env.list("DJANGO_CSRF_TRUSTED_ORIGINS", default=[])` et active `SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")` uniquement lorsque `DJANGO_USE_X_FORWARDED_PROTO=True`.
   - `dev.py` conserve `["localhost", "127.0.0.1", "0.0.0.0"]` par défaut tout en fusionnant les hôtes déclarés dans `DJANGO_ALLOWED_HOSTS`.

---

## 3. Plan d'exécution en cinq incréments TDD (`RED → GREEN → REFACTOR`)

Chaque incrément respecte rigoureusement le cycle : **1) Écrire les tests comportementaux → 2) Constater RED pour la bonne raison → 3) Implémenter le minimum GREEN → 4) Refactoriser sans changer le comportement → 5) Vérifier la non-régression sur PostgreSQL.**

Tous les nouveaux tests T3 résident dans le fichier dédié `apps/inspections/tests/test_capture_ui_tranche3_33c.py`.

### Incrément T3.1 — Services de capture idempotents, provenance, `NoopAlmaAdvisor` et configuration HTTPS
- **Tests RED :**
  - `create_or_replay_capture()` : création initiale (`created=True`), rejeu idempotent sur même `client_sync_id` + même propriété/visite/type (`created=False`, 0 doublon `Capture`, 0 doublon `ActivityLog`), conflit `CLIENT_SYNC_ID_CONFLICT` anti-IDOR si même `client_sync_id` sur autre propriété ou visite/type différent.
  - `context_origin` consigné dans `ActivityLog.payload` sur `create_capture()` (`INHERITED_UI`, `FREE_OPEN`) et `link_capture_context()` (`USER_REASSIGNED`) ; rejet `ValidationError` sur valeur inconnue ; rétrocompatibilité totale quand `context_origin=None`.
  - `NoopAlmaAdvisor.propose_for_capture(...)` renvoie `[]` sans erreur ni appel externe.
  - Chargement sécurisé des réglages `DJANGO_CSRF_TRUSTED_ORIGINS` et `DJANGO_USE_X_FORWARDED_PROTO`.
- **Implémentation GREEN :** `apps/inspections/capture_services.py`, `apps/inspections/alma_advisor.py`, `config/settings/base.py`, `config/settings/dev.py`, `.env.example`.
- **Vérification :** `pytest apps/inspections/tests/test_capture_ui_tranche3_33c.py apps/inspections/tests/test_capture_media_33a.py apps/inspections/tests/test_media_upload_sync_33b.py`.

### Incrément T3.2 — Endpoints HTTP/HTMX de création et de rattachement de captures (`OPEN` / ambiguës)
- **Tests RED :**
  - `POST /visits/<id>/captures/` (Form/HTMX `TEXT`) : héritage complet depuis point avec observation (`LINKED`), depuis point sans observation (`CONTEXTUALIZED`), depuis visite avec espace (`CONTEXTUALIZED`, `building` dérivé de `space.building`), en mode libre (`OPEN`, `context_origin=FREE_OPEN`) ; rejet `422` si `raw_text` vide/espaces.
  - `POST /visits/<id>/captures/` (JSON `PHOTO`/`AUDIO`/`VIDEO`) : `201 Created`, replay idempotent `200 OK`, `409 CLIENT_SYNC_ID_CONFLICT`, `409 CLOCK_SKEW` (+10 min futur), `422` visite verrouillée (`VALIDATED_SHARED` / `ARCHIVED`).
  - `GET /visits/<id>/captures/` : filtrage `?status=OPEN` et `?point_code=C03`.
  - `POST /visits/<id>/captures/<cap_id>/link/` : rattachement `OPEN → CONTEXTUALIZED → LINKED`, détachement réversible `LINKED → OPEN` (avec `building=None`), `409 REVISION_CONFLICT` si `expected_revision` obsolète (zéro écrasement silencieux), rejet `422` si entité d'une autre propriété ou visite verrouillée.
- **Implémentation GREEN :** `apps/inspections/forms.py` (`CaptureTextForm`, `CaptureLinkContextForm`), `apps/inspections/capture_views.py`, `apps/inspections/urls.py`, templates partiels `visit_captures_section.html`, `capture_card.html`, `capture_context_badges.html`.
- **Vérification :** tests ciblés T3.1 + T3.2 verts.

### Incrément T3.3 — Flux multimédia de bout en bout (Photo, Rafale ordonnée, Audio, Vidéo) et reprise sur `3.3B`
- **Tests RED :**
  - Photo unique : `POST /visits/<id>/captures/` → `POST /api/media/uploads/init/` → `PUT /chunks/` → `POST /finalize/` → `GET /media/<id>/stream/` (`200`) + rendu galerie `GET /visits/<id>/captures/` avec miniature sécurisée et badge `🔒 Interne`.
  - Rafale photo : 1 seule `Capture(PHOTO)` + 3 `MediaAsset` (`sort_order` 0, 1, 2) restitués dans l'ordre exact sous une carte regroupée « 3 photos ».
  - Interruption & reprise : coupure après chunk 1 → `GET /api/media/uploads/<session_id>/` retourne `expected_offset` → reprise chunk 2 → `finalize` → 1 seul `MediaAsset` et 1 seul `SyncOperationReceipt`.
  - Audio (`audio/webm` et `audio/mp4`) & Vidéo (`video/mp4`) : rendu des lecteurs natifs `<audio>` / `<video>` pointant sur `/media/<id>/stream/` avec support `Range` (`206 Partial Content`).
- **Implémentation GREEN :** `static/js/field_capture.js` (module autonome sans dépendance externe : SHA-256 `crypto.subtle`, Photo, Rafale, `MediaRecorder` multi-MIME avec fallback fichier + gestion `visibilitychange`, Vidéo chunkée, reprise `expected_offset` + backoff, lecture `data-csrf-token`) et finalisation de `capture_card.html`.
- **Vérification :** tests ciblés T3.1–T3.3 verts.

### Incrément T3.4 — Barre d'action mobile au pouce (`visit_detail` & `point_detail`) et point d'accroche Alma (`Noop`)
- **Tests RED :**
  - Sur `visit_detail.html` (intendant habilité, visite active) : présence de la barre de capture au pouce (5 actions `Photo`, `Rafale`, `Audio`, `Vidéo`, `Note`, puce contexte, interrupteur `Hérité / Libre`, `data-csrf-token`, inclusion `field_capture.js`) et de la section « Captures de la visite » avec compteur `OPEN`.
  - Sur `point_detail.html` (intendant habilité, visite active) : présence de la barre héritant automatiquement `(visit, space/building, point, observation)` et des captures déjà rattachées au point.
  - Visite verrouillée (`VALIDATED_SHARED` / `ARCHIVED`) : barre de capture et formulaires de liaison absents.
  - Vue Propriétaire sur `visit_detail.html` : aucune capture `INTERNAL_ONLY`, aucune barre de capture, aucun chargement de `field_capture.js`.
  - Emplacement Alma dormant : aucun bloc parasite visible lorsque `NoopAlmaAdvisor` renvoie `[]`.
- **Implémentation GREEN :** `templates/inspections/partials/capture_action_bar.html`, enrichissement de `visit_detail_view` et `visit_point_detail_view` dans `apps/inspections/views.py`, intégration dans `templates/inspections/visit_detail.html` et `templates/inspections/point_detail.html`, recompilation CSS via `npm run build:css`.
- **Vérification :** tests ciblés T3.1–T3.4 + `test_field_ui_tranche1_33c.py` + `test_observations_tranche2_33c.py`.

### Incrément T3.5 — Durcissement sécurité (RBAC, anti-IDOR, CSRF réel) et portes de clôture complètes
- **Tests RED :**
  - Matrice d'accès stricte sur les 3 endpoints T3 (`GET /captures/`, `POST /captures/`, `POST /captures/<id>/link/`) et sur le streaming `/media/<id>/stream/` : anonyme (`302`/`401`), propriétaire (`403`), occupant (`403`), fournisseur (`403`), intendant d'une autre propriété (`403`), tentative de liaison d'une capture d'une autre visite/propriété (`403`/`404`).
  - Protection CSRF réelle (`Client(enforce_csrf_checks=True)`) : rejet `403` sans jeton sur tous les `POST` T3 et `POST`/`PUT` `3.3B`, succès avec `X-CSRFToken`.
  - Garanties `INTERNAL_ONLY` : 100 % des `Capture` et `MediaAsset` créés via T3 naissent `INTERNAL_ONLY` même si un champ `visibility=OWNER_VISIBLE` est injecté dans la requête HTTP (champ ignoré/refusé).
- **Portes de qualité obligatoires avant clôture T3 :**
  1. Suite complète PostgreSQL : `pytest` (132 tests existants + tous les nouveaux tests T3 — 0 échec, 0 skip injustifié).
  2. Qualité statique : `ruff check .` (0 erreur).
  3. Intégrité Django : `python manage.py check` (0 issue).
  4. **Preuve Voie A (0 migration) :** `python manage.py makemigrations --check --dry-run` → `No changes detected`.
  5. Assets CSS à jour : `npm run build:css` exécuté sans erreur.

---

## 4. Cartographie précise des fichiers applicatifs pour T3

### A. Fichiers applicatifs existants à modifier pendant T3 (10 fichiers)

> **Vigilance Git :** les 5 fichiers marqués **[T2]** contiennent actuellement les modifications Tranche 2 non encore committées dans le working tree. Il est vivement recommandé de committer T2 avant d'engager T3 afin d'isoler proprement les diffs.

| # | Fichier | Nature de la modification en T3 | État T2 |
| --- | --- | --- | --- |
| 1 | `config/settings/base.py` | Lecture optionnelle de `DJANGO_CSRF_TRUSTED_ORIGINS` et `DJANGO_USE_X_FORWARDED_PROTO` (`SECURE_PROXY_SSL_HEADER`). | Propre |
| 2 | `config/settings/dev.py` | Étendre `ALLOWED_HOSTS` depuis `DJANGO_ALLOWED_HOSTS` sans écraser les valeurs locales par défaut. | Propre |
| 3 | `.env.example` | Documenter les 2 variables HTTPS optionnelles (`DJANGO_CSRF_TRUSTED_ORIGINS`, `DJANGO_USE_X_FORWARDED_PROTO`). | Propre |
| 4 | `apps/inspections/capture_services.py` | Ajouter `CaptureContextOrigin`, paramètre optionnel `context_origin` sur `create_capture` / `link_capture_context`, et helper idempotent `create_or_replay_capture()`. | Propre |
| 5 | `apps/inspections/forms.py` | Ajouter `CaptureTextForm` et `CaptureLinkContextForm` (zéro altération des formulaires T1/T2). | **[T2]** |
| 6 | `apps/inspections/urls.py` | Monter les 2 motifs d'URL vers `capture_views.py` (`/visits/<uuid:visit_id>/captures/` et `/visits/<uuid:visit_id>/captures/<uuid:capture_id>/link/`). | **[T2]** |
| 7 | `apps/inspections/views.py` | Enrichir le contexte de `visit_detail_view` (côté intendant uniquement) et `visit_point_detail_view` (captures visibles, `can_conduct_visit`, `spaces`, propositions `NoopAlmaAdvisor`). | **[T2]** |
| 8 | `templates/inspections/visit_detail.html` | Inclure `visit_captures_section.html`, surcharger `{% block mobile_bottom_nav %}` avec `capture_action_bar.html` (si intendant & non verrouillée), charger `field_capture.js` (côté intendant uniquement). | **[T2]** |
| 9 | `templates/inspections/point_detail.html` | Inclure le fil des captures du point, surcharger `{% block mobile_bottom_nav %}` avec `capture_action_bar.html` (si non verrouillée), charger `field_capture.js`. | **[T2]** |
| 10 | `static/css/app.css` | Recompilation Tailwind générée par `npm run build:css` après ajout des nouveaux partials. | Propre |

### B. Nouveaux fichiers applicatifs à créer pendant T3 (8 fichiers)

| # | Nouveau fichier | Responsabilité |
| --- | --- | --- |
| 1 | `apps/inspections/alma_advisor.py` | Protocole `AlmaContextAdvisor`, DTO `ContextProposal` et implémentation neutre `NoopAlmaAdvisor` (Phase 0). |
| 2 | `apps/inspections/capture_views.py` | Vues HTTP/HTMX/JSON dédiées aux captures terrain (`visit_captures_view`, `visit_capture_link_view`) — garde `views.py` compact et modulaire. |
| 3 | `static/js/field_capture.js` | Client JS léger (0 dépendance externe) : contexte hérité / libre, Photo, Rafale ordonnée, Audio `MediaRecorder` + fallback, Vidéo chunkée, calcul SHA-256 `crypto.subtle`, appels résumables `3.3B`, reprise en session, CSRF via DOM. |
| 4 | `templates/inspections/partials/capture_action_bar.html` | Barre d'action fixe au pouce (5 modalités + puce contexte + bascule `Hérité/Libre` + tiroirs Note / Audio / Rafale + indicateur de transfert). |
| 5 | `templates/inspections/partials/visit_captures_section.html` | Fil des captures de la visite avec filtres (`Toutes`, `À rattacher`, `Rattachées`) et compteur `OPEN` OOB. |
| 6 | `templates/inspections/partials/capture_card.html` | Carte capture (rafale groupée, aperçu image/lecteur audio/vidéo via `/media/<id>/stream/`, badge `🔒 Interne`, formulaire de rattachement inline, bloc dormant Alma). |
| 7 | `templates/inspections/partials/capture_context_badges.html` | Rendu isolé des puces de contexte (prêt pour les liens multiples `CaptureContextLink` en T3b). |
| 8 | `apps/inspections/tests/test_capture_ui_tranche3_33c.py` | Suite complète TDD des 5 incréments sur PostgreSQL. |

### C. Fichiers explicitement INTOUCHÉS pendant T3

- `apps/inspections/models.py` *(zéro modification de modèle — Voie A)*
- `apps/inspections/migrations/*` *(zéro migration créée ou modifiée — Voie A)*
- `apps/inspections/api_views.py`, `media_upload_services.py`, `media_storage.py`, `media_policies.py`, `policies.py`, `sync.py` *(socle `3.2C`/`3.3A`/`3.3B` réutilisé sans modification)*
- `apps/properties/*`, `apps/accounts/*`, `apps/timeline/*`, `templates/base.html` *(zéro régression transversale)*
- `requirements.txt`, `package.json` *(zéro ajout de dépendance)*

---

## 5. Risques résiduels et plans d'atténuation

| Risque résiduel | Probabilité / Impact | Atténuation prévue |
| --- | --- | --- |
| **1. Mélanges de diffs avec Tranche 2 non committée** | Moyen / Lisibilité revue | Committer séparément Tranche 2 + docs pré-T3 avant le premier commit T3 ; isoler les nouvelles vues dans `capture_views.py`. |
| **2. Tests sur téléphone réel lancés en HTTP non chiffré (`http://192.168.x.x`)** | Élevé si non préparé / Blocage `MediaRecorder` + `crypto.subtle` | Ne valider les essais multimédias téléphone réel qu'à travers un reverse-proxy HTTPS (ex. Caddy local / Tailscale Serve / staging HTTPS) avec `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS` et `DJANGO_USE_X_FORWARDED_PROTO=True`. Message explicite côté JS si exécuté hors contexte sécurisé. |
| **3. Particularités iOS Safari (`MediaRecorder` `audio/mp4`, photos `HEIC`, `playsinline`)** | Moyen / Erreur MIME ou affichage miniature | Négociation ordonnée des MIME compatibles `ALLOWED_MIME_EXTENSIONS_BY_KIND` (`audio/webm` puis `audio/mp4`), fallback `<input type="file" accept="audio/*">`, attribut `playsinline` sur `<video>`, tests dédiés sur vrai téléphone iOS et/ou Android. Note : sur certains navigateurs desktop/Android, une photo `.heic` téléversée depuis iOS peut nécessiter un lien « Ouvrir » si le navigateur ne décode pas HEIC nativement (les miniatures dérivées JPEG arriveront ultérieurement). |
| **4. Fermeture complète du navigateur ou perte d'onglet hors réseau avant fin d'envoi** | Moyen / Perte d'un upload non finalisé avant T4 | Limite documentée de T3 (reprise garantie **en session ouverte** via `GET /api/media/uploads/<id>/` ; garde `beforeunload` si transfert actif). La persistance durable inter-sessions (IndexedDB/OPFS + `sync_visit_batch`) est le périmètre exact de **T4**. |
| **5. Saturation mémoire mobile sur vidéo volumineuse lors du calcul SHA-256** | Faible-Moyen / Ralentissement mobile | Limite serveur `150 Mio` vérifiée avant lecture ; conseil discret « Vidéo courte recommandée » ; lecture/hachage contrôlé avec message clair si le fichier dépasse la limite. |
| **6. Besoin ponctuel de lier une capture à plusieurs points BSI avant T3b** | Faible / Contournement temporaire | En Voie A, le contexte primaire est modifiable et le champ `raw_text` permet de noter les points secondaires ; `CaptureContextLink` (`0007`) est déjà spécifié pour T3b sans refonte UI. |

---

## 6. Conditions de validation terrain avant clôture de T3

La Tranche 3 ne sera considérée comme **entièrement validée** qu'une fois ces **trois paliers** franchis :

### Palier 1 — Validation automatisée (bloquant)
- [ ] `pytest` 100 % vert sur PostgreSQL (132 tests existants + suite complète `test_capture_ui_tranche3_33c.py`).
- [ ] `ruff check .` → 0 erreur.
- [ ] `python manage.py check` → 0 avertissement bloquant.
- [ ] `python manage.py makemigrations --check --dry-run` → `No changes detected` (preuve Voie A).
- [ ] `npm run build:css` → CSS généré proprement.

### Palier 2 — Préparation de l'environnement HTTPS d'essai mobile (bloquant avant Palier 3)
- [ ] Point d'entrée HTTPS opérationnel devant Django (reverse-proxy TLS local type Caddy / Tailscale Serve, ou instance staging HTTPS).
- [ ] Variables configurées : `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS=https://<hote>`, `DJANGO_USE_X_FORWARDED_PROTO=True`.
- [ ] Connexion authentifiée vérifiée sur téléphone réel (`https://<hote>/connexion/`) sans erreur `400` ni `403 CSRF`.

### Palier 3 — Protocole d'essais terrain sur téléphone réel (iOS Safari et/ou Android Chrome en HTTPS)
- [ ] **Photo unique** depuis `point_detail.html` : déclenchement 1 tap, héritage automatique du point et de l'espace, aperçu immédiat via `/media/<id>/stream/`, badge `🔒 Interne`.
- [ ] **Rafale photo (3+ photos)** : 1 seule `Capture` créée, affichage ordonné (`0, 1, 2`), progression lisible.
- [ ] **Note audio (`MediaRecorder`)** : enregistrement 10–15 s, pause/reprise, sauvegarde, relecture fluide via `<audio controls>` (`206 Partial Content`).
- [ ] **Vidéo courte** : capture native, envoi chunké avec barre de progression, simulation d'une micro-coupure réseau (mode avion bref ou bascule Wi-Fi) puis **reprise sans doublon**.
- [ ] **Note texte rapide** : saisie en 1 tap dans le tiroir, apparition immédiate dans le fil.
- [ ] **Capture libre (`OPEN`) & rattachement** : bascule 1 tap `Libre`, sauvegarde sans erreur, visibilité dans le filtre « À rattacher », rattachement en 2 gestes vers un point BSI ou un espace.
- [ ] **Étanchéité confidentialité** : vérification sur un compte **Propriétaire** que zéro capture `INTERNAL_ONLY`, zéro média brouillon et aucune barre de capture n'apparaissent.

---

## 7. Porte d'autorisation

**Aucun développement de la Tranche 3 n'a commencé.**  
Conformément à la gouvernance ARTEC, le démarrage de l'Incrément T3.1 requiert une **autorisation explicite** (et, idéalement en amont, le commit séparé des travaux Tranche 2 et des documents de cadrage pré-T3).
