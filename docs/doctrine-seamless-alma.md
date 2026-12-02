# ARTEC — Doctrine Seamless, intelligence contextuelle d'Alma et organisation apprenante

> **Statut :** Document de référence — Orientations pré-T3 validées (Voie A, HTTPS terrain, `NoopAlmaAdvisor`, séparation stricte des mémoires)  
> **Portée :** Philosophie produit, gouvernance de la capture terrain, rôle d'Alma, apprentissage supervisé et organisation apprenante  
> **Destinataires :** Équipe Artefact, futurs intendants, partenaires techniques et contributeurs architecture  
> **Nature :** Conception uniquement — aucune modification de code ni de base de données induite par ce document  
> **Documents liés :** [architecture-contexte-memoire.md](architecture-contexte-memoire.md) • [cadrage-technique-t3-capture.md](cadrage-technique-t3-capture.md) • [mandat-execution-t3-capture.md](mandat-execution-t3-capture.md) • [01-VISION-PRODUIT.md](01-VISION-PRODUIT.md) • [02-ARCHITECTURE-FONCTIONNELLE.md](02-ARCHITECTURE-FONCTIONNELLE.md)

---

## 1. Intention et trois principes fondateurs

ARTEC existe pour servir le métier d'intendance patrimoniale selon **les règles de l'Art** : **savoir-être** et **savoir-faire**. Sur le terrain, l'intendant observe une maison vivante, écoute un propriétaire, détecte un indice discret dans un entretoit ou au pied d'une fondation, et construit la mémoire fiable d'un patrimoine.

La technologie ne doit jamais interrompre ce regard humain ni transformer la visite en saisie administrative. Elle doit épouser le geste professionnel, capter fidèlement ce qui est vu et entendu, préserver le contexte, puis transformer l'expérience du terrain en savoir utile pour l'intendant comme pour l'organisation.

Cette doctrine repose sur **trois principes fondateurs** :

1. **Principe 1 — Seamless (fluidité sans couture) :** la capture s'adapte au rythme réel du terrain. Photo, rafale, audio, vidéo et texte sont accessibles en un geste, à une main, en héritant automatiquement du contexte actif et sans jamais perdre une capture ambiguë.
2. **Principe 2 — Apprentissage supervisé et progressif :** Alma accompagne l'intendant en proposant et en interprétant de manière traçable, en exposant son degré d'incertitude et en apprenant des corrections humaines. Son autonomie reste strictement proportionnelle à sa fiabilité démontrée et aux conséquences de ses actions.
3. **Principe 3 — Organisation apprenante à deux niveaux :** ARTEC distingue hermétiquement la **mémoire individuelle** (propre aux habitudes, corrections et habilitations d'un intendant) et la **mémoire organisationnelle** (enseignements généralisables qualifiés par l'organisation). Aucune correction individuelle ne passe automatiquement dans le collectif.

---

## 2. Philosophie de capture Seamless

### 2.1 Capturer sans casser le fil professionnel

Sur le terrain, l'intendant a souvent une lampe, des gants, une clé ou une main occupée ; la luminosité varie, le réseau cellulaire coupe au sous-sol ou en chalet isolé, et les constats surgissent dans un ordre imprévisible. Le système de capture doit donc respecter cinq règles invariables :

| Règle Seamless | Traduction opérationnelle sur le terrain |
| --- | --- |
| **1. Zéro barrière à l'entrée** | L'intendant peut déclencher photo, rafale, audio, vidéo ou note texte en **un geste** depuis la zone du pouce, sans formulaire préalable obligatoire. |
| **2. Zéro structure technique exposée** | L'utilisateur agit sur des réalités de son métier (*propriété, visite, espace, point BSI, constat*), jamais sur des clés techniques (`UUID`, `storage_key`, `client_sync_id`, `chunk`). |
| **3. Capture d'abord, finesse ensuite** | Une capture prise au vol est immédiatement sécurisée — même sans rattachement complet — et pourra être qualifiée ou rattachée plus tard sans perte. |
| **4. Confidentialité par défaut** | Toute capture et tout média naissent strictement **internes (`INTERNAL_ONLY`)**. Rien n'est jamais visible par le propriétaire sans validation explicite et publication contrôlée. |
| **5. Résilience transparente** | Une coupure réseau ou un appel téléphonique ne détruit jamais une capture ; l'état d'envoi et la reprise sont visibles clairement sans bloquer la suite de la visite. |

### 2.2 Les cinq modalités de capture et leurs gestes métier

Chaque modalité correspond à un besoin terrain distinct ; aucune n'est traitée comme un citoyen de seconde zone :

