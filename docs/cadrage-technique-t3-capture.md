# ARTEC — Cahier de cadrage technique — Cycle 3.3C, Tranche 3 (Capture multimédia terrain Seamless)

> **Statut :** Cahier de cadrage technique finalisé et verrouillé (Voie A actée, ambiguïtés fermées) — **développement T3 NON démarré** (soumis à autorisation explicite)  
> **Portée :** Périmètre détaillé de la Tranche 3 du Cycle 3.3C (interface de capture multimédia mobile-first branchée sur les services `3.3A` et `3.3B`, **zéro migration**)  
> **Méthode obligatoire lors de l'exécution future :** TDD strict `RED → GREEN → REFACTOR` sur PostgreSQL  
> **Documents liés :** [doctrine-seamless-alma.md](doctrine-seamless-alma.md) • [architecture-contexte-memoire.md](architecture-contexte-memoire.md) • [mandat-execution-t3-capture.md](mandat-execution-t3-capture.md) • [cadrage-ux-mvp.md](cadrage-ux-mvp.md) • [08-METHODOLOGIE-TDD.md](08-METHODOLOGIE-TDD.md)

---

## 1. Objectif produit de la Tranche 3

Rendre pleinement praticable, sur téléphone mobile et d'une seule main, la capture multimédia **Seamless** pendant une visite BSI :

- **Capturer sans friction** : photo unique, rafale photo, audio, vidéo courte et note texte rapide.
- **Hériter automatiquement du contexte actif** (propriété, visite, bâtiment/espace, point d'inspection, observation) avec bascule en un geste vers une **capture libre (`OPEN`)**.
- **Téléverser de manière fiable et résumable** en réutilisant intégralement le socle `3.3A` + `3.3B` déjà livré (zéro duplication de sécurité ni de logique de stockage).
- **Préparer proprement Alma et l'apprentissage** (Phase 0 déterministe : aucune dépendance IA, mais provenance journalisée et points d'accroche prêts).

---

## 2. Frontière stricte : Ce qui entre en T3 vs Tranches ultérieures

Pour protéger la vélocité du MVP et éviter toute dérive de périmètre, la ligne de partage est tracée sans ambiguïté :

| Capacité | **Tranche 3 (IN SCOPE)** | **Tranches ultérieures (OUT OF SCOPE T3)** |
| --- | --- | --- |
| **Barre de capture mobile au pouce** | Oui — sur `visit_detail.html` et `point_detail.html` (intendant habilité, visite non verrouillée). | — |
| **5 modalités : Photo, Rafale, Audio, Vidéo, Texte** | Oui — capture native/Web + envoi vers `create_capture()` et protocole 3 phases `3.3B`. | Compression/transcodage serveur avancé (post-MVP). |
| **Héritage automatique du contexte + Capture libre (`OPEN`)** | Oui — héritage du contexte courant (`visit`, `building`, `space`, `inspection_point`, `observation`) + bascule 1-tap `Libre`. | Détection proactive d'oubli de changement de pièce par Alma (Phase 3 / `3.3E`). |
| **Qualification / rattachement de captures ambiguës ou `OPEN`** | Oui — fil dédié « Captures à rattacher » + action de liaison/correction via `link_capture_context()` (`expected_revision`). | Revue de publication complète (`TO_REVIEW` → `VALIDATED_SHARED`) en **T5**. |
| **Associations multi-cibles (`CaptureContextLink`, migration `0007`)** | **Non (Voie A actée) :** zéro migration en T3 ; composant `capture_context_badges.html` prêt pour l'extension future. | **T3b :** migration additive `0007_capture_context_link` + UI multi-liens (`PRIMARY` / `SECONDARY`). |
| **Résilience réseau & reprise** | Oui **en session active** : découpage en chunks, retry avec reprise sur `GET /api/media/uploads/<id>/` (`expected_offset`), garde anti-perte `beforeunload` et pause audio. | **T4 (Hors-ligne complet) :** persistance locale durable **IndexedDB / OPFS** survivant à la fermeture complète du navigateur/appareil, Service Worker PWA, file hors-ligne `sync_visit_batch` (`3.2C`). |
| **Partage propriétaire (`OWNER_VISIBLE`) & suppression média** | Non — toutes les captures et médias restent strictement `INTERNAL_ONLY` en T3 (défaut sécurisé). | **T5 :** opt-in explicite `set_media_asset_visibility()`, vue revue avant snapshot, suppression contrôlée `delete_media_asset()`. |
| **Alma & organisation apprenante** | **Phase 0 uniquement :** `context_origin` dans `ActivityLog`, protocole `AlmaContextAdvisor` (`NoopAlmaAdvisor`), emplacement UI discret prêt. | **3.3D–3.3F :** STT audio, suggestions Alma, tables `ProposalDecisionLog` / `StewardMemoryEntry` / `OrgKnowledgePattern`, Nextcloud WebDAV et projection Markdown+YAML. |

