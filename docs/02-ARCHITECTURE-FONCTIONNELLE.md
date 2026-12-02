# 02 — Audit de l'Existant & Architecture Fonctionnelle

> **Objectif :** Documenter l'audit du prototype terrain existant, justifier la stack retenue et définir l'architecture modulaire du monolithe Django.

---

## 1. Étape A — Audit du projet existant

### 1.1 État des fichiers inspectés
L'audit du répertoire existant (`artefact-capture`) a mis en évidence un unique fichier autonome :
- `artefact-capture/index.html` (1 468 lignes, 74 406 octets).
- Aucun serveur backend, aucune base de données, aucun gestionnaire de paquets (`package.json`, `requirements.txt`) ni dépôt Git n'étaient configurés.

### 1.2 Technologies présentes dans le prototype
- **HTML5 / CSS3 natif** : mise en page responsive mobile-first, barre fixe supérieure, navigation horizontale par ancres, variables CSS (`--primary: #2e3d30`, `--accent: #8b5a2b`, `--bg: #f9f8f5`).
- **JavaScript Vanilla (ES6+)** :
  - Gestion de médias en mémoire navigateur (`FileReader`, `Blob`, `URL.createObjectURL`).
  - Export Markdown structuré avec en-tête YAML (*frontmatter*).
  - Générateur d'archive ZIP pur JS (`buildZip()` avec table CRC32) et partage natif via `navigator.share`.

### 1.3 Logique métier réutilisable (à préserver impérativement)
L'analyse de `index.html` confirme la richesse d'une logique terrain éprouvée qu'ARTEC doit transformer en système persistant :

1. **Section 0 (Propriété & Contexte)** : code propriété (`P-0001-...`), date, genre de visite (`bsi`, `entretien`, `saisonnier`, `urgence`), intendant, météo, et règle explicite **Loi 25** (*« Zéro renseignement personnel (téléphone, courriel). Ces données restent dans Twenty CRM. »*).
2. **Croquis & Documents généraux** : capture rapide des 4 façades, croquis papier ou PDF terrain (`GENERAL`).
3. **Section A (La Rencontre)** : 4 champs qualitatifs préservant le lien humain avec la propriété.
4. **Section B (Profil de la propriété)** : 13 aiguillages techniques (`D01` à `D13`).
5. **Section C (Le Noyau — 23 points)** : grille systématique `C01` à `C23` avec 5 statuts (`RAS`, `Indice`, `Défectuosité`, `Sécurité`, `Non inspecté`), note textuelle et médias associés.
6. **Section D (Modules spécifiques)** : points spécialisés activés selon le profil.
7. **Section E (Clôture)** : points positifs, résumé propriétaire (`UC-03`), prochaine visite recommandée, et bloc isolé **Notes Internes (Confidentiel Artefact)**.
8. **Extraction des travaux (`T-XXXX`)** : tout constat `Défectuosité` ou `Sécurité` génère automatiquement un élément de travail à planifier.

### 1.4 Limites et écarts constatés à corriger dans ARTEC
- **Écart B vs D** : la Section B déclare **13 interrupteurs** (`D01` à `D13`), mais la Section D et le tableau JS `ALL_CODES` n'implémentent que **6 cartes** (`D01`, `D02`, `D03`, `D07`, `D10`, `D13`). Les 7 modules suivants sont déclarés sans carte d'inspection :
  - `D04` Chauffage au mazout
  - `D05` Gaz propane
  - `D06` Thermopompe
  - `D08` Bord de l'eau (lac ou rivière)
  - `D09` Maison bâtie avant 1990
  - `D11` Garage attenant
  - `D12` Piscine ou Spa
- **Volatilité des données** : aucune sauvegarde serveur ; rafraîchir le navigateur détruit la visite et les photos en RAM.
- **Absence d'historisation** : identifiant visite `V-0101` et propriété codés en dur ; impossible de comparer l'évolution d'un point `C10` entre deux années.
- **Cloisonnement inexistant** : les notes internes sont incluses dans le même Markdown exporté que le résumé client.

---

## 2. Étape B — Architecture technique et fonctionnelle

### 2.1 Justification des choix techniques (Pédagogie & Compromis)