- **Photo unique (`PHOTO`) :** preuve visuelle nette d'un état, d'une plaque signalétique, d'un défaut ou d'un point conforme.
- **Rafale photo (`PHOTO` multi-actifs ordonnés) :** série rapide sur un même sujet (ex. 4 à 8 clichés d'une façade, d'un vide sanitaire ou d'une infiltration sous plusieurs angles), regroupés sous une **même capture** avec ordre préservé (`sort_order`) pour éviter l'éparpillement.
- **Note audio (`AUDIO`) :** dictée mains libres en marchant ou dans un espace exigü, permettant de décrire plusieurs constats à chaud sans taper sur un petit écran.
- **Courte vidéo (`VIDEO`) :** comportement dynamique impossible à capter en photo (bruit de pompe, écoulement d'eau, vibration de thermopompe, cheminement d'un drainage).
- **Note texte rapide (`TEXT`) :** pensée courte, mesure chiffrée, numéro de série ou mémo interne rapide lorsque parler n'est pas souhaitable (ex. en présence du propriétaire).

---

## 3. Principe de contexte hérité

### 3.1 Cascade naturelle du contexte actif

Lorsque l'intendant ouvre une visite BSI, sélectionne un espace ou consulte un point d'inspection précis (ex. `C03 — Revêtement extérieur`), **il a déjà exprimé où il se trouve et ce qu'il examine**. ARTEC doit hériter automatiquement de ce contexte afin d'éviter toute saisie répétitive :

```text
Propriété active
  └── Visite active (ex. VIS-2026-0001)
        ├── Bâtiment actif (si sélectionné ou unique)
        │     └── Espace actif (ex. Sous-sol / Salle mécanique)
        └── Point d'inspection BSI actif (ex. C11 — Plomberie)
              └── Observation active (si ouverte ou déjà créée pour ce point)
```

- **Depuis l'écran d'un point d'inspection :** la capture hérite automatiquement de la propriété, de la visite, du bâtiment/espace courant, du point d'inspection et — si elle existe — de l'observation liée.
- **Depuis la vue générale de la visite :** la capture hérite automatiquement de la propriété, de la visite et du contexte bâtiment/espace sélectionné dans la barre de contexte permanente.
- **Depuis une propriété hors visite (évolution ultérieure) :** la capture hérite uniquement de la propriété (capture autonome `visit = NULL`).

### 3.2 Transparence de l'héritage et débrayage en un geste

L'héritage automatique n'est **Seamless** que s'il ne piège jamais l'utilisateur par erreur :

1. **Contexte toujours visible :** un bandeau discret confirme à l'intendant le contexte qui sera appliqué (ex. *« Contexte : C11 • Salle mécanique »*).
2. **Débrayage « Capture libre » en un geste :** si l'intendant inspecte la plomberie (`C11`) mais aperçoit soudain une fissure de fondation (`C01`), il bascule d'un geste en **capture libre (`OPEN`)** — la capture reste liée à la propriété et à la visite en cours, mais sans faux rattachement à `C11`.
3. **Correction sans friction :** un contexte hérité par erreur reste modifiable en quelques secondes tant que la visite n'est pas verrouillée (`VALIDATED_SHARED` / `ARCHIVED`), avec traçabilité complète.

---

## 4. Rôle respectif de l'utilisateur, d'ARTEC et d'Alma

La clarté de gouvernance évite aussi bien la passivité technologique que la perte de contrôle humain. Chaque acteur détient un périmètre précis :

| Acteur | Rôle principal | Ce qu'il fait | Ce qu'il ne fait JAMAIS |
| --- | --- | --- | --- |
| **Intendant (Utilisateur)** | **Autorité professionnelle et décisionnelle** | Observe, capture, qualifie le terrain, confirme ou corrige les suggestions, décide du partage propriétaire et valide les constats engageants. | Ne gère pas la tuyauterie technique (stockage, empreintes SHA-256, conflits de révision bruts). |
| **ARTEC (Application & PostgreSQL)** | **Socle déterministe de vérité, de sécurité et d'audit** | Stocke les données de référence, applique le RBAC serveur, garantit l'intégrité référentielle, l'immuabilité des originaux vérifiés, la journalisation (`ActivityLog`) et les instantanés publiés (`VisitPublishedSnapshot`). | Ne devine pas silencieusement une décision engageante et ne laisse jamais contourner la sécurité ou la Loi 25. |
| **Alma (Intelligence contextuelle)** | **Compagnon cognitif supervisé et progressif** | Analyse des captures (texte, audio transcrit, métadonnées, historique autorisé), propose des rattachements, signale des oublis ou incohérences, synthétise des brouillons, apprend des corrections sous supervision. | Ne publie jamais au propriétaire, ne passe jamais un élément de `INTERNAL_ONLY` à `OWNER_VISIBLE`, ne supprime jamais d'original, ne modifie jamais une règle métier ARTEC, n'outrepasse jamais le RBAC. |

> **Règle d'or :** ARTEC reste **100 % utilisable et complet sans Alma**. Alma accélère, éclaire et enrichit le geste humain ; son indisponibilité ne bloque jamais une visite terrain.

---

## 5. Traitement des incertitudes, des ambiguïtés et des captures libres

Sur le terrain, l'ambiguïté est normale — pas une erreur de l'utilisateur.

### 5.1 Situations ambiguës courantes

- **Capture au vol sans contexte précis :** photo ou audio pris entre deux pièces, en arrivant sur le site ou pendant une discussion avec le propriétaire.
- **Capture multi-cibles :** une seule photo d'ensemble ou un seul enregistrement audio de 45 secondes mentionne simultanément la toiture (`C02`), les gouttières (`C05`) et un équipement mécanique.
- **Contexte potentiellement obsolète :** l'intendant a changé physiquement de pièce sans changer le sélecteur d'espace.
- **Signal incomplet ou bruité :** audio perturbé par le vent ou photo sombre dont l'interprétation automatique reste fragile.

### 5.2 Règles de traitement sans perte d'information

1. **Aucune capture refusée pour manque de qualification :** une capture sans point ni espace précis est conservée intacte dans la visite avec le statut `OPEN` (« À rattacher »), visible dans un fil dédié avant la revue finale.
2. **Exposition honnête de l'incertitude d'Alma :** toute proposition d'Alma porte un niveau de confiance intelligible (*Haute*, *Modérée*, *Incertaine*), une justification concise (*« Mentionne 'bardeaux décollés' et 'solin cheminée' → C02 »*) et, en cas d'hésitation, **2 à 3 choix candidats** plutôt qu'une affirmation fausse.
3. **Tolérance aux liens multiples :** le modèle conceptuel et l'expérience doivent permettre qu'une même capture éclaire plusieurs observations, points BSI, espaces ou équipements sans dupliquer les fichiers binaires ni perdre l'original.
4. **Revue naturelle en fin de visite :** les captures encore `OPEN` ou marquées ambiguës sont présentées sereinement dans l'étape de revue (`TO_REVIEW`, Tranche 5) avant toute publication client.

---

## 6. Traçabilité des propositions, corrections et distinction des trois mécanismes

Pour éviter tout glissement conceptuel ou risque juridique, ARTEC sépare **strictement** trois réalités qui ne doivent jamais être confondues :

| Mécanisme | Ce que c'est réellement | Qui le modifie | Réversibilité & Audit | Place dans ARTEC |
| --- | --- | --- | --- | --- |
| **1. Apprentissage à partir des corrections (Mémoire supervisée)** | Enregistrement structuré des propositions d'Alma et des décisions humaines (*acceptée, corrigée, rejetée, motif*) utilisé pour calibrer les suggestions, les préférences et la recherche contextuelle (*retrieval / règles de préférence*). | L'intendant (niveau individuel) ou un responsable Artefact qualifiant un enseignement (niveau organisationnel). | **100 % auditable, inspectable et réversible** (on peut désactiver ou révoquer une préférence ou un motif). | **Cœur de la doctrine dès la préparation T3 → 3.3E/3.3F.** |
| **2. Règles métier déterministes ARTEC** | Invariants du domaine codés dans Django et PostgreSQL : RBAC, `INTERNAL_ONLY` par défaut, `VisitPublishedSnapshot`, verrouillage post-publication, triggers d'immuabilité, workflow BSI. | Exclusivement l'équipe produit/ingénierie via code versionné, revue et tests TDD. | Versionné dans Git, vérifié par suite de régression automatisée. | **Intouchable par Alma.** Aucun apprentissage ne peut altérer une règle métier. |
| **3. Entraînement / fine-tuning d'un modèle d'IA** | Modification des paramètres numériques internes (poids) d'un modèle fondationnel à partir de jeux de données. | Spécialistes ML sur jeux de données dédiés. | Faiblement réversible, opaque, forte exposition Loi 25 si des données clients y entrent. | **Explicitement HORS PÉRIMÈTRE MVP.** Aucune donnée terrain ARTEC n'est utilisée pour entraîner un modèle tiers ou interne dans le cadre MVP. |

### Cycle de vie traçable d'une proposition d'Alma

Chaque proposition émise par Alma suivra un cycle explicite et horodaté :

```text
PROPOSED  ──►  ACCEPTED    (l'intendant valide la proposition telle quelle)
          ──►  CORRECTED   (l'intendant retient une cible ou formulation différente : l'écart est enregistré)
          ──►  REJECTED    (l'intendant écarte la proposition : motif optionnel enregistré)
          ──►  SUPERSEDED  (l'intendant a déjà agi manuellement ou une nouvelle analyse remplace l'ancienne)
          ──►  REVERTED    (une proposition acceptée est annulée ultérieurement ; retour à l'état antérieur tracé)
```

Aucune proposition n'écrase silencieusement une saisie humaine, et toute acceptation conserve la trace de **qui a proposé** (Alma + version/stratégie) et **qui a validé ou corrigé** (l'intendant habilité).