---

## 3. Barre d'action mobile accessible au pouce

### 3.1 Intégration sans conflit avec `#mobile-bottom-nav`

**Fait constaté :** [templates/base.html](../templates/base.html) définit déjà `{% block mobile_bottom_nav %}` (`fixed inset-x-0 bottom-0 z-40 md:hidden`, hauteur ≥ 56 px) et réserve `pb-24` en bas de `<main>` sur mobile.

**Design recommandé pour T3 :**
- Sur `visit_detail.html` et `point_detail.html`, lorsque `is_steward_view and can_conduct_visit` et que la visite n'est **pas** verrouillée (`status` hors `VALIDATED_SHARED` / `ARCHIVED`), le template surcharge `{% block mobile_bottom_nav %}` pour afficher la **barre de capture terrain** fixe en bas d'écran (`z-40`, zone du pouce).
- Sur les autres écrans (accueil, propriétés, liste des visites, vue propriétaire, ou visite verrouillée), la navigation mobile globale `#mobile-bottom-nav` reste inchangée.
- En mode desktop (`md:`), la barre s'affiche sous forme d'un bandeau compact ancré en bas de la zone de contenu (ou barre d'actions rapide sous l'en-tête collant).

### 3.2 Anatomie de la barre de capture terrain

```text
┌──────────────────────────────────────────────────────────┐
│ Contexte : C03 • Sous-sol   [● Hérité | ○ Libre]  [⬆ 1]  │  <- Puce contexte + statut transfert
├──────────┬──────────┬──────────┬──────────┬──────────────┤
│  Photo   │  Rafale  │  Audio   │  Vidéo   │    Note      │  <- 5 cibles tactiles >= 48x48 px
└──────────┴──────────┴──────────┴──────────┴──────────────┘
```

- **Ligne supérieure (fine, cliquable) :** indique le contexte qui sera appliqué (ex. *« C03 — Revêtement • Sous-sol »* ou *« Capture libre (visite VIS-2026-0001) »*), un interrupteur 1-tap `Hérité / Libre`, et un indicateur discret si un transfert est en cours ou en attente de reprise.
- **Ligne inférieure (5 actions égales) :** icônes sobres + libellés courts en français, respectant la charte ARTEC (`forest`, `ivory`, `sand`, `champagne`, `graphite`), zones tactiles ≥ 48 × 48 px, contraste AA.
- **Sécurité d'état :** si la visite est encore `PLANNED`, la barre reste fonctionnelle (cohérent avec `create_capture()` qui autorise `PLANNED`) tout en rappelant discrètement le bouton « Démarrer la visite » dans l'en-tête. Sur visite `VALIDATED_SHARED` ou `ARCHIVED`, la barre est totalement absente.

---

## 4. Parcours détaillés des cinq modalités de capture

Toutes les captures binaires utilisent exclusivement le protocole 3 phases `3.3B` déjà livré et sécurisé (CSRF Django standard via header `X-CSRFToken`, zéro `@csrf_exempt`, vérification MIME + magic bytes + SHA-256 côté serveur).