| Choix | Pourquoi ce choix ? | Compromis assumé |
| :--- | :--- | :--- |
| **Monolithe modulaire Django** | Une seule base de code déployable, transactions ACID entre visite/observation/intervention, administration simple, courbe d'apprentissage saine. | Nécessite une discipline de découpage par *apps* pour éviter le « code spaghetti » (aucun import croisé anarchique). |
| **Django Templates + HTMX + Tailwind CSS** | Le serveur garde 100 % du contrôle sur le rendu et les permissions. HTMX offre l'interactivité moderne (sauvegarde au clic sur une pilule `RAS`/`Défectuosité`, tiroirs de détail, filtres temps réel) sans maintenir une double application React + API REST. | Moins adapté au fonctionnement 100 % hors-ligne prolongé sans ajout ciblé (ex. cache PWA/IndexedDB sur la seule vue de visite terrain si requis plus tard). |
| **PostgreSQL** | Base relationnelle robuste, intégrité référentielle stricte (`PROTECT`, `CHECK`), `JSONField` indexable (`GIN`) pour le profil dynamique, évolution fiable sur 10+ ans. | Demande des migrations soignées (`makemigrations` / `migrate`) lorsque le schéma évolue. |
| **Nextcloud (fichiers) + PostgreSQL (index)** | Nextcloud gère nativement les gros volumes binaires, la sauvegarde et la consultation interne Artefact. PostgreSQL conserve l'index structuré, les droits et le lien avec les objets métier. | L'upload et le téléchargement transitent par une couche d'intégration WebDAV côté Django (léger surcoût CPU/IO pour garantir la sécurité). |
| **Twenty CRM (source PII & commercial)** | Respect natif de la **Loi 25** : les numéros de téléphone, courriels personnels, historiques commerciaux et devis restent dans Twenty. ARTEC n'en conserve que la référence ID. | Nécessite de maintenir une correspondance d'identifiants fiable (`twenty_contact_id`) entre les deux systèmes. |

### 2.2 Diagramme d'architecture logique du système

```mermaid
flowchart LR
    subgraph Clients["Navigateurs (Desktop / Tablette / Mobile terrain)"]
        UI["HTML + Tailwind CSS + HTMX"]
    end

    subgraph Django["Monolithe Modulaire Django (ARTEC)"]
        AUTH["accounts (Auth & RBAC serveur)"]
        PROP["properties (Dossier vivant)"]
        INSP["inspections (Grilles & Visites)"]
        OPS["operations (Interventions & Projets)"]
        PART["participants (Rôles & Liens)"]
        DOCS["documents (Index Médias & Archives)"]
        TIME["timeline (Historique immuable)"]
        INT["integrations (Clients API isolés)"]
    end

    subgraph Data["Persistance & Services externes"]
        PG[("PostgreSQL\nSource de vérité métier")]
        NC[("Nextcloud (WebDAV/OCS)\nCoffre-fort fichiers & photos")]
        TW[("Twenty CRM (API)\nContacts PII & relation commerciale")]
    end

    UI <-->|"Requêtes HTTP / Fragments HTMX"| AUTH
    AUTH --> PROP & INSP & OPS & PART & DOCS & TIME
    PROP & INSP & OPS & PART & DOCS & TIME <-->|"ORM Django"| PG
    DOCS <--> INT
    PART <--> INT
    INT <-->|"WebDAV sécurisé (proxy Django)"| NC
    INT <-->|"REST / GraphQL (IDs & synchro minimale)"| TW
```

### 2.3 Découpage détaillé des modules Django (`apps/`)

