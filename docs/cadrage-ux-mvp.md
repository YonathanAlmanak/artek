# ARTEC — Cadrage UX et priorisation du MVP praticable

> **Nature du document :** Analyse et cadrage UX pré-développement strictement **READ-ONLY** (aucune modification de code, aucune migration, aucune écriture en base de données, aucune donnée du dossier pilote touchée).  
> **Date :** 2026-12-02  
> **Base de référence inspectée :** dépôt `artec` (commit `aa9e69a`, Cycle `3.3A` migré en local), [audit-reconciliation-roadmap.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/audit-reconciliation-roadmap.md), [06-WIREFRAMES.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/06-WIREFRAMES.md), [ARTEC_Analyse_Cycle_3.3_Capture_Multimedia.md](file:///C:/Users/jonat/.gemini/antigravity/brain/204a9a33-99b4-421f-9166-2f3a71529e01/ARTEC_Analyse_Cycle_3.3_Capture_Multimedia.md) et l'ensemble des templates/vues/services Django existants.  
> **Principe directeur :** *Développer d'abord la profondeur d'usage avant la largeur fonctionnelle.* ARTEC couvre le dossier patrimonial, les inspections/BSI et les opérations immobilières ; Twenty CRM reste la source commerciale/PII ; comptabilité, paiements et signatures sont délégués à des services spécialisés.

---

## 1. Résumé exécutif

L'application ARTEC dispose déjà d'une **identité visuelle sobre et cohérente** (palette `forest`, `graphite`, `champagne`, `ivory`, `sand` dans [input.css](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/static/src/input.css)) ainsi que d'un **moteur backend PostgreSQL d'inspection et de capture terrain exceptionnellement robuste** (73 tests automatisés couvrant les cycles `3.1` à `3.3A`). En revanche, un intendant ne peut pas encore conduire son travail quotidien dans ARTEC sans assistance technique ni détour par `/admin/`, pour trois raisons concrètes :

1. **Rupture d'usage majeure sur le cœur terrain (`inspections`)** : aucun écran ni route utilisateur ne permet encore de créer une visite, réaliser un BSI (`C01`–`C23` + `D01`–`D13`), capturer des médias sur le terrain, relire une visite `TO_REVIEW` ou consulter un rapport validé.
2. **Frictions opérationnelles sur les écrans existants** : la barre de navigation disparaît entièrement sur mobile (`hidden md:flex` dans [base.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/base.html#L21)), l'accueil n'indique aucune action à faire, l'Écran 2 ne permet ni de créer/éditer une `Property` ni d'éditer/archiver/remplacer un élément d'inventaire (alors que `archive_building` et `replace_equipment` existent déjà en backend), et la chronologie présente un libellé erroné sur les notes internes et aucun filtre.
3. **Chaîne post-BSI encore ouverte** : la validation d'un BSI ne fait pas encore passer `Property.status` de `ONBOARDING` à `ACTIVE`, et la transformation d'un constat `DEFECT`/`SAFETY` en intervention suivie relève de la Phase 4 (`operations`).

**Stratégie recommandée sans refonte :**
- **Conserver intactes** l'identité visuelle Tailwind, l'architecture Django + HTMX et 100 % des services backend `3.1` → `3.3A`.
- **Maintenir le séquencement `3.3B` → `3.3C`** : livrer d'abord le protocole d'upload binaire résumable et les endpoints HTTP média (`3.3B`), puis livrer immédiatement l'interface mobile-first de visite, BSI, capture terrain, revue et rapport propriétaire (`3.3C`), accompagnée des **micro-ajustements UX critiques** sur `base.html`, `home.html` et `properties/detail.html`.
- **Garder Alma strictement optionnelle** (`3.3D`–`3.3E`) : le parcours 100 % manuel doit fonctionner parfaitement sans IA ni réseau continu.

---

## 2. Diagnostic de l'expérience actuelle

L'inspection fichier par fichier des templates existants ([templates/](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/base.html)) et des vues ([apps/accounts/views.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/accounts/views.py), [apps/properties/views.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/views.py)) met en lumière ce qui fonctionne déjà bien et les frictions concrètes vécues par un intendant.

### 2.1 Ce qui fonctionne bien (acquis à préserver impérativement)

- **Identité visuelle et lisibilité** : la palette patrimoniale ([input.css](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/static/src/input.css#L3-L10)) — Vert forêt `#2e3d30`, Graphite `#1f2421`, Or champagne `#c5a059`, Ivoire `#f9f8f5`, Sable `#dfdbd2` — donne une allure posée, professionnelle et claire. Aucune refonte graphique n'est nécessaire.
- **Clarté du cloisonnement des rôles** : les bandeaux visuels « 🔒 Confidentiel Artefact » ([internal_notes.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/partials/internal_notes.html#L9), [tab_portrait.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/partials/tab_portrait.html#L88)) et le filtrage strict côté serveur inspirent confiance sur la confidentialité.
- **Réactivité HTMX propre** : le chargement des 7 onglets de l'Écran 2 sans rechargement complet et la gestion explicite des erreurs de validation HTTP `422` ([base.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/base.html#L49-L54)) constituent un socle sain.

### 2.2 Frictions UX concrètes relevées dans le code actuel

| Écran / Fichier | Constat exact dans le code | Impact quotidien pour l'intendant | Sévérité |
|---|---|---|---|
| **Navigation globale** ([base.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/base.html#L21-L26)) | `<nav class="hidden ... md:flex">` : sur écran mobile (`< 768 px`), les liens `Accueil` et `Propriétés` **disparaissent complètement** sans menu mobile ni barre inférieure. | Sur téléphone sur le terrain, l'intendant ne peut naviguer qu'en cliquant sur le logo ARTEC. | **Critique** |
| **Accueil Intendant** ([home.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/accounts/home.html#L38-L65)) | Affiche uniquement des cartes de propriétés accessibles (`reference_code`, `name`, `municipality`, `status`) et un bandeau texte si `ONBOARDING`. Zéro visite en cours/à faire, zéro visite `TO_REVIEW`, zéro alerte `SAFETY`, zéro bouton d'action rapide. | En ouvrant ARTEC le matin, l'intendant ne sait pas **quoi faire aujourd'hui**. | **Élevée** |
| **Dossier Propriété — En-tête** ([detail.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/detail.html#L8-L53)) | Aucun bouton « Nouvelle visite / Lancer le BSI », aucun onglet *Visites*, aucun bouton « Modifier la fiche propriété ». Les 3 compteurs (`Bâtiments`, `Composantes`, `Équipements`) ne se mettent pas à jour après un ajout HTMX (absence de `hx-swap-oob`). | Aucune porte d'entrée vers le terrain ; l'intendant doit recharger la page pour voir les compteurs actualisés et passer par `/admin/` pour corriger une adresse ou un statut. | **Critique** |
| **Dossier Propriété — Onglets & URL** ([detail.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/detail.html#L56-L150)) | Pas de `hx-push-url="true"` sur les boutons d'onglets : un rafraîchissement (`F5`) ramène toujours à `portrait`. Cliquer sur `Modifier →` dans l'encart Notes internes de [tab_portrait.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/partials/tab_portrait.html#L89-L97) charge le panneau `internal_notes` sans déplacer la surbrillance de l'onglet actif. | Désorientation visuelle et perte de contexte au rafraîchissement ou retour arrière navigateur. | **Moyenne** |
| **Inventaire (Bâtiments, Composantes, Équipements)** ([tab_structures.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/partials/tab_structures.html), [tab_components.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/partials/tab_components.html), [tab_equipments.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/partials/tab_equipments.html)) | Formulaires d'ajout toujours déployés en bas (long scroll mobile). **Zéro bouton Modifier / Archiver / Remplacer** malgré `archive_building()` et `replace_equipment()` déjà prêts dans [properties/services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/services.py#L78-L260). | Toute faute de frappe ou remplacement de chauffe-eau oblige à aller dans `/admin/`. | **Élevée** |
| **Chronologie patrimoniale** ([tab_timeline.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/partials/tab_timeline.html), [properties/views.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/views.py#L155-L156)) | Liste plate plafonnée en dur à `[:50]`, zéro filtre (par catégorie ou visibilité), zéro lien vers la visite/objet concerné. De plus, `update_property_internal_notes()` ([properties/services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/properties/services.py#L343-L350)) journalise sous `OBSERVATION_FLAGGED` (« Observation signalée ») au lieu d'un libellé de note interne ; `update_property_story`, `update_property_profile_features` et `create_space` ne produisent aucune trace dans `ActivityLog`. | Chronologie vite bruyante et imprécise dès que les visites et médias vont s'y ajouter. | **Moyenne** |
| **Visites, BSI & Capture terrain** ([apps/inspections/](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/models.py)) | **0 vue HTTP, 0 route, 0 template.** | Impossibilité totale d'utiliser le cœur métier livré sur les 6 derniers cycles (`3.1` → `3.3A`). | **Bloquante** |
| **Liste Propriétés** ([list.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/list.html)) | Pas de bouton `+ Nouvelle propriété`, pas de filtre par statut (`ONBOARDING`/`ACTIVE`) ni d'indicateur d'état de santé (`health_status`) ou de visite en attente. | Impossible d'intégrer un nouveau client sans `/admin/`. | **Élevée** |

---

## 3. Cartographie des parcours utilisateur

### 3.1 Vue d'ensemble des 5 parcours prioritaires du MVP praticable

```mermaid
flowchart TD
    A["A. Accueil Intendant\n(Que dois-je faire maintenant ?)"] -->|"Ouvrir un dossier"| B["B. Dossier Propriété\n(Centre de référence vivant)"]
    A -->|"Reprendre visite / Relire TO_REVIEW"| C["C. Visites & BSI\n(Créer -> Saisir -> Relire -> Publier)"]
    B -->|"Bouton '+ Nouvelle visite' ou 'Lancer le BSI'"| C
    C -->|"Capture continue 1-pouce\n(sans quitter la visite)"| D["D. Capture terrain multimédia\n(Photo / Rafale / Audio / Vidéo / Texte\n+ File hors-ligne résumable)"]
    D -->|"Médias liés + Vérifiés SHA-256"| C
    C -->|"Validation & Snapshot immuable\n+ Passage Property en ACTIVE"| E["E. Chronologie patrimoniale\n(Mémoire vivante filtrée par rôle)"]
    B -->|"Ajouts / Remplacements inventaire\n& Notes internes"| E
    C -.->|"Optionnel ultérieur (3.3D-3.3E)\nJamais bloquant"| ALMA["Alma (Assistance progressive)\nTranscription + Suggestions validées par l'humain"]
    C -.->|"Phase 4 (operations)"| OPS["Interventions T-XXXX\n& Suivi Fournisseurs"]
    OPS -.->|"Clôture travaux"| E
```

### 3.2 Synthèse des 5 parcours et de leur rôle dans le quotidien de l'intendant

| Parcours | Question centrale à laquelle il répond | Profils concernés | Horizon MVP praticable |
|---|---|---|---|
| **A. Accueil Intendant** | *« Quelles propriétés requièrent mon attention et quelles visites/actions dois-je traiter maintenant ? »* | Intendant (pilotage), Propriétaire (synthèse), Fournisseur (missions en Ph. 4) | Enrichissement ciblé en **`3.3C`** (sans attendre la Phase 6 complète) |
| **B. Dossier Propriété** | *« Tout savoir sur ce bien, maintenir son inventaire à jour et lancer une action en 1 clic. »* | Intendant (complet + 🔒), Propriétaire (sans 🔒), Occupant (lecture) | Ajustements UX clés en **`3.3C`** + micro-lot édition/création |
| **C. Visites et BSI** | *« Mener une visite complète de bout en bout (terrain → revue bureau → rapport propriétaire). »* | Intendant (`PERM_CONDUCT_VISIT` / `PERM_VALIDATE_VISIT`), Propriétaire (rapport publié) | **`3.3C`** (appuyé sur `3.1`–`3.3B`) |
| **D. Capture terrain multimédia** | *« Capturer instantanément preuves photo/audio/vidéo/texte sans friction ni perte hors ligne. »* | Intendant (capture & tri), Propriétaire (médias explicitement publiés) | **`3.3B`** (upload résumable) + **`3.3C`** (UI mobile-first + IndexedDB/OPFS) |
| **E. Chronologie patrimoniale** | *« Retrouver toute l'histoire fiable et datée de la propriété, en respectant la confidentialité. »* | Intendant (tout + 🔒), Propriétaire (`OWNER_VISIBLE` seul) | Filtres & liens cliquables en **`3.3C`**, enrichi par Phase 4 (`operations`) |

---

## 4. Architecture UX recommandée

L'architecture UX proposée **conserve intégralement la charte graphique existante** (`bg-ivory`, `border-sand`, `text-graphite`, `bg-forest`, `text-champagne`) et le modèle **Django Templates + HTMX + Tailwind CSS** (+ îlot JS natif léger uniquement sur l'écran mobile terrain pour `IndexedDB`/`OPFS` et `MediaRecorder`).

### 4.1 Navigation principale cohérente (Desktop + Mobile)

**Règle de sobriété :** n'afficher dans la barre principale que les destinations **réellement fonctionnelles** (aucun lien mort vers des modules non développés).

- **Desktop (`md:` et plus) — Barre supérieure [base.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/base.html) :**
  - `Accueil` (`/`)
  - `Propriétés` (`/properties/`)
  - `Visites` (`/visits/` — nouveau point d'entrée transversal livré en `3.3C` : visites en cours, planifiées, à relire `TO_REVIEW`, publiées)
  - *(Phase 4 : ajout de `Travaux` ; Phase 5 : `Documents` dans le dossier propriété)*
  - Bouton d'action principal à droite (Intendant uniquement) : **`+ Nouvelle visite`** (ouvre un sélecteur rapide propriété + type de visite)
- **Mobile (`< 768 px`) — Barre de navigation inférieure fixe (*Bottom Tab Bar*, hauteur 56 px) :**
  - Corrige la disparition actuelle du `<nav>` sur téléphone.
  - 3 onglets clairs en zone pouce : **`Accueil`** | **`Propriétés`** | **`Visites`** (masquée uniquement quand l'intendant entre dans l'écran plein-écran de **Capture Terrain**, où la barre basse devient la **Barre de Capture 1-pouce**).

```text
DESKTOP (>= 768px)
+---------------------------------------------------------------------------------+
| [AR] ARTEC   Accueil   Propriétés   Visites      [ + Nouvelle visite ]  [Profil]|
+---------------------------------------------------------------------------------+

MOBILE (< 768px — hors écran capture plein écran)
+-----------------------------------------+
| [AR] ARTEC                  [Déconnex.] |
+-----------------------------------------+
|             Contenu de l'écran          |
+-----------------------------------------+
|   [ 🏠 Accueil ] [ 🏡 Biens ] [ 📋 Visites ] |
+-----------------------------------------+
```

### 4.2 Accueil Intendant (`/`) — Hiérarchie opérationnelle sans surcharge

L'accueil remplace les indicateurs décoratifs par **4 blocs actionnables**, alimentés directement par PostgreSQL (les compteurs `operations` n'apparaissent qu'en Phase 4 — aucun bloc vide inutile dans le MVP 3.3) :

```text
+---------------------------------------------------------------------------------+
| Bonjour, Yonathan — Espace Intendant                   [ + Nouvelle visite ]    |
+---------------------------------------------------------------------------------+
| 1. À TRAITER MAINTENANT (affiché seulement s'il existe au moins 1 élément)      |
|  • [EN COURS]   P-0001 Chalet pilote — BSI V-0001 (12/29 pts)  [ Reprendre -> ] |
|  • [À RELIRE]   P-0002 Chalet Nord   — Visite V-0004           [ Relire -> ]    |
|  • [SÉCURITÉ]   P-0001 — Détecteur CO expiré (C23)             [ Voir -> ]      |
|  • [BSI À FAIRE] P-0001 — Dossier en prise en charge           [ Lancer BSI -> ]|
+---------------------------------------------------------------------------------+
| 2. MES PROPRIÉTÉS (cartes synthétiques actionnables)                            |
| +------------------------------------+  +------------------------------------+  |
| | P-0001 · Chalet pilote             |  | P-0002 · Chalet Nord               |  |
| | Statut : Prise en charge (BSI)     |  | Statut : Actif · État : À surveill.|  |
| | Dernière visite : Aucune           |  | Dernière visite : 14 nov (Validée) |  |
| | [ Ouvrir dossier ] [ Lancer BSI ]  |  | [ Ouvrir dossier ] [ + Visite ]    |  |
| +------------------------------------+  +------------------------------------+  |
+---------------------------------------------------------------------------------+
| 3. VISITES PLANIFIÉES & SUIVI (prochaines dates)  | 4. ACTIVITÉ RÉCENTE (5 der.)|
| • 04 déc : BSI — P-0001 Chalet pilote             | • 10:12 P-0001 Équip. ajouté|
| • (Phase 4 : Interventions à vérifier / échues)   | • Hier  P-0002 Visite publ. |
+---------------------------------------------------------------------------------+
```

*Pourquoi cette hiérarchie fonctionne :* en moins de 3 secondes, l'intendant voit (1) ce qui est bloquant ou en cours (visite non terminée, visite `TO_REVIEW`, observation `SAFETY` non résolue, bien en `ONBOARDING` sans BSI), (2) son portefeuille avec un raccourci direct vers la visite, et (3) son agenda et ses derniers événements.

### 4.3 Dossier Propriété (Écran 2) — Centre de référence vivant

L'Écran 2 actuel ([detail.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/detail.html)) conserve sa structure claire en en-tête + onglets HTMX, mais reçoit **4 évolutions structurantes** :

1. **En-tête orienté action :**
   - Bouton primaire contextuel : **`Lancer le BSI`** si `status == "ONBOARDING"` et aucune visite BSI en cours ; **`Reprendre la visite en cours`** si une visite `IN_PROGRESS` existe ; sinon **`+ Nouvelle visite`**.
   - Action secondaire **`Modifier la fiche`** (tiroir/formulaire HTMX pour adresse, municipalité, année, type, `health_status`, `status`, lien Twenty).
   - Indicateurs rapides enrichis (`Bâtiments`, `Composantes`, `Équipements`, **`Visites`**, **`Médias`**) mis à jour dynamiquement par `hx-swap-oob="true"`.
2. **Nouvel onglet « Visites & BSI » intégré dans la barre d'onglets :**
   - Ordre recommandé des onglets (Intendant) :  
     `Portrait & Histoire` | **`Visites & BSI`** | `Bâtiments & Espaces` | `Composantes` | `Équipements` | `Profil D01–D13` | `Chronologie` | `Notes internes 🔒`
   - Côté Propriétaire : l'onglet s'intitule **`Rapports de visite`** et ne liste strictement que les visites possédant un `VisitPublishedSnapshot` (via `visit_queryset_for_user` existant).
3. **Actions d'inventaire non destructives en tiroir/accordéon :**
   - Les formulaires « + Ajouter un bâtiment / espace / composante / équipement » deviennent des panneaux dépliables déclenchés par un bouton **`+ Ajouter`** en haut de chaque onglet (meilleure lisibilité mobile).
   - Chaque ligne existante obtient des actions discrètes : `Modifier`, `Archiver` (bâtiment via `archive_building` déjà codé), `Remplacer` (équipement via `replace_equipment` déjà codé).
4. **Persistance d'URL et cohérence visuelle :**
   - `hx-push-url="?tab=<nom>"` sur chaque onglet + synchronisation de la classe active via événement HTMX `htmx:afterSwap` (résout le bug du lien `Modifier →` vers les notes internes).

```text
+---------------------------------------------------------------------------------+
| P-0001 · Chalet · Construit ~1980         [Prise en charge] [État : Bon]        |
| Chalet pilote — Adresse · Municipalité                                          |
| [ 🚀 Lancer le BSI ]  [ Modifier fiche ]  [ Participants ]                      |
| Bâtiments: 1 | Composantes: 2 | Équipements: 1 | Visites: 0 | Médias: 0         |
+---------------------------------------------------------------------------------+
| [Portrait] [★ Visites & BSI] [Bâtiments] [Composantes] [Équipements]            |
| [Profil D01-D13] [Chronologie] [Notes 🔒]                                       |
+---------------------------------------------------------------------------------+
| Contenu HTMX de l'onglet actif (URL synchronisée ?tab=visits)                   |
+---------------------------------------------------------------------------------+
```

### 4.4 Chronologie patrimoniale enrichie (Parcours E)

Pour devenir la véritable mémoire vivante de la propriété sans noyer l'utilisateur :

- **Barre de filtres HTMX** en tête de [tab_timeline.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/partials/tab_timeline.html) :
  - `Tout` | `Visites & Rapports` | `Observations & Médias` | `Patrimoine (Inventaire)` | `Interventions` *(Phase 4)* | `🔒 Interne` *(visible uniquement si `can_view_internal_notes`)*.
- **Liens directs vers les objets cibles** : cliquer sur un événement `VISIT_VALIDATED`, `VISIT_CREATED` ou `OBSERVATION_RECORDED` ouvre directement la visite (ou le rapport publié côté propriétaire).
- **Pagination « Charger plus » en HTMX** (par tranches de 30 au lieu du plafond dur `[:50]`).
- **Confidentialité garantie côté serveur** : `activity_queryset_for_user(user, prop)` ([apps/timeline/policies.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/timeline/policies.py)) reste le filtre unique ; aucun événement `INTERNAL_ONLY` ni aucune métadonnée de brouillon ne fuit vers le propriétaire.
- **Corrections de fidélité du journal à prévoir :**
  - Cesser de logger la mise à jour de `Property.internal_notes` sous `OBSERVATION_FLAGGED` (ajouter un `ActivityEventType` dédié `INTERNAL_NOTES_UPDATED` ainsi que `PROPERTY_UPDATED` / `PROFILE_UPDATED` lors d'un cycle ultérieur autorisé, ou afficher un libellé cohérent sans toucher rétroactivement aux entrées immuables).

### 4.5 Notifications et actions à effectuer (approche sobre MVP)

Pas de moteur de notifications push complexe dans le MVP : les « actions à effectuer » sont **calculées en temps réel depuis l'état métier PostgreSQL** :
- Pastilles de comptage sur l'Accueil (`Visites en cours`, `Visites à relire`, `Alertes Sécurité`, `Biens en ONBOARDING sans BSI`).
- Bandeau d'état persistant sur l'écran Visite (`● Hors ligne · N éléments en attente de synchro` ou `⚠️ 1 conflit de révision à arbitrer`).
- Indicateur de complétude à 3 états issu de `compute_visit_completeness()` avant toute validation.

### 4.6 Intégration progressive et non bloquante d'Alma (rappel architectural)

Conformément à la section 4 du mandat et aux 6 invariants de [ARTEC_Analyse_Cycle_3.3_Capture_Multimedia.md](file:///C:/Users/jonat/.gemini/antigravity/brain/204a9a33-99b4-421f-9166-2f3a71529e01/ARTEC_Analyse_Cycle_3.3_Capture_Multimedia.md#L238-L246) :
- **Dans le MVP `3.3B`–`3.3C`, Alma n'est pas encore active et n'est jamais requise.** L'intendant saisit, capture, relit et publie intégralement en mode manuel.
- L'ergonomie de l'Écran 3a réserve simplement un **emplacement non intrusif** (zone de suggestions dépliable en vue `TO_REVIEW` et sur les captures audio) qui restera masqué tant que `3.3D` (transcription) et `3.3E` (Alma `SILENT`/`REVIEW`) ne sont pas activés.
- Ainsi, l'ajout ultérieur d'Alma n'exigera **aucune refonte des écrans livrés en `3.3C`**.

---

## 5. Priorités d'amélioration des écrans existants

| Écran existant | Ce qu'on conserve tel quel | Ajustements chirurgicaux recommandés | Quand ? |
|---|---|---|---|
| [base.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/base.html) | Palette, en-tête desktop, script HTMX `422` | Ajouter **barre de navigation mobile fixe en bas** (`md:hidden`), lien `Visites` et bouton `+ Nouvelle visite` | **`3.3C`** (`P0`) |
| [home.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/accounts/home.html) | Adaptation par rôle, bandeau `ONBOARDING` | Ajouter bloc **« À traiter maintenant »** (visites en cours / `TO_REVIEW` / alertes `SAFETY` / BSI à faire), raccourcis visite sur chaque carte propriété, 5 derniers événements | **`3.3C`** (`P0`) |
| [list.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/list.html) | Grille cartes responsive | Ajouter bouton **`+ Nouvelle propriété`**, filtre par statut, affichage `health_status` et dernière visite | **Micro-lot Phase 2+ / `3.3C`** (`P0`/`P1`) |
| [detail.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/detail.html) | En-tête patrimonial + barre d'onglets HTMX | Ajouter CTA principal **`Lancer le BSI` / `+ Nouvelle visite`**, onglet **`Visites & BSI`**, bouton **`Modifier fiche`**, `hx-push-url`, `hx-swap-oob` sur compteurs | **`3.3C`** (`P0`) |
| [tab_portrait.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/partials/tab_portrait.html) | Séparation lecture / édition bornée par rôle + encart notes 🔒 | Corriger synchronisation de l'onglet actif lors du clic `Modifier →` sur notes internes ; afficher la photo de couverture ultérieurement | **`3.3C`** (`P1`) |
| [tab_structures.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/partials/tab_structures.html), [tab_components.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/partials/tab_components.html), [tab_equipments.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/partials/tab_equipments.html) | Listes claires et formulaires validés `422` | Replier les formulaires `+ Ajouter` en accordéon/tiroir ; exposer **Modifier**, **Archiver bâtiment** (`archive_building`) et **Remplacer équipement** (`replace_equipment`) | **Post-`3.3C` / Micro-lot P1** |
| [tab_profile.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/partials/tab_profile.html) | Distinction claire Vague 1 (6 MVP) vs Vague 2 (7 planifiés) | Afficher un rappel clair du nombre de points de grille activés (`23 + N modules MVP`) et rendre le profil éditable en direct depuis l'étape B du BSI | **`3.3C`** (`P1`) |
| [tab_timeline.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/partials/tab_timeline.html) | Frise verticale et badge `Interne 🔒` | Ajouter filtres par catégorie + visibilité interne, liens vers visites/objets, pagination HTMX (« Charger plus ») | **`3.3C`** (`P1`) |
| [participants_stub.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/accounts/participants_stub.html) | Liste propre anti-IDOR (`403` fournisseur) | Conserver en lecture seule pour `3.3B`/`3.3C`, puis remplacer par l'Écran 4 complet (modèle `Participant` + gestion droits + lien Twenty) en Phase 5 | **Phase 5** (`P2` court terme) |

---

## 6. Parcours détaillé du BSI

### 6.1 Chaîne complète en 9 étapes et vérification de cohérence avec le backend existant

```mermaid
flowchart LR
    S1["1. Choisir\nPropriété"] --> S2["2. Créer Visite\n(BSI · PLANNED)"]
    S2 --> S3["3. Démarrer BSI\n(IN_PROGRESS)"]
    S3 --> S4["4. Parcourir\nTemps A/B/C/D"]
    S4 --> S5["5. Saisir\nObservations"]
    S5 <--> S6["6. Capturer &\nAssocier Médias"]
    S5 --> S7["7. Sauvegarder &\nReprendre (Offline)"]
    S7 --> S8["8. Soumettre &\nRéviser (TO_REVIEW)"]
    S8 -->|"Corrections terrain"| S3
    S8 --> S9["9. Valider & Publier\n(VALIDATED_SHARED\n+ Property ACTIVE)"]
    S9 -.->|"Si erreur après pub."| REOPEN["Réouverture contrôlée\n(motif obligatoire)"]
    REOPEN --> S8
```

### 6.2 Correspondance exacte étape par étape (Specs vs Modèles vs Services déjà livrés)

| Étape du parcours BSI | Action utilisateur attendue | Modèles & Services Django **déjà prêts** | Écart / Ajustement à prévoir en `3.3C` |
|---|---|---|---|
| **1. Sélectionner une propriété** | Depuis l'Accueil (`Lancer BSI`) ou la fiche Propriété (`Écran 2`). | `property_queryset_for_user()`, `get_authorized_property_or_403()` ([accounts/policies.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/accounts/policies.py)). | Ajouter CTA directs sur `home.html` et `detail.html`. |
| **2. Créer une nouvelle visite** | Choisir type (`BSI` présélectionné si propriété en `ONBOARDING`, sinon `REGULAR_MAINTENANCE`, `SEASONAL_WINTERIZING`, `EMERGENCY`, `FOLLOW_UP`), date/météo optionnelles, et modèle par défaut (`ARTEC_STANDARD`). | `Visit`, `InspectionTemplate`, `create_visit()` ([inspections/services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/services.py#L411)), `sync_create_visit()` ([sync.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/sync.py#L310)). | Créer vue + formulaire compact de création (`POST /properties/<uuid>/visits/new/`) avec option « Créer et démarrer immédiatement ». |
| **3. Démarrer le BSI** | Bascule `PLANNED` → `IN_PROGRESS`, verrouille l'horodatage `visited_at`, initialise le stockage local persistant (`navigator.storage.persist()`) et charge les points applicables. | `start_visit()` ([services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/services.py#L544)), `active_points_for_property()` ([services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/services.py#L166)). | Exposer l'action HTTP `POST /visits/<uuid>/start/` (et permettre le démarrage direct en 1 clic à l'étape 2). |
| **4. Parcourir les sections & points de contrôle** | Navigation mobile par tiroir/pilules : **A. Rencontre** (raccourci Section A) · **B. Profil `D01`–`D13`** (active en direct les modules `Dxx`) · **C. Noyau 23 pts (`C01`–`C23`)** · **D. Modules actifs (`D01`–`D13`)** · **E. Clôture** · **Fil captures**. | `InspectionPoint` (36 points seedés : 23 `CORE` + 6 `MVP_WAVE_1` + 7 `WAVE_2_PLANNED`), `update_property_profile_features()`. | Construire l'interface à onglets/sections mobiles. Recharger la section D via HTMX dès qu'un aiguillage `D01`–`D13` change. *(Optionnel : lien rapide « + Ajouter équipement » sur les points C15/C16/Dxx.)* |
| **5. Enregistrer ses observations** | Sur chaque point : 1 tap sur la pilule d'état (`RAS`, `Indice`, `Défectuosité`, `Sécurité`, `Non inspecté`), note factuelle, note interne 🔒 séparée, bascule `is_blocking_safety`, visibilité (`OWNER_VISIBLE` par défaut ou `INTERNAL_ONLY`), plus observations ponctuelles hors grille. | `Observation`, `create_observation()`, `update_observation()` ([services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/services.py#L461)), `sync_create_observation()`, `sync_update_observation()`, `sync_visit_batch()` ([sync.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/sync.py#L840)). | **Cohérence vérifiée :** les 5 sévérités, `expected_revision` et `client_sync_id` existent déjà. Afficher le constat de la visite précédente (`N-1`) en lecture discrète si une visite antérieure validée existe. |
| **6. Associer des médias** | Prendre photo / rafale / audio / vidéo / texte directement depuis la barre basse sur le point courant ou en « Capture libre » ; voir les vignettes immédiatement sous le point. | `Capture`, `MediaAsset`, `create_capture()`, `link_capture_context()`, `store_media_asset()`, `set_media_asset_visibility()`, `delete_media_asset()` ([capture_services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/capture_services.py)). | Requiert les endpoints chunkés **`3.3B`** + l'îlot JS mobile **`3.3C`**. Par défaut, toute capture est créée en `INTERNAL_ONLY` (garantie sécurité `3.3A`). |
| **7. Sauvegarder et reprendre une visite** | Sauvegarde atomique à chaque geste (en ligne via HTMX/fetch, hors ligne via IndexedDB + OPFS). L'intendant peut fermer son navigateur ou changer d'appareil et reprendre exactement là où il s'était arrêté. | `SyncOperationReceipt`, verrou optimiste `revision`, détection `CLOCK_SKEW`, idempotence complète ([sync.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/sync.py)). | Barre d'état synchro + écran de reprise dans l'Accueil (« Reprendre la visite ») et l'onglet *Visites* + interface simple de résolution de conflit `revision` si deux appareils ont modifié le même point. |
| **8. Réviser les observations (`TO_REVIEW`)** | Clôturer la saisie terrain (Temps E : `positive_highlights`, `owner_summary`, `next_visit_recommendation`, `internal_notes`) → passer en `TO_REVIEW`. Au bureau : relire le bilan de complétude à 3 états, rattacher les captures libres (`OPEN`), relire les notes, cocher quels médias passent en `OWNER_VISIBLE`. | `update_visit_content()`, `submit_visit_for_review()`, `return_visit_to_progress()`, `compute_visit_completeness()`, `set_media_asset_visibility()`, `link_capture_context()`. | Construire la vue dédiée **Revue de visite (`/visits/<uuid>/review/`)** présentant côte à côte : complétude (`X évalués / Y non inspectés / Z non saisis`), captures à trier, check-list de visibilité médias et aperçu « Ce que verra le propriétaire ». |
| **9. Valider et publier le rapport** | Action réservée `PERM_VALIDATE_VISIT` (`STEWARD_LEAD` / `ARTEFACT_ADMIN`) → figer le `VisitPublishedSnapshot` immuable, rendre le rapport lisible au Propriétaire (zéro note interne), permettre la réouverture contrôlée avec motif obligatoire si correction ultérieure. | `validate_and_publish_visit()`, `reopen_visit_for_correction()`, `archive_visit()`, `serialize_visit_for_user()`, `serialize_visit_observations_for_user()`, `serialize_visit_media_assets_for_user()`, `get_visit_published_versions()`. | **Écart critique détecté :** `validate_and_publish_visit()` ([services.py L675-L776](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/services.py#L675-L776)) **ne bascule pas `Property.status` de `ONBOARDING` à `ACTIVE`** (pourtant promis dans [05-PARCOURS-UTILISATEURS.md](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/docs/05-PARCOURS-UTILISATEURS.md#L78)). **À ajouter lors de `3.3C`** (avec case cochée par défaut *« Activer le dossier de la propriété (`ACTIVE`) »* lors d'une visite `BSI`). |

---

## 7. Parcours détaillé de capture multimédia

La capture terrain est le facteur différenciant d'ARTEC. Elle doit être **aussi rapide qu'un appareil photo natif**, tout en conservant la rigueur documentaire et juridique d'ARTEC (`SHA-256`, immuabilité des originaux, cloisonnement `INTERNAL_ONLY` par défaut).

### 7.1 Les 5 modes de capture dans un geste unifié

| Mode | Geste utilisateur (1 à 2 taps max) | Comportement immédiat sur l'écran | Stockage local & modèle backend |
|---|---|---|---|
| **Photo simple** | 1 tap sur `📷 Photo` | Déclenche la caméra (`capture="environment"` ou `getUserMedia`), ajoute la vignette instantanément dans le fil sous le contexte actif sans quitter l'écran. | OPFS/IndexedDB → `Capture(PHOTO)` + `MediaAsset(PHOTO)` (≤ 25 Mio, `jpeg/png/webp/heic/heif`). |
| **Rafale photo** | Tap sur `📷 Rafale` (ou bascule rapide sur le bouton photo) | Reste en mode prise continue : chaque déclenchement empile une miniature en bandeau en bas (`1`, `2`, `3`…) dans une **même `Capture(PHOTO_BURST)`** ; 1 tap `Terminer` referme l'appareil. | Plusieurs `MediaAsset(PHOTO)` ordonnés par `sort_order` sous une seule `Capture`. |
| **Audio** | 1 tap sur `🎙️ Audio` (démarrer / arrêter) | Enregistrement en marchant via `MediaRecorder`, affichage du chronomètre + barre de niveau sonore en surimpression légère (l'intendant continue de voir la grille). Au clic `Stop`, sauvegarde immédiate. Si une photo/rafale a été prise `< 60 s` dans le même contexte, proposition discrète (ou regroupement auto modifiable en 1 tap) dans la même capture. | OPFS/IndexedDB → `Capture(AUDIO)` + `MediaAsset(AUDIO)` (≤ 50 Mio, `webm/ogg/m4a/mp3/wav`). |
| **Vidéo** | 1 tap sur `🎥 Vidéo` | Enregistrement court (repère visuel doux à 60 s pour éviter les fichiers géants en zone rurale ; plafond backend 150 Mio). Sauvegarde immédiate en local et mise en file binaire basse priorité. | OPFS/IndexedDB → `Capture(VIDEO)` + `MediaAsset(VIDEO)` (≤ 150 Mio, `mp4/webm/mov`). |
| **Texte rapide** | 1 tap sur `📝 Note` | Champ rapide non bloquant (ou dictée clavier natif iOS/Android) rattaché au contexte actif ou libre. | `IndexedDB` → `Capture(TEXT, raw_text=...)` synchronisé par la voie rapide texte. |

### 7.2 Continuité sans rupture : comment éviter de quitter l'inspection

```text
+--------------------------------------------------+
| ← P-0001 Chalet · BSI V-0001   [● En ligne ✓ 0] |  <- État réseau & file toujours visible
+--------------------------------------------------+
| CONTEXTE ACTIF (collant — modifiable en 1 tap)   |
| [ Maison princ. ▾ ] [ C15 Chauffe-eau ▾ ] [Libre]|  <- Rappel ambre si même point > 10 min
+--------------------------------------------------+
| VUE COURANTE : [ Grille ] [ Fil captures (6) ]   |  <- Bascule instantanée sans perte d'état
|                                                  |
|  C15 — Chauffe-eau                               |
|  [ RAS ] [ Indice ] [● Défect. ] [ Sécu ] [ N/I ]|  <- Sauvegarde 1 tap
|  Note : "Soupape suinte au bas du ballon 2015."  |
|  Médias liés (3) :                               |
|  [🖼✓] [🖼✓] [🎙⏳ 0:18]   🔒 Interne            |  <- Miniatures + badges d'état en ligne
|                                                  |
|  [ ← Point C14 ]                  [ Point C16 → ]|
+--------------------------------------------------+
| BARRE DE CAPTURE 1-POUCE (toujours fixe en bas)  |
| [ 📷 Photo ] [ 📷+ Rafale ] [ 🎙️ Audio ] [ 🎥 ] [ 📝 ] |
+--------------------------------------------------+
```

### 7.3 Garde-fous UX anti-erreur & transparence de synchronisation

1. **Bandeau de contexte collant + « Capture libre » :**
   - Chaque capture hérite automatiquement du contexte courant (`visit`, `inspection_point`, `observation`, `building`, `space`, `equipment`).
   - Bouton **`Libre`** toujours visible en 1 tap : si l'intendant passe devant un défaut inattendu dans le couloir, il capture sans risquer d'attacher une photo de fenêtre à *C15 Chauffe-eau*. La capture est créée en `status=OPEN` et apparaît dans l'onglet « À trier » de la revue `TO_REVIEW`.
   - Rappel visuel discret (bordure ambre) si un point précis est resté sélectionné plus de 10 minutes.
2. **Synchronisation à 2 vitesses transparente :**
   - **Voie 1 (texte & observations)** : synchronisée en premier via `sync_visit_batch` (< 1 s dès le moindre signal).
   - **Voie 2 (binaires photos/audio/vidéo)** : uploadés en arrière-plan par morceaux de 1 Mio via le protocole 3 phases **`3.3B`**, avec reprise automatique au dernier octet reçu en cas de coupure réseau.
3. **Indicateurs d'état explicites sur chaque média (aucune boîte noire) :**
   - `📱 Local` — enregistré de façon persistante sur l'appareil (OPFS/IndexedDB), en attente de réseau.
   - `⏫ Envoi 45 %` — transfert chunké en cours, reprenable.
   - `✓ Vérifié` — `UPLOADED_VERIFIED` + `SHA-256` confirmé par PostgreSQL (le cache local peut alors être libéré sans risque).
   - `⚠️ À réessayer` — erreur réseau ou corruption checksum détectée (`CHECKSUM_MISMATCH`), bouton « Relancer » sans perdre le fichier local.
4. **Cloisonnement visibilité sans ambiguïté :**
   - Toute capture naît **`🔒 Interne`** (`INTERNAL_ONLY`).
   - Pendant la revue `TO_REVIEW`, l'intendant coche explicitement les photos destinées au rapport propriétaire (`👁️ Visible propriétaire`), qui sont alors figées dans `VisitPublishedSnapshot.visit_payload["media_assets_payload"]` lors de la validation.

---

## 8. Analyse des cycles `3.3B` et `3.3C`

### 8.1 Pertinence du séquencement `3.3B` → `3.3C`

**Verdict : OUI, le séquencement `3.3B` → `3.3C` est pleinement pertinent et doit être conservé tel quel.**

- **Pourquoi `3.3B` avant `3.3C` :** l'écran mobile-first `3.3C` doit obligatoirement envoyer des photos (jusqu'à 25 Mio), audios (50 Mio) et vidéos (150 Mio) depuis un téléphone en zone rurale au réseau instable, puis les relire dans le navigateur via le proxy anti-IDOR. S'il n'existe pas d'endpoints d'upload résumable idempotent (`3.3B`), `3.3C` devrait soit bricoler un `multipart/form-data` synchrone non reprenable (qui échoue sur mobile et crée une dette jetable), soit simuler l'upload sans médias réels.
- **Complémentarité propre :** `3.3B` livre le **contrat HTTP + stockage chunké + reprise + streaming** (100 % testable en TDD pur sans JS complexe), puis `3.3C` consomme directement ce contrat stabilisé pour construire l'expérience terrain.
- **Point de vigilance :** `3.3B` seul reste une brique backend/API (non visible comme écran métier pour l'intendant). Il faut donc considérer **`3.3B` + `3.3C` comme un tandem indissociable** dont la valeur utilisateur complète se matérialise à la fin de `3.3C`.

### 8.2 Inventaire des fonctionnalités backend déjà disponibles (à réutiliser sans réécrire)

| Couche | Modules & fonctions déjà livrés et testés | Réutilisation directe |
|---|---|---|
| **Grille & Visites** | [inspections/services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/services.py) : `active_points_for_property`, `compute_visit_completeness`, `create_visit`, `start_visit`, `update_visit_content`, `create_observation`, `update_observation`, `submit_visit_for_review`, `return_visit_to_progress`, `validate_and_publish_visit`, `reopen_visit_for_correction`, `archive_visit`, `get_visit_transition_history`, `get_visit_published_versions` | Appelés directement par les vues HTMX de `3.3C` (zéro logique métier dans les vues). |
| **RBAC & Sérialisation Visites** | [inspections/policies.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/policies.py) : `visit_queryset_for_user`, `get_authorized_visit_or_403`, `observation_queryset_for_user`, `get_authorized_observation_or_403`, `serialize_visit_for_user`, `serialize_visit_observations_for_user` | Garantit automatiquement l'isolation des brouillons et des notes internes sur les vues `3.3C` (Intendant vs Propriétaire). |
| **Synchro texte hors-ligne** | [inspections/sync.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/sync.py) : `sync_create_visit`, `sync_update_visit`, `sync_create_observation`, `sync_update_observation`, `sync_visit_batch` + `SyncOperationReceipt` | Exposé sur 1 endpoint JSON en `3.3B`/`3.3C` pour la file hors-ligne `IndexedDB`. |
| **Captures & Médias** | [inspections/capture_services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/capture_services.py) : `create_capture`, `link_capture_context`, `store_media_asset`, `set_media_asset_visibility`, `delete_media_asset`, `_matches_magic_bytes`, `_validate_media_payload`, `_build_original_storage_key`, `MAX_FILE_SIZE_BY_MEDIA_KIND`, `ALLOWED_MIME_EXTENSIONS_BY_KIND` | **`3.3B` doit impérativement réutiliser ces helpers** (validation MIME, magic bytes, limites taille, clé de stockage, triggers PG `0005`). |
| **Proxy Streaming anti-IDOR** | [inspections/media_policies.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/media_policies.py) : `capture_queryset_for_user`, `media_asset_queryset_for_user`, `get_authorized_media_asset_or_403`, `serialize_media_asset_for_user`, `serialize_visit_media_assets_for_user`, `stream_authorized_media_response` (avec HTTP `Range` 206 + `nosniff`) | `3.3B` monte simplement la route HTTP `GET /media/<uuid>/stream/` au-dessus de `stream_authorized_media_response()`. |

### 8.3 Découpage précis des composants à créer (`3.3B` vs `3.3C`)

| Cycle | Backend / Migrations / Endpoints à créer | Composants d'interface à créer |
|---|---|---|
| **Cycle `3.3B`** | • Modèle `MediaUploadSession` (`inspections/0006_media_upload_session.py`)<br>• Services 3 phases : `init_media_upload`, `upload_media_chunk`, `finalize_media_upload` (réutilisant les validateurs et le stockage de `3.3A`)<br>• Intégration `SyncOperationReceipt` (`MEDIA_PHOTO`/`AUDIO`/`VIDEO`) + `CLOCK_SKEW` + résolution `capture_client_sync_id`<br>• Endpoints HTTP authentifiés/CSRF : `POST /api/sync/visits/batch/`, `POST /api/media/uploads/init/`, `PUT /api/media/uploads/<session_id>/chunks/`, `POST /api/media/uploads/<session_id>/finalize/`, `GET /media/<uuid>/stream/`<br>• Commande de nettoyage des sessions d'upload expirées / fichiers staging orphelins | **Aucun écran métier complet** (uniquement routes HTTP + streaming binaire vérifiés par tests d'intégration). |
| **Cycle `3.3C`** | • Vues Django + routes `apps/inspections/urls.py` montées dans `config/urls.py`<br>• Micro-ajustement dans `validate_and_publish_visit()` : option explicite d'activation `Property.status: ONBOARDING → ACTIVE` pour un `BSI` (avec `ActivityLog`)<br>• Micro-vues HTMX de mise à jour fiche `Property` (ou bascule statut/santé) + compteurs OOB | • **Navigation mobile** (`base.html` bottom-bar) + **Accueil enrichi** (`home.html` bloc « À traiter maintenant »)<br>• **Onglet `Visites & BSI`** dans `properties/detail.html` + bouton CTA `Lancer le BSI` / `+ Nouvelle visite` + page transversale `/visits/`<br>• **Écran 3a Terrain Mobile-First** (`/visits/<uuid>/field/`) : bandeau contexte collant, sections `A/B/C/D/E`, saisie 1-tap `C01`–`C23`/`Dxx`, barre 1-pouce Photo/Rafale/Audio/Vidéo/Texte, fil des captures, comparaison `N-1`<br>• **Îlot JS ES6 léger** (`static/js/field_capture.js`) : `IndexedDB` + `OPFS`, `navigator.storage.persist()`, `MediaRecorder`, file 2 vitesses, reprise upload `3.3B`, badges état synchro<br>• **Écran Revue bureau** (`/visits/<uuid>/review/`) : bilan complétude 3 états, tri des captures `OPEN`, sélection visibilité médias, aperçu client, bouton Valider/Publier + Réouverture contrôlée<br>• **Écran Rapport Propriétaire** (`/visits/<uuid>/report/`) : rendu épuré du dernier `VisitPublishedSnapshot` (zéro note interne)<br>• **Chronologie filtrable** + liens cliquables (`tab_timeline.html`) |

### 8.4 Risques de duplication et règles de prévention

1. **Duplication des validateurs média (`3.3A` vs `3.3B`)** : ne jamais réécrire la liste blanche MIME, les limites 25/50/150 Mio ni la détection *magic bytes* dans `3.3B` — factoriser/appeler directement `_matches_magic_bytes`, `_validate_media_payload` et `LocalFilesystemMediaStorage` de [capture_services.py](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/apps/inspections/capture_services.py).
2. **Duplication du contrôle RBAC dans les vues `3.3C`** : aucune vue ne doit faire `Visit.objects.get(pk=...)` ni filtrer manuellement `visibility` ; chaque vue doit passer exclusivement par `get_authorized_visit_or_403`, `serialize_visit_for_user`, `serialize_visit_observations_for_user`, `serialize_visit_media_assets_for_user` et `stream_authorized_media_response`.
3. **Duplication de logique de transition d'état** : aucun formulaire `3.3C` ne doit écrire directement `visit.status = ...` ; tout passe par les services de transition transactionnels de `services.py`.
4. **Duplication d'un client d'upload dans `3.3C`** : un seul module JS léger (`field_capture.js`) gère tous les médias (photo, rafale, audio, vidéo) via le protocole unique `3.3B` — pas de second endpoint `multipart` parallèle.

### 8.5 Stratégie de tests techniques et UX requise

- **Tests automatisés `3.3B` (PostgreSQL 16 + HTTP) :**
  - Coupure en plein upload à 50 % puis reprise exacte à l'offset sans re-transfert.
  - Rejeu idempotent de `INIT` et `FINALIZE` (même `operation_id`) sans doublon DB ni doublon `ActivityLog`.
  - Rejet strict `CHECKSUM_MISMATCH` sur SHA-256 altéré, rejet *magic bytes* falsifiés (ex. script déguisé en `.jpg`), rejet dépassement de taille.
  - Anti-IDOR complet sur les endpoints d'upload et de streaming `GET /media/<uuid>/stream/` (`403` pour propriétaire sur média `INTERNAL_ONLY`, `403` sur média brouillon `TO_REVIEW`, `403` fournisseur, support `Range: bytes=0-1023` retournant `206 Partial Content`).
  - Vérification qu'un `MediaAsset` finalisé hérite bien des 3 triggers PostgreSQL `BEFORE UPDATE` / `BEFORE DELETE` / `BEFORE TRUNCATE` de `3.3A`.
- **Tests automatisés `3.3C` (Django HTTP/HTMX + anti-IDOR) :**
  - Parcours HTTP complet `create_visit → start → observations C01/D01 → capture/media → submit TO_REVIEW → validate_and_publish → Property.status == ACTIVE → lecture rapport Propriétaire`.
  - Preuve HTTP que **zéro** `internal_notes` (visite, observation ou propriété) et **zéro** média `INTERNAL_ONLY` n'apparaissent dans le HTML servi au Propriétaire ou à l'Occupant.
  - Vérification qu'un `STEWARD_SUPPORT` peut saisir/soumettre en `TO_REVIEW` mais reçoit `403` s'il tente de valider/publier ou rouvrir.
- **Tests UX terrain réels (manuels sur téléphone iOS / Android + PC Windows) :**
  - Réalisation d'un BSI complet sur téléphone à une main : délai entre 2 photos rafale < 2 s, enregistrement audio 20 s tout en changeant de point.
  - Test mode avion : capturer 3 observations + 5 photos + 1 audio hors ligne → fermer et rouvrir le navigateur → reconnecter le réseau → vérifier la synchronisation automatique sans doublon ni perte.
  - Test de lisibilité du Rapport Propriétaire sur écran mobile et desktop (clarté, zéro jargon technique interne).

---

## 9. Matrice P0 / P1 / P2

| Priorité | Proposition d'amélioration | Valeur utilisateur | Dépendances techniques | Effort estimé | Cycle concerné | Risque de régression |
|---|---|---|---|---|---|---|
| **`P0`** | **Protocole upload binaire résumable 3 phases + streaming HTTP anti-IDOR + synchro média** | Garantit zéro perte de photos/audio/vidéo en zone rurale et lecture sécurisée dans le navigateur | `3.3A`, `3.2C`, PostgreSQL 16 | Moyen–Élevé (1–2 sessions TDD) | **`3.3B`** | Faible (nouvelle table `MediaUploadSession`, réutilisation helpers `3.3A`) |
| **`P0`** | **Écran 3a Mobile-First : création visite/BSI, grille `C01`–`C23`/`Dxx`, observations, capture 5 modes + hors-ligne** | Débloque enfin l'usage terrain quotidien du BSI et valorise les 6 cycles backend déjà livrés | `3.3B`, `3.1`–`3.2D` | Élevé (2–3 sessions TDD + tests mobiles) | **`3.3C`** | Faible (nouvelles vues `inspections`, zéro refonte des modèles) |
| **`P0`** | **Écran Revue `TO_REVIEW`, tri captures libres, choix visibilité médias & Rapport Propriétaire** | Permet de passer du terrain au livrable client propre sans aucune fuite de notes internes | `3.3B`, `3.2B`, `3.3A` | Moyen (inclus dans `3.3C`) | **`3.3C`** | Faible (s'appuie sur `VisitPublishedSnapshot` existant) |
| **`P0`** | **Transition `Property.status: ONBOARDING → ACTIVE` à la validation du BSI** | Clôt réellement la prise en charge ; supprime l'état figé « BSI à venir » sans `/admin/` | `validate_and_publish_visit()`, `Property` | Très faible (½ session) | **`3.3C`** | Faible (à couvrir par tests PG sur `validate_and_publish_visit`) |
| **`P0`** | **Points d'entrée Visite/BSI sur Accueil & Écran 2 + correction barre de navigation mobile (`base.html`)** | Supprime le cul-de-sac mobile (`hidden md:flex`) et rend la création/reprise de visite immédiate | `3.3C` (routes `inspections`), `base.html`, `home.html`, `detail.html` | Faible (½ session) | **`3.3C`** | Très faible (HTML/Tailwind uniquement) |
| **`P0`** | **Accueil Intendant actionnable (« À traiter maintenant » : visites en cours, `TO_REVIEW`, alertes `SAFETY`, BSI à faire)** | Donne à l'intendant un vrai poste de pilotage quotidien dès l'ouverture d'ARTEC | `3.3C` (`visit_queryset_for_user`, observations `SAFETY`) | Faible (½ session) | **`3.3C`** | Très faible (requêtes lecture seule) |
| **`P1`** | **Création & édition UI de `Property` + édition/archivage inventaire (`archive_building`, `replace_equipment`)** | Élimine le recours à `/admin/` pour créer un nouveau client ou corriger/remplacer un équipement | `properties/services.py` (déjà en place) | Moyen (1 session TDD) | **Micro-lot post-`3.3C`** | Faible (services déjà testés) |
| **`P1`** | **Chronologie patrimoniale filtrable, paginée et cliquable + correction `ActivityEventType` notes internes** | Rend l'historique lisible sur la durée et évite la confusion « Observation signalée » sur les notes internes | `apps/timeline`, routes `3.3C` | Faible–Moyen (½–1 session) | **`3.3C` / Micro-lot** | Faible (migration mineure enum si nouveau type d'événement) |
| **`P1`** | **Polish HTMX Écran 2 : `hx-push-url`, `hx-swap-oob` compteurs, formulaires en tiroirs/accordéons, comparaison visite `N-1`** | Fluidifie la navigation quotidienne sur mobile et enrichit les visites de suivi après le BSI | `properties/views.py`, `detail.html`, `3.3C` | Faible (½ session) | **`3.3C`** | Très faible |
| **`P1`** | **Phase 4 (`operations`) : Interventions `T-XXXX` depuis `DEFECT`/`SAFETY`, entretien préventif, Portail Fournisseur** | Transforme les constats du BSI en travaux planifiés, exécutés et vérifiés (boucle complète d'intendance) | `3.3C` (observations réelles), `Equipment.next_service_due_at` | Élevé (3–4 sessions TDD) | **Phase 4** | Moyen (nouvelle app `operations` + portail fournisseur) |
| **`P1`** | **Export PDF soigné du rapport de visite validé (WeasyPrint)** | Offre un livrable partageable hors-plateforme (assureur, copropriétaire, archives) | `3.3C` (Rapport HTML déjà prêt), `WeasyPrint` | Moyen (1 session) | **Phase 5 (ou avancé post-Ph. 4)** | Faible |
| **`P2`** | **Transcription audio/vidéo (`3.3D`) & Copilote Alma `SILENT`/`REVIEW` (`3.3E`)** | Accélère la rédaction de bilan bureau sans jamais bloquer la saisie manuelle | `3.3B`, `3.3C`, choix STT/LLM Loi 25 | Moyen–Élevé (2–3 sessions TDD) | **`3.3D` → `3.3E`** | Faible (strictement isolé par les 6 invariants Alma) |
| **`P2`** | **Écrans 4 & 5 complets : modèle `Participant`, gestion UI des accès, `Document` & Nextcloud WebDAV prod** | Centralise contrats/plans/factures PDF et remplace le stub Participants | `3.3F` / Nextcloud prod | Élevé (2–3 sessions TDD) | **`3.3F` / Phase 5** | Moyen (intégration réseau externe WebDAV) |
| **`P2`** | **Connecteur léger Twenty CRM, projection Markdown/YAML, Alma actif (`3.3F`) & Vague 2 `D04`–`D12`** | Relie la couche commerciale Twenty et étend la couverture technique post-pilote | Phases 4–5, API Twenty | Élevé | **`3.3F` / Phase 6 / Post-MVP** | Moyen (dépendances externes) |
| **`P2`** *(P0 avant prod client)* | **Durcissement production : Niveau 2 PostgreSQL (`artec_migrator` ≠ `artec_app`), CSP, sauvegardes automatisées** | Sécurise l'exploitation réelle multi-clients (empêche toute désactivation de trigger par l'app) | Déploiement serveur cible | Moyen (1 session) | **Phase 6 (pré-prod obligatoire)** | Faible |

---

## Critères de réussite du MVP praticable

Le MVP praticable sera considéré **réellement atteint** le jour où un intendant (sans aide technique, sans ouvrir un terminal et sans accéder à `/admin/`) pourra réussir intégralement les **8 vérifications observables** suivantes :

1. **Démarrage et navigation autonomes (PC + Mobile) :** double-clic sur *Ouvrir ARTEC* sous Windows → connexion fluide → navigation complète sur ordinateur **et** sur téléphone mobile sans aucun lien manquant ni écran vide trompeur.
2. **Pilotage clair dès l'accueil :** en ouvrant `/`, l'intendant identifie en moins de 5 secondes les biens en prise en charge (`ONBOARDING`), toute visite en cours à reprendre, toute visite en attente de relecture (`TO_REVIEW`) et toute alerte `SAFETY`.
3. **Réalisation d'un BSI complet sur le terrain :** depuis la fiche d'une propriété, l'intendant crée et démarre un BSI, ajuste le profil `D01`–`D13`, évalue les points `C01`–`C23` et les modules `Dxx` actifs, saisit des observations (avec séparation explicite des notes internes 🔒) et enrichit le portrait.
4. **Capture multimédia fluide et résiliente :** au cours de la visite, sans quitter l'inspection, l'intendant capture au moins **1 photo simple**, **1 rafale de 3+ photos**, **1 mémo audio**, **1 courte vidéo** et **1 capture libre (`OPEN`)** ; en cas de coupure réseau (mode avion), aucune donnée n'est perdue et la reprise synchronise chaque fichier avec confirmation `✓ Vérifié` (`SHA-256`).
5. **Revue bureau et publication sans fuite :** l'intendant passe la visite en `TO_REVIEW`, consulte le bilan de complétude à 3 états, rattache sa capture libre, promeut explicitement les photos destinées au client, valide et publie la visite (`VALIDATED_SHARED`) — ce qui fait passer le dossier de `ONBOARDING` à **`ACTIVE`**.
6. **Expérience Propriétaire irréprochable :** connecté avec le compte Propriétaire, le client consulte son rapport BSI publié et uniquement les photos autorisées, sans aucune fuite de `internal_notes`, de brouillon ni de média `INTERNAL_ONLY` (y compris par accès direct à l'URL `/media/<uuid>/stream/`).
7. **Mémoire vivante traçable :** la Chronologie patrimoniale affiche l'ensemble du cycle (création, ajouts inventaire, visite validée), filtrable par catégorie, avec cloisonnement strict des événements internes.
8. **Indépendance vis-à-vis d'Alma et des modules commerciaux :** 100 % du parcours ci-dessus fonctionne sans aucun fournisseur IA configuré, sans dépendance à Twenty CRM ni module de facturation.

---

## 10. Recommandations pour la suite du développement

### 10.1 Séquence optimale pour atteindre le MVP praticable le plus vite possible

1. **Étape 1 — Cycle `3.3B` *(fondation technique courte et indispensable)*** : livrer l'upload binaire résumable 3 phases (`MediaUploadSession`), l'intégration `SyncOperationReceipt` média, la commande de nettoyage staging et les routes HTTP sécurisées (upload + proxy streaming `Range` déjà codé dans `3.3A`).
2. **Étape 2 — Cycle `3.3C` *(le jalon qui transforme ARTEC en outil terrain utilisable)*** : livrer l'Écran 3a Mobile-First complet (création/saisie BSI, capture 5 modes + IndexedDB/OPFS, revue `TO_REVIEW`, rapport propriétaire), accompagné des **5 ajustements UX `P0`** identifiés dans ce cadrage :
   - barre de navigation mobile dans [base.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/base.html),
   - bloc « À traiter maintenant » dans [home.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/accounts/home.html),
   - CTA `Lancer le BSI` / `+ Nouvelle visite` + onglet `Visites & BSI` + compteurs OOB + `hx-push-url` dans [detail.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/detail.html),
   - transition `Property.status: ONBOARDING → ACTIVE` à la validation d'un BSI,
   - filtres et liens cliquables dans [tab_timeline.html](file:///C:/Users/jonat/.gemini/antigravity/scratch/artec/templates/properties/partials/tab_timeline.html).
3. **Étape 3 — Micro-lot autonomie Écran 2 puis Phase 4 (`operations`)** :
   - Juste après `3.3C`, combler les derniers recours à `/admin/` (création/édition UI de `Property`, branchement UI de `archive_building` et `replace_equipment`).
   - Enchaîner ensuite avec la **Phase 4 (`operations`)** (Interventions `T-XXXX` depuis `DEFECT`/`SAFETY`, entretien préventif et Portail Fournisseur) **avant** d'attaquer la couche IA (`3.3D`–`3.3E`), car la boucle *BSI → Constat → Travaux → Clôture* apporte plus de valeur opérationnelle quotidienne immédiate que la transcription/Alma.
4. **Étape 4 — Assistance progressive Alma (`3.3D` → `3.3E`), Documents/Nextcloud (Phase 5) et Durcissement Prod (Phase 6)** : une fois le terrain et les opérations validés sur de vrais dossiers pilotes, activer la transcription STT (`3.3D`), Alma `SILENT`/`REVIEW` (`3.3E`), l'export PDF / Nextcloud WebDAV (Phase 5), le connecteur léger Twenty CRM et le durcissement PostgreSQL Niveau 2 (Phase 6).

### 10.2 Recommandation explicite sur le prochain cycle

> **Prochain cycle recommandé : lancer le Cycle `3.3B` (Upload binaire résumable 3 phases, synchronisation média et endpoints HTTP sécurisés) en mode TDD strict, avec l'engagement d'enchaîner directement sur le Cycle `3.3C` (Écran 3a Mobile-First BSI/Capture + les ajustements UX `P0` sur Accueil, Navigation mobile et Écran 2).**
>
> *Avant d'ouvrir `3.3B`, il reste souhaitable (sur autorisation distincte) de commiter proprement sur Git les fichiers déjà validés du démarrage Windows en un clic afin de démarrer le cycle sur un dépôt propre.*