### 4.1 Photo unique (`CaptureKind.PHOTO`)
1. L'intendant appuie sur **Photo** → déclenchement natif `<input type="file" accept="image/*" capture="environment">` (avec option secondaire « Galerie » pour sélectionner un cliché existant).
2. Vérification pré-envoi côté client : format accepté (`image/jpeg`, `image/png`, `image/webp`, `image/heic`, `image/heif`) et taille `≤ 25 Mio` (`MAX_FILE_SIZE_BY_MEDIA_KIND[PHOTO]`).
3. Calcul du `sha256` et lecture optionnelle `width`/`height` ; création de la `Capture` (`POST /visits/<id>/captures/`) avec `client_sync_id` UUIDv4 et contexte courant (ou libre).
4. Envoi via `3.3B` : `init` → `chunks` (`1 Mio`) → `finalize`.
5. Rafraîchissement HTMX du fil/galerie des captures avec miniature chargée via `/media/<media_asset_id>/stream/` et badge `🔒 Interne`.

### 4.2 Rafale photo (`CaptureKind.PHOTO`, `1..N` `MediaAsset` ordonnés)
1. L'intendant appuie sur **Rafale** → ouverture d'un tiroir léger « Mode rafale » permettant soit la sélection multiple (`multiple`), soit l'enchaînement rapide *Prendre une photo → +1 → Terminer la rafale*.
2. **Une seule `Capture`** est créée pour la rafale (avec contexte hérité ou libre) ; chaque cliché est téléversé en tant que `MediaAsset` distinct rattaché à cette même `Capture` avec `sort_order = 0, 1, 2, ...`.
3. Progression affichée en clair (*« Rafale : 5 photos • 4/5 archivées »*) ; une erreur sur le cliché n° 3 n'annule pas les clichés 1, 2, 4 et 5 et propose une reprise ciblée sur le cliché manquant.
4. Dans le fil de la visite/du point, la rafale apparaît comme une **carte regroupée** (« 5 photos ») dépliable en bande horizontale.

### 4.3 Note audio / dictée terrain (`CaptureKind.AUDIO`)
1. L'intendant appuie sur **Audio** → ouverture d'un tiroir d'enregistrement en bas d'écran (utilisable à une main) qui n'empêche pas de lire le point d'inspection affiché au-dessus.
2. Enregistrement via `MediaRecorder` en négociant le premier type MIME supporté parmi la liste blanche serveur `ALLOWED_MIME_EXTENSIONS_BY_KIND[AUDIO]` (`audio/webm;codecs=opus` → `audio/webm` → `audio/mp4` pour iOS/Safari → `audio/ogg`). Si `MediaRecorder` est indisponible (appareil ancien ou micro refusé), **repli automatique** vers `<input type="file" accept="audio/*">` ou dictée clavier dans une note texte.
3. Contrôles : **Pause / Reprendre**, **Terminer & enregistrer**, **Annuler (avec confirmation si > 3 s)**, compteur temps réel `MM:SS` et garde taille `≤ 50 Mio`.
4. À l'arrêt : création `Capture(AUDIO)` + upload `3.3B` avec `duration_ms` ; lecteur audio natif `<audio controls preload="metadata" src="/media/<id>/stream/">` exploitant le streaming HTTP `Range` (`206 Partial Content`) déjà livré en `3.3B`.

### 4.4 Vidéo courte (`CaptureKind.VIDEO`)
1. L'intendant appuie sur **Vidéo** → capture native `<input type="file" accept="video/*" capture="environment">` (privilégiée sur mobile pour l'encodage matériel MP4/MOV, la stabilité mémoire et le respect batterie).
2. Vérification pré-envoi : MIME compatible (`video/mp4`, `video/webm`, `video/quicktime`) et taille `≤ 150 Mio` (`MAX_FILE_SIZE_BY_MEDIA_KIND[VIDEO]`). Conseil discret affiché (« Vidéo courte recommandée pour un envoi rapide sur le terrain »).
3. Envoi chunké (`1 Mio` par bloc) via `3.3B` avec barre de progression en pourcentage et en Mo (*« 14,2 / 22,8 Mo »*), résumable en cas de coupure réseau.
4. Lecture dans la fiche capture via `<video controls preload="metadata" playsinline src="/media/<id>/stream/">` (HTTP `Range` 206).