```text
artec/
├── config/                    # Configuration Django (settings split dev/prod, urls, wsgi/asgi)
├── templates/                 # Base layouts par rôle, partials HTMX, composants UI
├── static/                    # Tailwind CSS compilé, JS utilitaire léger (compression image client)
└── apps/
    ├── core/                  # Modèles abstraits (UUIDModel, TimeStampedModel), enums partagés, helpers
    ├── accounts/              # User personnalisé, Role, PropertyMembership, Policy/Permissions serveur
    ├── properties/            # Property, Building, Space, Component, Equipment, profil D01-D13
    ├── inspections/           # InspectionTemplate, InspectionPoint, Visit, Observation
    ├── operations/            # Intervention (T-XXXX + préventif), Project, workflow de résolution
    ├── participants/          # Participant par propriété + résolution sécurisée Twenty CRM
    ├── documents/             # Media & Document + proxy WebDAV Nextcloud avec contrôle d'accès
    ├── timeline/              # ActivityLog en ajout seul + formatage fil chronologique
    ├── integrations/          # Services techniques NextcloudClient & TwentyClient (isolés pour tests/mocks)
    └── dashboard/             # Vues d'orchestration des 5 écrans fondamentaux selon le profil
```

### 2.4 Règles d'architecture transversales (à respecter dès le jour 1)

1. **Logique métier dans `services.py`** : les vues Django (`views.py`) ne doivent contenir que la validation de requête HTTP, l'appel au contrôle d'accès, l'appel à un service métier (ex. `validate_visit_and_extract_interventions()`) et le rendu du template/fragment HTMX.
2. **Sécurité « Deny by Default »** : aucune vue ni requête ORM ne retourne d'objet sans filtrage explicite par `PropertyMembership` et `visibility`. Les champs `internal_notes` / `internal_note` sont exclus des sérialisations/templates dès que l'utilisateur n'est pas `STEWARD` ou `ARTEFACT_ADMIN`.
3. **Proxy documentaire Django → Nextcloud** : un propriétaire ou fournisseur ne reçoit jamais d'URL directe Nextcloud ni de jeton WebDAV. Il appelle `/documents/<uuid>/download/` sur Django, qui vérifie ses droits puis streame le fichier depuis Nextcloud.
4. **Historisation stricte** : la création d'une nouvelle visite crée un nouvel ensemble d'`Observation`s ; elle ne modifie jamais les observations passées. Le remplacement d'un appareil crée un nouvel `Equipment` relié par `replaced_by` à l'ancien passé en `REPLACED`.

---

## 3. Gouvernance Loi 25 — Registre des données conservées dans ARTEC

> **Principe révisé (exigence projet) :** Un nom affiché, une adresse civique, une habitude de vie ou une consigne d'accès (boîte à clé, code d'alarme) constituent **des renseignements personnels ou sensibles au sens de la Loi 25** dès lors qu'ils permettent d'identifier une personne physique ou d'accéder à son domicile. ARTEC applique donc une **minimisation stricte** : chaque donnée conservée possède une finalité explicite, des permissions bornées et une durée de conservation définie.

### 3.1 Répartition ARTEC vs Twenty CRM vs Nextcloud

- **Twenty CRM** détient la relation commerciale et les coordonnées directes complètes (téléphones personnels/cellulaires, adresses de facturation, historiques commerciaux, contrats de services non liés au bâti).
- **ARTEC (PostgreSQL)** conserve uniquement les données nécessaires à **l'intendance patrimoniale, la sécurité des accès et l'authentification portail**.
- **Nextcloud** stocke les pièces binaires (photos, factures, plans) sous gouvernance des droits PostgreSQL.

### 3.2 Registre détaillé des données à caractère personnel ou sensible dans ARTEC