---

## 7. Deux niveaux d'apprentissage : mémoire individuelle et mémoire organisationnelle

ARTEC conçoit l'apprentissage sur deux strates étanches afin de respecter simultanément l'efficacité personnelle de l'intendant, le secret des dossiers clients (Loi 25) et la montée en maîtrise collective d'Artefact.

| Dimension | Niveau 1 — Mémoire individuelle | Niveau 2 — Mémoire organisationnelle |
| --- | --- | --- |
| **Titulaire / Portée** | Propre à **un intendant donné**, bornée aux propriétés sur lesquelles il est habilité. | Propre à **l'organisation Artefact** (transverse aux intendants autorisés). |
| **Finalité** | Réduire la friction quotidienne : adapter les propositions au vocabulaire, aux habitudes de parcours et aux préférences de cet intendant. | Améliorer durablement la méthode Artefact : affiner la grille BSI, repérer les ambiguïtés récurrentes, enrichir les guides terrain et la formation. |
| **Exemples autorisés** | Raccourcis de vocabulaire terrain, préférences d'affichage/capture, corrections récurrentes de classement de cet intendant, calibrage personnel des seuils de suggestion. | Constats statistiques anonymisés (*« le point C14 est fréquemment confondu avec M04 »*), guides d'inspection enrichis, check-lists saisonnières, formulations modèles non nominatives, cas d'école anonymisés. |
| **Contenus strictement interdits** | Accès aux habitudes ou données d'un autre intendant ou d'une propriété sans habilitation active. | Noms de propriétaires, adresses, codes d'accès, photos/audios bruts non anonymisés, notes confidentielles client, particularités permettant de ré-identifier un lieu ou une personne. |
| **Contrôle & Réversibilité** | Consultable, désactivable et réinitialisable par l'intendant (ou un admin Artefact). | Gouvernée par revue humaine qualifiée, versionnée, révocable et tracée. |