### 4.5 Note texte rapide (`CaptureKind.TEXT`)
1. L'intendant appuie sur **Note** → ouverture d'un tiroir léger avec zone de texte focalisée automatiquement, rappel du contexte (`Hérité` ou `Libre`) et bouton **Enregistrer**.
2. Soumission directe en **une seule requête HTMX** vers `POST /visits/<id>/captures/` (`capture_kind=TEXT`, `raw_text=...`) — aucun appel aux endpoints binaires `3.3B`.
3. Insertion immédiate dans le fil des captures avec horodatage et badge `🔒 Interne`.

---

## 5. Héritage du contexte, captures libres (`OPEN`) et gestion des ambiguïtés

### 5.1 Matrice d'héritage automatique en T3

| Écran actif | Mode `Hérité` (défaut) | Mode `Libre` (bascule 1-tap) | Statut `Capture` dérivé par le serveur |
| --- | --- | --- | --- |
| **`point_detail.html`** (point BSI ouvert, observation déjà existante) | `visit`, `building` (dérivé de l'espace actif ou du bâtiment unique), `space`, `inspection_point`, `observation` | `visit` uniquement (`building/space/point/observation = NULL`) | `LINKED` (Hérité) / `OPEN` (Libre) |
| **`point_detail.html`** (point BSI ouvert, pas encore d'observation) | `visit`, `building`, `space`, `inspection_point` | `visit` uniquement | `CONTEXTUALIZED` (Hérité) / `OPEN` (Libre) |
| **`visit_detail.html`** (espace actif sélectionné dans `#visit-context-space`) | `visit`, `building` (dérivé de `space.building`), `space` | `visit` uniquement | `CONTEXTUALIZED` (Hérité) / `OPEN` (Libre) |
| **`visit_detail.html`** (« Tous les espaces ») | `visit` uniquement | `visit` uniquement | `OPEN` |

> **Règle de cohérence serveur :** même si le client transmet un `space_id` ou `inspection_point_id`, `create_capture()` valide systématiquement côté serveur l'appartenance à la propriété, au bâtiment et à la version de grille de la visite (`Capture.validate_integrity()`).

### 5.2 Captures libres (`OPEN`), ambiguïtés et rattachement manuel

- **Zéro blocage :** aucune capture n'exige un point d'inspection ou une observation pour être sauvegardée.
- **Visibilité claire dans la visite :** une section/onglet rapide « Captures de la visite » sur `visit_detail.html` affiche :
  - un filtre par statut (**Toutes**, **À rattacher (`OPEN`)**, **Rattachées**),
  - un compteur visible dès qu'au moins une capture est `OPEN` (« 3 captures libres à rattacher »).
- **Rattachement ou correction en 2 gestes :** chaque capture propose un panneau « Contexte / Rattacher » permettant de choisir ou modifier : `space` (dérivant `building`), `inspection_point`, `observation` (filtrée sur la visite), `component` ou `equipment`. La soumission appelle `link_capture_context()` avec `expected_revision` (zéro écrasement silencieux).
- **Associations multi-cibles (Voie A actée) :** en T3, chaque capture porte son contexte primaire modifiable (zéro migration) et son champ `raw_text` (permettant d'annoter librement un contexte secondaire). L'interface isole le rendu dans le partiel `capture_context_badges.html` prêt à afficher plusieurs puces dès l'introduction de `CaptureContextLink` en **T3b**.
- **Cohérence `space ↔ building` et retour réversible vers `OPEN` :** lorsque `space` est fourni à la création ou au rattachement, `building` est automatiquement dérivé de `space.building` (évitant toute incohérence avec `Capture.validate_integrity()`). Si l'intendant vide toutes les cibles contextuelles lors d'un rattachement, `building` est également remis à `None` et `_derive_capture_status()` repasse proprement la capture à `OPEN`.

---

## 6. Architecture HTTP / HTMX de T3 (Réutilisation maximale de `3.3A` et `3.3B`)

### 6.1 Endpoints existants réutilisés tels quels (zéro duplication)

- `POST /api/media/uploads/init/` (`media_upload_init_view`)
- `GET /api/media/uploads/<uuid:session_id>/` (`media_upload_status_view`)
- `PUT /api/media/uploads/<uuid:session_id>/chunks/` (`media_upload_chunk_view`)
- `POST /api/media/uploads/<uuid:session_id>/finalize/` (`media_upload_finalize_view`)
- `GET /media/<uuid:media_asset_id>/stream/` (`media_asset_stream_view`)

### 6.2 Endpoints légers à ajouter en T3 (`apps/inspections/urls.py` + `apps/inspections/capture_views.py`)

| Route proposée | Méthode | Contrat entrée / sortie (ambiguïtés fermées) | Permissions & Gardes |
| --- | --- | --- | --- |
| `/visits/<uuid:visit_id>/captures/` | `GET` | Retourne le fragment HTMX des captures autorisées de la visite (filtres query `?point_code=C03`, `?status=OPEN`, `?scope=point\|visit`). | `get_authorized_visit_or_403` + `_require_steward_visit_edit` (vue propriétaire exclue : `403`) + `capture_queryset_for_user`. |
| `/visits/<uuid:visit_id>/captures/` | `POST` | Appelle `create_or_replay_capture()` (wrap idempotent sur `create_capture()`). **Mode JSON** (`Content-Type: application/json`, flux Photo/Rafale/Audio/Vidéo) → `201 Created` (ou `200 OK` sur replay même `client_sync_id` + propriété + visite + type) `{capture_id, revision, status, capture_kind, client_sync_id, replayed}` ; `409 CLIENT_SYNC_ID_CONFLICT` anti-IDOR si collision divergente ; `409 CLOCK_SKEW` si `client_captured_at` > +5 min. **Mode Form/HTMX** (`capture_kind=TEXT`) → exige `raw_text.strip()` non vide (`422` sinon) et renvoie le fragment captures mis à jour (`200 OK`). | `PERM_CONDUCT_VISIT` + `can_view_internal_notes`, CSRF obligatoire via header `X-CSRFToken` (lu depuis `data-csrf-token`, `CSRF_COOKIE_HTTPONLY = True` préservé), visite verrouillée → `422`. |
| `/visits/<uuid:visit_id>/captures/<uuid:capture_id>/link/` | `POST` | Met à jour le contexte via `link_capture_context()` (`expected_revision`, `context_origin="USER_REASSIGNED"`, dérivation automatique `building = space.building`). Retourne le fragment `capture_card.html` + compteur OOB (`200 OK`), ou `409` (`REVISION_CONFLICT`) / `422` (`ValidationError`). | `PERM_CONDUCT_VISIT` + `can_view_internal_notes`, anti-IDOR `capture ∈ visite ∈ propriété`, CSRF obligatoire. |

### 6.3 Flux de bout en bout d'une capture média en T3

```mermaid
sequenceDiagram
    participant U as Intendant (Mobile)
    participant UI as Client JS léger + HTMX
    participant CAP as Vues Capture T3 (Django)
    participant UP as API Upload 3.3B (Django)
    participant ST as MediaStorageBackend

    U->>UI: Appuie sur Photo / Rafale / Audio / Vidéo
    UI->>UI: Contrôle MIME + taille + calcul SHA-256 local
    UI->>CAP: POST /visits/<id>/captures/ (CSRF + contexte hérité ou OPEN + client_sync_id)
    CAP-->>UI: 201 Created {capture_id, revision, status}
    UI->>UP: POST /api/media/uploads/init/ (capture_id, operation_id, client_sync_id, sha256, taille)
    UP-->>UI: 201 Created {session_id, expected_offset: 0, chunk_size_bytes}
    loop Pour chaque bloc (1 Mio)
        UI->>UP: PUT /api/media/uploads/<session_id>/chunks/ (X-Upload-Offset, X-Chunk-SHA256)
        UP->>ST: append_staged_chunk + fsync
        UP-->>UI: 200 OK {bytes_received, is_complete}
    end
    UI->>UP: POST /api/media/uploads/<session_id>/finalize/
    UP->>ST: SHA-256 streaming + magic bytes + promote_staged atomique
    UP-->>UI: 200 OK {media_asset_id, status: UPLOADED_VERIFIED}
    UI->>CAP: GET /visits/<id>/captures/ (HTMX refresh)
    CAP-->>UI: Fragment HTML galerie + aperçu sécurisé (/media/<id>/stream/)
```

### 6.4 Prérequis sécurité et contexte HTTPS (décisions fermées)

1. **CSRF compatible avec `CSRF_COOKIE_HTTPONLY = True` :** `config/settings/base.py` maintient `CSRF_COOKIE_HTTPONLY = True`. Ce durcissement n'est **pas** relâché : le client JS `static/js/field_capture.js` lit le jeton CSRF depuis `data-csrf-token="{{ csrf_token }}"` porté par le conteneur authentifié de la barre de capture et l'envoie via `X-CSRFToken` sur toutes les requêtes `POST`/`PUT`.
2. **Contexte sécurisé HTTPS obligatoire avant validation sur téléphone réel (acté) :** `navigator.mediaDevices.getUserMedia` (micro) et `window.crypto.subtle.digest("SHA-256", ...)` (empreinte exigée par `3.3B`) sont disponibles sur `http://127.0.0.1:8000` (local desktop) et sur tout `https://`. Pour permettre les essais réels sur téléphone sans `400 DisallowedHost` ni `403 CSRF`, T3 rend configurables par `.env` :
   - `DJANGO_ALLOWED_HOSTS` dans `config/settings/dev.py` (au lieu d'écraser la liste en dur),
   - `DJANGO_CSRF_TRUSTED_ORIGINS` et `DJANGO_USE_X_FORWARDED_PROTO` (`SECURE_PROXY_SSL_HEADER`) dans `config/settings/base.py`.
3. **Isolation stricte vue Propriétaire :** sur `visit_detail_view`, ni les requêtes captures internes, ni la barre de capture, ni `static/js/field_capture.js` ne sont chargés lorsque `is_steward_view` est faux.

---

## 7. Intervention facultative d'Alma et préparation de l'apprentissage en T3

Conformément à la [Doctrine Seamless](doctrine-seamless-alma.md), T3 s'exécute en **Phase 0** (zéro dépendance IA, zéro complexité superflue) tout en posant trois pierres d'attente propres :

1. **Journalisation de provenance dès T3 :** `ActivityLog.payload` des événements `CAPTURE_RECORDED` et `CAPTURE_CONTEXTUALIZED` inclut une clé normalisée `context_origin` (`INHERITED_UI` | `FREE_OPEN` | `USER_REASSIGNED`). Aucun changement de schéma PostgreSQL requis (`payload` est déjà un `JSONField`).
2. **Protocole `AlmaContextAdvisor` + `NoopAlmaAdvisor` :** contrat Python minimal découplé retournant une liste vide de propositions en T3. Aucun appel réseau ni SDK IA ajouté.
3. **Emplacement UI réservé mais invisible :** le template de carte capture prévoit un bloc conditionnel `{% if capture_proposals %}` (inactif en T3) prêt à accueillir en Phase 2 les propositions sourcées d'Alma avec incertitude et boutons `Accepter / Corriger / Ignorer`.

---

## 8. Gestion des erreurs, interruptions et reprises

| Incident terrain | Comportement attendu en T3 | Ce qui viendra compléter en T4 |
| --- | --- | --- |
| **Micro-coupure réseau pendant un envoi chunké** | L'envoi passe en état « Interrompu — prêt à reprendre » sans perdre le `Blob` en mémoire de l'onglet. Retry automatique exponentiel (ou bouton « Reprendre ») consultant `GET /api/media/uploads/<session_id>/` et reprenant exactement à `expected_offset`. | Persistance du `Blob` dans IndexedDB/OPFS pour survivre à la fermeture totale de l'onglet ou au redémarrage du téléphone. |
| **`409 CHUNK_OFFSET_CONFLICT`** | Le client lit `expected_offset` dans la réponse JSON et recale immédiatement sa tranche suivante sans afficher d'erreur technique brute. | Même protocole résumable côté worker T4. |
| **`409 CLOCK_SKEW`** | Message clair en français (« L'horloge de votre appareil est en avance de plus de 5 minutes. Vérifiez la date/heure automatique puis réessayez. ») sans jeter le fichier. | Gestion de file différée avec ré-horodatage contrôlé. |
| **`409 REVISION_CONFLICT` (rattachement)** | Rechargement du fragment capture avec l'état serveur courant et bandeau informatif (« Cette capture a été mise à jour ailleurs ; vérifiez avant d'enregistrer »). | Résolution interactive des conflits de lot `sync_visit_batch`. |
| **`422` (MIME interdit, magic bytes invalides, fichier trop lourd)** | Contrôle préventif côté client (taille/MIME) + affichage du message métier français renvoyé par le serveur ; capture conservée si utile ou réessai immédiat. | Validation identique avant mise en file locale. |
| **Appel téléphonique / mise en veille pendant un audio** | Écoute de `visibilitychange` / `MediaRecorder.ondataavailable` pour conserver les fragments audio enregistrés jusqu'à l'interruption et proposer « Enregistrer tel quel » ou « Reprendre ». | Sauvegarde progressive des segments audio en OPFS/IndexedDB. |
| **Visite verrouillée (`VALIDATED_SHARED` / `ARCHIVED`)** | Barre de capture et actions de liaison masquées côté UI ; rejet serveur `422` garanti en cas d'appel direct. | Invariant identique hors ligne. |
| **Session expirée (`401` / redirection login)** | Alerte claire sans effacer la capture en cours d'onglet ; invité à se reconnecter dans un onglet ou après sauvegarde. | File locale chiffrée/isolée en attente de reconnexion. |

---

## 9. Critères d'acceptation UX et techniques de T3

### Critères UX (terrain mobile)
- [ ] Un intendant déclenche **Photo**, **Rafale**, **Audio**, **Vidéo** ou **Note texte** en **1 tap** depuis `visit_detail.html` ou `point_detail.html`, d'une seule main (cibles tactiles ≥ 48 × 48 px).
- [ ] Le contexte hérité (`point`, `espace`, ou `Capture libre`) est visible avant la prise et débrayable en **1 tap** sans quitter l'écran.
- [ ] Une rafale de 3+ photos crée **une seule `Capture`** regroupant les `MediaAsset` ordonnés (`sort_order` 0, 1, 2...).
- [ ] Une capture libre (`OPEN`) est sauvegardée sans erreur, comptabilisée dans « Captures à rattacher » et rattachable en 2 gestes à un point BSI, un espace ou une observation.
- [ ] Chaque capture et média affiche clairement son caractère interne (`🔒 Interne`) ; aucun jargon technique (`UUID`, `SHA-256`, `offset`, `chunk`) n'apparaît dans l'UI nominale.

### Critères techniques & sécurité
- [ ] Zéro contournement des services métier : toutes les créations/liaisons passent par `create_capture()` / `link_capture_context()`, tous les binaires passent par les 5 endpoints `3.3B`.
- [ ] 100 % des captures et médias créés en T3 naissent `INTERNAL_ONLY` ; un propriétaire ou un fournisseur reçoit `403` sur tous les endpoints de création, liaison et streaming interne (anti-IDOR prouvé par tests).
- [ ] Protection CSRF active sur tous les `POST`/`PUT` (`0 @csrf_exempt`).
- [ ] Reprise après interruption simulée à mi-transfert vérifiée sans doublon (`MediaAsset` unique, `SyncOperationReceipt` unique).
- [ ] Zéro régression sur les 132 tests existants, `ruff check` propre, `manage.py check` propre, `makemigrations --check --dry-run` sans dérive (et si Voie A : **zéro nouvelle migration**).

---

## 10. Stratégie de tests TDD (`RED → GREEN → REFACTOR`)

Lors de l'exécution future de T3 (après autorisation explicite), le développement sera découpé en **5 sous-incréments TDD stricts** dans un nouveau fichier dédié `apps/inspections/tests/test_capture_ui_tranche3_33c.py` (en complément des suites `test_capture_media_33a.py`, `test_media_upload_sync_33b.py`, `test_field_ui_tranche1_33c.py` et `test_observations_tranche2_33c.py`) :

1. **Incrément T3.1 — Création de captures & héritage de contexte (`RED → GREEN → REFACTOR`)** :
   - Création `TEXT` depuis un point (héritage complet → `LINKED` ou `CONTEXTUALIZED`), depuis la vue visite avec espace (`CONTEXTUALIZED`), et en mode libre (`OPEN`).
   - Idempotence sur `client_sync_id` et enregistrement `context_origin` dans `ActivityLog.payload`.
   - Rejet `422` sur visite `VALIDATED_SHARED` / `ARCHIVED` et sur entité d'une autre propriété.
2. **Incrément T3.2 — Rattachement de captures libres/ambiguës & contrôle optimiste** :
   - Rattachement d'une capture `OPEN` vers un espace / point / observation via `POST /visits/<id>/captures/<cap_id>/link/` (`OPEN → CONTEXTUALIZED → LINKED`).
   - Rejet `409 REVISION_CONFLICT` avec état serveur si `expected_revision` est obsolète (zéro écrasement silencieux).
   - Trace `CAPTURE_CONTEXTUALIZED` avec `context_origin='USER_REASSIGNED'`.
3. **Incrément T3.3 — Flux complet multimédia (Photo, Rafale ordonnée, Audio, Vidéo) & reprise** :
   - Enchaînement `POST /visits/<id>/captures/` + `3.3B` (`init` → `chunks` avec interruption + reprise `GET status` → `finalize`) + lecture `GET /media/<id>/stream/` (`200` et `206 Range`).
   - Rafale : 1 `Capture` + 3 `MediaAsset` (`sort_order` 0, 1, 2) restitués dans l'ordre dans le fragment HTMX galerie.
4. **Incrément T3.4 — UI mobile-first, barre au pouce & point d'accroche Alma (`Noop`)** :
   - Présence de la barre de capture mobile (5 modalités + sélecteur `Hérité / Libre`) sur `visit_detail.html` et `point_detail.html` pour l'intendant sur visite active.
   - Absence totale de la barre pour un propriétaire, un fournisseur ou sur une visite verrouillée.
   - Absence de fuite de notes ou médias `INTERNAL_ONLY` dans la vue propriétaire de la visite.
5. **Incrément T3.5 — Sécurité RBAC, anti-IDOR, CSRF & non-régression complète** :
   - Tests systématiques `401`/`403` (propriétaire, fournisseur, intendant non assigné à la propriété) sur création, liste et liaison de captures.
   - Vérification CSRF réelle (`Client(enforce_csrf_checks=True)`).
   - Suite complète PostgreSQL (`pytest`), `ruff check`, `python manage.py check`, `python manage.py makemigrations --check --dry-run` et reconstruction CSS Tailwind.

---

## 11. Passation vers le mandat d'exécution T3

Tous les arbitrages pré-T3 sont désormais fermés (**Voie A sans migration**, **HTTPS terrain préparé**, **`NoopAlmaAdvisor`**, **CSRF HttpOnly préservé**, **idempotence `client_sync_id` verrouillée**).

Le plan exécutable complet — comprenant les 5 incréments TDD détaillés, la cartographie exacte des fichiers à modifier/créer, les risques résiduels et la grille de validation terrain — est formalisé dans : [mandat-execution-t3-capture.md](mandat-execution-t3-capture.md).

**Développement T3 non démarré :** en attente d'une autorisation explicite.