| Donnée / Champ | Classification Loi 25 | Finalité stricte dans ARTEC | Permissions d'accès | Durée de conservation & cycle de fin |
| :--- | :--- | :--- | :--- | :--- |
| `User.email`, `first_name`, `last_name` | Renseignement personnel direct | Authentification sécurisée, journalisation (`ActivityLog`), notifications opérationnelles | Soi-même, `INT` / `ADMIN` (jamais exposés entre propriétaires ni aux fournisseurs sans lien) | Durée du compte actif ; désactivation immédiate à la fin du mandat, **anonymisation après 24 mois d'inactivité** (sauf obligation légale) |
| `Participant.display_name` | RP direct (si personne physique) ou donnée d'entreprise (si PM) | Identifier qui est impliqué sur un bien (copropriétaire, occupant, fournisseur) | `INT`, `PROP` (si `OWNER_VISIBLE`), `FOURN` (uniquement soi-même) | Tant que la relation patrimoniale est active ; pseudonymisable si un ancien occupant demande l'effacement |
| `Property.address_line1`, `municipality`, `postal_code`, `latitude/longitude` | RP indirect (localisation du domicile d'un propriétaire identifié) | Localiser le bien pour les visites et interventions terrain | `INT`, `PROP` du bien ; **`FOURN` uniquement sur mission active** (`SCHEDULED`/`IN_PROGRESS`) | Durée du mandat patrimonial ; archivage restreint `ARCHIVED` à la fin du mandat (5 ans max ou transfert au propriétaire) |
| `Property.access_instructions` (boîte à clé, alarme, portail) | Donnée critique de sécurité & vie privée | Permettre l'accès physique sécurisé lors d'une visite ou d'une mission | `INT`, `PROP` ; **`FOURN` uniquement via `Intervention.contractor_instructions` limitée à la fenêtre de mission** | **Révocation automatique** dès passage de la mission à `CLOSED`/`CANCELLED` ; révision recommandée à chaque rotation de fournisseur |
| `Property.story_roots`, `owner_attachment_concerns`, `lifestyle_preferences` (Section A) | RP qualitatif / vie privée (présence hivernale, animaux, préférences) | Adapter l'intendance au vécu du propriétaire et à la protection du bien | `INT`, `PROP` du bien (`FOURN` : **interdit**) | Durée du mandat actif ; effaçable/anonymisable sur simple demande du propriétaire (droit de rectification/retrait) |
| `Property/Visit/Observation/Intervention/Participant.internal_notes` | Donnée interne confidentielle Artefact (peut contenir des observations subjectives sur un tiers) | Coordination interne de l'équipe d'intendance | `INT` / `ADMIN` **exclusivement** (`PROP` et `FOURN` : **interdit**) | Revue annuelle recommandée ; purge/anonymisation des appréciations personnelles à la clôture définitive du dossier |
| `Media` (photos intérieures/extérieures) | Peut contenir des RP indirects (plaques, effets personnels, visages) | Preuve technique d'état du bâtiment et suivi de travaux | Filtré par `visibility` (`INTERNAL_ONLY` / `OWNER_VISIBLE` / `CONTRACTOR_SHARED`) | Conservation patrimoniale liée au bâtiment (hors photos contenant des personnes : à éviter à la capture et supprimer sur demande) |
| `ActivityLog.actor` & journaux d'accès | Donnée de traçabilité / sécurité | Imputabilité des actions et audit de sécurité | `INT` (et `PROP` filtré sur événements partagés) | 3 à 5 ans pour audit sécurité, puis agrégation/anonymisation de l'acteur si compte purgé |

### 3.3 Garanties techniques de sécurité et de cycle de vie

1. **Protection contre les accès directs aux URL et objets (anti-IDOR)** :
   - Masquer un bouton dans un menu ne suffit jamais. **Chaque vue Django et chaque endpoint HTMX** résout l'objet demandé via des sélecteurs filtrés côté serveur (`for_user(request.user)` / `get_authorized_object_or_404(user, model, pk)`).
   - Un fournisseur appelant directement `/properties/<uuid>/`, `/participants/<uuid>/` ou `/documents/<internal_doc_uuid>/download/` reçoit immédiatement une erreur `403 Forbidden` ou `404 Not Found`.
   - Un propriétaire appelant directement un fragment HTMX de notes internes ou d'un bien d'un autre client est bloqué au niveau du contrôleur et du QuerySet.
2. **Révocation d'un fournisseur sans perte d'historique** :
   - Révoquer un fournisseur consiste à passer `PropertyMembership.is_active = False` (ou `valid_until` dépassé) et/ou `Participant.is_active = False` (plus `User.is_active = False` s'il n'intervient plus pour Artefact).
   - Le fournisseur perd **instantanément** l'accès à la plateforme, aux missions, aux consignes d'accès et aux documents partagés.
   - Grâce à `on_delete=PROTECT` sur `Intervention.assigned_participant`, `Media.uploaded_by` et `ActivityLog.actor`, l'intendant et le propriétaire conservent intégralement les rapports, photos avant/pendant/après, factures et historiques de travaux passés.
3. **Anonymisation Loi 25 non destructive (préservation de la mémoire patrimoniale)** :
   - Aucun `User` ni `Participant` lié à une visite, observation, intervention ou archive n'est supprimé physiquement (`DELETE`).
   - À l'expiration de la durée de conservation ou suite à une demande d'effacement valide, un service d'anonymisation (`anonymize_user()` / `anonymize_participant()`) remplace uniquement les attributs identifiants (`email` → `anonymized-<uuid>@redacted.local`, `first_name`/`last_name` → `Ancien` / `Intervenant`, `display_name` → `Intervenant anonymisé`, vidage `twenty_contact_id` et `internal_notes`), renseigne `anonymized_at` et désactive les accès. Les clés étrangères et la chronologie technique du bâtiment restent 100 % intactes.

---

## 4. Référentiel versionné des 13 modules d'inspection

Le modèle `InspectionTemplate` v1 structure le **Noyau obligatoire (23 points `C01`–`C23`)** et un **catalogue versionné de 13 modules spécifiques (`D01`–`D13`)**. Pour bâtir un MVP maîtrisé sans perte de périmètre, les modules sont répartis en deux vagues clairement documentées :

### 4.1 Vague 1 — Socle MVP immédiat (6 modules issus du prototype terrain)
| Code | Module | Critères terrain repris du prototype | Statut catalogue v1 |
| :--- | :--- | :--- | :--- |
| `D01` | Puits (artésien ou surface) | Couvercle scellé, test d'eau récent, pression réservoir | **Actif MVP** |
| `D02` | Installation septique / Fosse | Couvercles accessibles, date dernière vidange, absence d'odeurs | **Actif MVP** |
| `D03` | Chauffage au bois / Foyer | Dernier ramonage, dégagements aux parois, avertisseur CO | **Actif MVP** |
| `D07` | Chalet fermé / inoccupé l'hiver | Purge tuyauterie, antigel dans les siphons, consigne chauffage | **Actif MVP** |
| `D10` | Vide sanitaire | Sol sec, pare-vapeur au sol, absence de signes de rongeurs | **Actif MVP** |
| `D13` | Dépendances (grange, cabanon) | Toiture et structure cabanon/grange, stockage produits inflammables | **Actif MVP** |

### 4.2 Vague 2 — Backlog documenté & planifié (7 modules du profil Section B)
Ces 7 interrupteurs restent conservés sur `Property.active_feature_codes` dès le MVP afin de qualifier correctement les biens dès le premier jour ; leurs cartes d'inspection dédiées sont planifiées dans une itération ultérieure du référentiel (`v1.1`) :

| Code | Module | Critères d'inspection prévus (référentiel v1.1) | Horizon |
| :--- | :--- | :--- | :--- |
| `D04` | Chauffage au mazout | État réservoir (âge, double paroi, bac), conduite cuivre protégée, entretien brûleur | Post-MVP Phase 3b |
| `D05` | Gaz propane | Bonbonne ancrée/dégagée, détendeur protégé glace, tuyauterie, détecteur gaz | Post-MVP Phase 3b |
| `D06` | Thermopompe | Dégagement unité extérieure, propreté serpentins/filtres, évacuation condensats, bruit | Post-MVP Phase 3b |
| `D08` | Bord de l'eau (lac / rivière) | Stabilité berge, quai/ancrage, érosion, conformité bande riveraine | Post-MVP Phase 3b |
| `D09` | Maison bâtie avant 1990 | Vigilance matériaux anciens (amiante potentiel, plomb, câblage aluminium/filage ancien) | Post-MVP Phase 3b |
| `D11` | Garage attenant | Coupe-feu/étanchéité mur mitoyen, porte automatique (sécurité capteur), drainage dalle | Post-MVP Phase 3b |
| `D12` | Piscine ou Spa | Clôture/accès sécurisé (règlementation), filtration, couvercle isolant, état coque/toile | Post-MVP Phase 3b |

---

## 5. Préparation architecturale au mode terrain différé (futur hors-ligne)

Bien que le MVP fonctionne en mode connecté (Django + HTMX), l'architecture de données et des formulaires est conçue dès maintenant pour **permettre une future saisie de brouillons locaux (IndexedDB / PWA) et une synchronisation différée sans refonte du backend** :

1. **Identifiants générés côté client compatibles UUID** : les formulaires de visite et d'observation acceptent un `client_sync_id` (`UUIDField` unique par enregistrement) permettant d'identifier un brouillon avant même qu'il n'atteigne PostgreSQL.
2. **Requêtes idempotentes** : si un téléphone en zone rurale instable ré-envoie deux fois la même observation ou photo après reconnexion, le serveur détecte le `client_sync_id` existant et évite toute création en double.
3. **Granularité atomique des formulaires** : chaque carte de point d'inspection (`C01`–`C23`, `Dxx`) soumet un payload autonome (`visit_id`, `inspection_point_id`, `severity`, `note`, `observed_at`, `client_sync_id`, `revision`) plutôt qu'un formulaire monolithique géant de 400 champs.
4. **Séparation horodatage métier vs réception serveur** : `observed_at` et `captured_at` enregistrent l'instant réel du constat terrain, indépendamment de `created_at` (instant de synchronisation serveur).
5. **Détection de conflit optimiste** : un entier `revision` sur `Visit`, `Observation` et `Intervention` permettra plus tard au serveur de refuser un écrasement silencieux si une fiche a été modifiée au bureau pendant une tournée hors-ligne.

---

## 6. Projection Markdown + YAML synchronisée vers Nextcloud *(Souveraineté & Lecture IA)*

Pour concilier la **rigueur transactionnelle/Loi 25 de PostgreSQL** avec l'objectif d'équipe d'une **couche documentaire lisible sans l'application (Obsidian) et exploitable nativement par l'IA**, ARTEC prévoit en Phase 5/6 une projection automatique vers Nextcloud :

1. **Séparation écriture vs projection** :
   - **PostgreSQL + Services Django** demeurent la **source de vérité transactionnelle** pour toute écriture (humaine **ou IA** via services contrôlés / outils MCP), garantissant permissions anti-IDOR, validation stricte des schémas, `on_delete=PROTECT` et journal `ActivityLog` immuable.
   - **Nextcloud** reçoit une **projection Markdown + en-tête YAML** générée automatiquement par Django à chaque visite validée ou mise à jour patrimoniale majeure (`00-dossier-propriete.md`, `visites/<date>-<code_visite>.md`, `travaux/<code_intervention>.md`).
2. **Cloisonnement physique Loi 25 dans Nextcloud** :
   - Les exports sont strictement séparés en deux arborescences distinctes (`dossier-client/` pour les éléments `OWNER_VISIBLE` et `interne-artefact/` pour les `internal_notes`), afin qu'aucune note confidentielle Artefact ne puisse fuiter dans un dossier ou un contexte IA destiné au propriétaire.
3. **Intégration IA maîtrisée** :
   - **En lecture** : un agent IA peut consommer directement les fichiers `.md` normalisés (dans le périmètre de confidentialité autorisé) ou un rendu Markdown produit à la volée par Django.
   - **En écriture** : l'IA passe toujours par un service Django contrôlé (ex. rédaction d'un brouillon en statut `TO_REVIEW` soumis à validation de l'intendant), jamais par édition brute d'un `.md` sur WebDAV, évitant toute corruption YAML ou perte concurrente.

---

## 7. Socle de décisions validées (Phase Conception)

1. **Architecture Django modulaire avec PostgreSQL** validée.
2. **Cloisonnement des accès par `PropertyMembership` et permissions serveur** validé.
3. **Proxy Django sécurisé pour l'accès aux documents Nextcloud** validé.
4. **Twenty CRM comme référence commerciale et PII directes**, complété par le registre Loi 25 ci-dessus, validé.
5. **Mode hors-ligne reporté**, mais préparé structurellement dans les modèles et formulaires (`client_sync_id`, `revision`, granularité atomique).
6. **Référentiel des 13 modules versionné** : 6 modules actifs dès le MVP + 7 modules documentés pour la vague 2.
7. **Projection Markdown + YAML synchronisée vers Nextcloud** (Phase 5/6) pour la souveraineté documentaire et la lecture IA, tout en conservant PostgreSQL + Services Django comme garde-fou de toute écriture.