### Barrière étanche anti-diffusion automatique

> **Invariant absolu :** une correction individuelle n'est **jamais** propagée automatiquement dans la mémoire organisationnelle ni chez un autre intendant.

```mermaid
flowchart LR
    A["Terrain : Correction ou décision d'un intendant"] --> B["Journal traçable des propositions et corrections (cloisonné par propriété et acteur)"]
    B --> C["Mémoire individuelle (scopée à cet intendant et ses habilitations)"]
    B -. "Extraction périodique ou signalement volontaire" .-> D["Sas de dépersonnalisation et d'anonymisation (Loi 25)"]
    D --> E["Candidat d'enseignement collectif (sans PII ni média client)"]
    E --> F{"Revue et qualification humaine (Responsable Artefact)"}
    F -- "Approuvé" --> G["Mémoire organisationnelle (guides, référentiels, calibrage collectif, formation)"]
    F -- "Refusé / À préciser" --> H["Archivé sans diffusion"]
```

---

## 8. Phases de maturité de l'intelligence contextuelle

L'intelligence d'Alma s'introduit par paliers mesurables. **L'autonomie accordée dépend toujours de deux axes :** la **fiabilité démontrée** (taux d'acceptation sans correction, faible taux d'erreur critique) et la **gravité des conséquences** (une étiquette de brouillon interne est bénigne ; un partage propriétaire ou une qualification sécurité est hautement engageant).

| Phase | Intitulé | Comportement d'Alma | Contrôle humain | Condition d'accès & Garde-fou |
| --- | --- | --- | --- | --- |
| **Phase 0** *(Cible T3–T4)* | **Socle Seamless déterministe** | **Inactif (0 dépendance IA).** Seul l'héritage de contexte déterministe d'ARTEC agit. | Total. | Socle livré en T3/T4, fonctionnel à 100 % hors ligne et sans IA. |
| **Phase 1** | **Observation silencieuse et mesure** | Enregistre les événements de contexte, captures libres et re-rattachements humains sans rien suggérer à l'écran. | Total. | Permet de mesurer la réalité terrain avant toute automatisation. |
| **Phase 2** | **Suggestions à la demande et en revue** | Transcription audio (STT), proposition de rattachement des captures `OPEN`, détection d'ambiguïtés, brouillon de synthèse interne. | Validation explicite requise pour chaque suggestion. | Taux d'utilité validé en pilote ; affichage systématique de l'incertitude et des sources. |
| **Phase 3** | **Proactivité douce à faible conséquence** | Pré-regroupement suggéré de captures proches, alerte discrète en cas de contexte probablement obsolète, rappel de point non documenté. | Un geste pour accepter ou ignorer ; zéro écriture définitive sans accord. | Fiabilité mesurée sur le journal des corrections (ex. taux d'acceptation élevé et faible taux de rejet agacé). |
| **Phase 4** | **Pré-remplissage réversible calibré** | Pré-association réversible de captures internes *non engageantes* sur des motifs ultra-fiables, clairement badgée « Proposé par Alma ». | Contrôle humain obligatoire avant clôture, validation ou publication client ; annulation en 1 clic. | Jamais sur `OWNER_VISIBLE`, jamais sur une sévérité `SAFETY`, jamais sur `VisitPublishedSnapshot` ; **interrupteur d'arrêt (kill-switch)** par niveau, utilisateur ou propriété. |

---

## 9. Confidentialité, souveraineté des données et conformité Loi 25

Les principes suivants s'appliquent dès la conception (Privacy by Design) et priment sur tout gain de confort :

1. **Souveraineté opérationnelle dans PostgreSQL :** les données métier, permissions et journaux d'audit restent sous le contrôle exclusif de l'instance ARTEC maîtrisée par Artefact.
2. **Cloisonnement strict par propriété et par rôle :** Alma et tout mécanisme de mémoire n'interrogent que les données auxquelles l'utilisateur actif a droit selon les politiques serveur (`accounts/policies.py`, `inspections/policies.py`, `inspections/media_policies.py`). Une habilitation expirée ou révoquée retire immédiatement l'accès aux contextes et souvenirs liés à cette propriété.
3. **Minimisation et dépersonnalisation :** aucune donnée personnelle identifiante (PII), consigne d'accès, photo privée ou note interne confidentielle n'entre dans la mémoire organisationnelle ni dans un service d'IA externe non contractualisé et non conforme Loi 25.
4. **Opt-in explicite vers le propriétaire :** le passage de `INTERNAL_ONLY` à `OWNER_VISIBLE` reste un geste humain exclusif, matérialisé dans `VisitPublishedSnapshot` lors de la validation de visite.
5. **Droit de transparence, de rectification et d'oubli :** tout intendant peut voir sur quoi repose une suggestion, la corriger, désactiver la mémoire individuelle ou en demander la purge ; les politiques de rétention (`retention_until`) et de suppression contrôlée restent souveraines.

---

## 10. Qualification méthodologique (Faits, Hypothèses, Recommandations)

- **Faits constatés (vérifiés dans le code ARTEC actuel) :**
  - Les modèles `Capture`, `MediaAsset`, `MediaUploadSession`, les services `create_capture`, `link_capture_context`, le protocole 3 phases résumable (`3.3B`), le défaut `INTERNAL_ONLY`, le verrouillage post-publication, les triggers d'immuabilité PostgreSQL et la barre de contexte permanente (`visit_detail.html`, `point_detail.html`) existent déjà.
- **Hypothèses de conception :**
  - Les premiers usages réels (notamment le dossier pilote) se feront principalement sur téléphone mobile en contexte résidentiel/chalet avec connectivité intermittente.
  - Les premières briques d'Alma (transcription audio, propositions de rattachement) arriveront après stabilisation du socle T3/T4 (cycles 3.3D–3.3F), ce qui rend essentiel de concevoir dès aujourd'hui des interfaces propres sans couplage prématuré.
- **Décisions pré-T3 actées :**
  - Adopter cette doctrine comme cadre de décision partagé entre produit, architecture technique et développement.
  - Exécuter T3 strictement en **Phase 0** (`NoopAlmaAdvisor`, zéro dépendance IA, zéro migration — **Voie A**, `CaptureContextLink` reporté à **T3b**) tout en posant les points d'accroche propres (`context_origin` dans `ActivityLog`, emplacement UI dormant).
  - Maintenir la séparation stricte entre mémoire individuelle et connaissance organisationnelle avec qualification humaine obligatoire avant toute généralisation.
  - Valider les fonctionnalités multimédias sur téléphone réel exclusivement dans un environnement **HTTPS** préparé.
