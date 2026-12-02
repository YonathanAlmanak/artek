# 04 — Modèle Relationnel (ERD, Contraintes & Index)

> **Objectif :** Garantir l'intégrité du dossier patrimonial vivant dans PostgreSQL, empêcher toute suppression accidentelle de l'historique et assurer des temps de réponse rapides sur le terrain comme au bureau.

---

## 1. Diagramme Entité-Relation (ERD)

```mermaid
erDiagram
    USER ||--o{ PROPERTY_MEMBERSHIP : "detient"
    ROLE ||--o{ PROPERTY_MEMBERSHIP : "definit"
    PROPERTY ||--o{ PROPERTY_MEMBERSHIP : "accorde_acces"

    PROPERTY ||--o{ BUILDING : "contient"
    BUILDING ||--o{ SPACE : "decoupe"
    PROPERTY ||--o{ SPACE : "rattache"
    SPACE ||--o{ SPACE : "parent_de"

    PROPERTY ||--o{ COMPONENT : "possede"
    BUILDING ||--o{ COMPONENT : "porte"
    SPACE ||--o{ COMPONENT : "situe"

    PROPERTY ||--o{ EQUIPMENT : "heberge"
    BUILDING ||--o{ EQUIPMENT : "installe_dans"
    SPACE ||--o{ EQUIPMENT : "localise"
    EQUIPMENT ||--o| EQUIPMENT : "remplace_par"

    INSPECTION_TEMPLATE ||--o{ INSPECTION_POINT : "compose"
    INSPECTION_TEMPLATE ||--o{ VISIT : "structure"
    PROPERTY ||--o{ VISIT : "recoit"
    USER ||--o{ VISIT : "realise"

    VISIT ||--o{ OBSERVATION : "enregistre"
    INSPECTION_POINT ||--o{ OBSERVATION : "evalue"
    PROPERTY ||--o{ OBSERVATION : "historise"
    COMPONENT ||--o{ OBSERVATION : "concerne"
    EQUIPMENT ||--o{ OBSERVATION : "concerne"
    SPACE ||--o{ OBSERVATION : "situe"
    USER ||--o{ OBSERVATION : "redige"

    PROPERTY ||--o{ PROJECT : "planifie"
    USER ||--o{ PROJECT : "pilote"
    PROJECT ||--o{ INTERVENTION : "regroupe"

    PROPERTY ||--o{ INTERVENTION : "suit"
    OBSERVATION ||--o{ INTERVENTION : "declenche"
    COMPONENT ||--o{ INTERVENTION : "cible"
    EQUIPMENT ||--o{ INTERVENTION : "cible"
    PARTICIPANT ||--o{ INTERVENTION : "execute"
    USER ||--o{ INTERVENTION : "demande"

    PROPERTY ||--o{ PARTICIPANT : "implique"
    USER ||--o{ PARTICIPANT : "lie_compte"

    PROPERTY ||--o{ MEDIA : "archive"
    VISIT ||--o{ MEDIA : "illustre"
    OBSERVATION ||--o{ MEDIA : "prouve"
    INTERVENTION ||--o{ MEDIA : "documente"
    USER ||--o{ MEDIA : "depose"

    PROPERTY ||--o{ DOCUMENT : "conserve"
    DOCUMENT ||--o| DOCUMENT : "remplace"
    BUILDING ||--o{ DOCUMENT : "concerne"
    COMPONENT ||--o{ DOCUMENT : "concerne"
    EQUIPMENT ||--o{ DOCUMENT : "concerne"
    VISIT ||--o{ DOCUMENT : "produit"
    INTERVENTION ||--o{ DOCUMENT : "justifie"
    PROJECT ||--o{ DOCUMENT : "encadre"
    USER ||--o{ DOCUMENT : "depose"

    PROPERTY ||--o{ ACTIVITY_LOG : "trace"
    USER ||--o{ ACTIVITY_LOG : "declenche"
```

---

## 2. Stratégie des clés étrangères et politique de suppression (`ON DELETE`)

Dans un logiciel de gestion patrimoniale, **supprimer un objet parent ne doit jamais effacer silencieusement 5 ans d'historique** (`CASCADE` mal maîtrisé).

| Relation | Stratégie `on_delete` | Justification pédagogique |
| :--- | :--- | :--- |
| `Property` → `Building`, `Space`, `Component`, `Equipment`, `Visit`, `Observation`, `Intervention`, `Project`, `Document`, `Media`, `ActivityLog` | **`PROTECT`** | Impossible de supprimer une propriété qui possède un historique. On la passe en `status = ARCHIVED`. |
| `InspectionTemplate` → `Visit` et `InspectionPoint` | **`PROTECT`** | Garantit que l'évolution d'une grille d'inspection (v2) ne casse jamais la lecture des visites passées (v1). |
| `Observation` → `Intervention.source_observation` | **`PROTECT`** | Empêche de supprimer un constat d'origine tant qu'une intervention y est rattachée. |
| `Participant` → `Intervention.assigned_participant` | **`PROTECT`** | Préserve l'historique des réparations passées lorsque le fournisseur est révoqué (`PropertyMembership.is_active = False`, `Participant.is_active = False`). |
| `User` → `Visit.inspector`, `Observation.author`, `Document.uploaded_by` | **`PROTECT`** | Si un intendant ou partenaire quitte Artefact ou atteint l'échéance Loi 25, son compte est désactivé (`is_active = False`) puis pseudonymisé (`anonymized_at`), conservant intactes toutes les clés étrangères de l'historique patrimonial. |
| `Project` → `Intervention.project` | **`SET_NULL`** | Détacher une intervention d'un projet annulé ne doit pas supprimer l'intervention. |
| `Document` → `Document.supersedes` et `Equipment` → `Equipment.replaced_by` | **`SET_NULL`** | Conserve la chaîne d'archives même si un lien de remplacement est réajusté. |
| `User` / `Property` → `PropertyMembership` | **`CASCADE`** | Seuls les droits d'accès actifs peuvent être révoqués proprement (les logs `ActivityLog` gardent la trace). |

---

## 3. Contraintes d'intégrité PostgreSQL

### 3.1 Contraintes d'unicité (`UniqueConstraint`)

| Table | Colonnes / Condition | Rôle |
| :--- | :--- | :--- |
| `Property` | `(reference_code)` | Évite deux dossiers sous le même code (ex. `P-0001`). |
| `Visit` | `(property_id, visit_code)` | Garantit des codes visite lisibles et uniques par propriété (`V-0101`, `V-0102`). |
| `Intervention` | `(property_id, code)` | Garantit des cartes travaux uniques par propriété (`T-0001`, `T-0002`). |
| `Project` | `(property_id, code)` | Garantit des codes projets uniques (`PRJ-001`). |
| `InspectionTemplate` | `(code, version)` | Permet le versionnage propre des modèles de grilles. |
| `InspectionPoint` | `(template_id, code)` | Évite deux points `C07` dans un même modèle. |
| `PropertyMembership` | `(user_id, property_id)` WHERE `is_active = TRUE` | Un utilisateur n'a qu'un seul rôle actif par propriété (pas d'ambiguïté de permission). |
| `Observation` | `(visit_id, inspection_point_id)` WHERE `visit_id IS NOT NULL AND inspection_point_id IS NOT NULL AND component_id IS NULL AND equipment_id IS NULL` | Garantit au plus une évaluation « ligne de grille » par point lors d'une visite, tout en permettant des observations ciblées multiples sur des composantes/équipements distincts. |
| `Visit`, `Observation`, `Media`, `Intervention` | `(client_sync_id)` WHERE `client_sync_id IS NOT NULL` | Garantit l'idempotence lors d'une future synchronisation différée de brouillons terrain. |

### 3.2 Contraintes de validation (`CheckConstraint` & validation métier)

1. **Cohérence transversale de propriété** (vérifiée dans `clean()` + couche `services.py`) :
   - Si une `Observation` référence un `Visit`, un `Component` ou un `Equipment`, tous doivent pointer vers le **même `property_id`**.
   - Même règle stricte pour `Intervention`, `Media` et `Document`.
2. **Cohérence des dates** :
   - `Intervention` : `scheduled_end IS NULL OR scheduled_start IS NULL OR scheduled_end >= scheduled_start`
   - `Project` : `target_end_date IS NULL OR target_start_date IS NULL OR target_end_date >= target_start_date`
   - `PropertyMembership` : `valid_until IS NULL OR valid_from IS NULL OR valid_until >= valid_from`
3. **Valeurs numériques positives** :
   - `Intervention.estimated_cost >= 0`, `Intervention.actual_cost >= 0`
   - `Project.budget_estimated >= 0`
   - `Media.file_size_bytes > 0`, `Document.file_size_bytes > 0`
4. **Règle de rattachement `Media`** :
   - Au moins un lien contextuel (`visit_id IS NOT NULL OR observation_id IS NOT NULL OR intervention_id IS NOT NULL`) ou catégorie `GENERAL` sur `Visit` afin qu'aucune photo ne soit « orpheline ».

---

## 4. Index PostgreSQL importants

| Table | Index | Type | Justification |
| :--- | :--- | :--- | :--- |
| `Property` | `(active_feature_codes)` | **GIN** | Requête instantanée sur les caractéristiques techniques (`? 'D07'` pour lister tous les chalets hivernés). |
| `Property` | `(status, health_status)` | B-Tree | Filtres rapides du tableau de bord intendant. |
| `Visit` | `(property_id, visited_at DESC)` | B-Tree | Affichage chronologique de l'historique des visites. |
| `Visit` | `(property_id, status)` | B-Tree | Isolation rapide des visites `VALIDATED_SHARED` pour le portail propriétaire. |
| `Observation` | `(property_id, inspection_point_id, observed_at DESC)` | B-Tree | Comparaison multi-années d'un même point (ex. évolution de `C10` Fondation sur 5 ans). |
| `Observation` | `(property_id, severity)` WHERE `severity IN ('DEFECT', 'SAFETY')` | B-Tree partiel | Calcul immédiat des alertes critiques et points à surveiller. |
| `Intervention` | `(property_id, status, priority)` | B-Tree | Tableau de bord des tâches prioritaires par propriété. |
| `Intervention` | `(assigned_participant_id, status)` WHERE `assigned_participant_id IS NOT NULL` | B-Tree partiel | Vue portail Fournisseur ultra-rapide (ses missions actives). |
| `Equipment` | `(property_id, next_service_due_at)` WHERE `operational_status != 'REPLACED'` | B-Tree partiel | Alertes d'entretien préventif à venir. |
| `Document` | `(property_id, category, visibility)` | B-Tree | Filtrage de la Mémoire documentaire par catégorie et par rôle. |
| `Document` | `(expires_at)` WHERE `expires_at IS NOT NULL AND is_archived = FALSE` | B-Tree partiel | Surveillance des garanties et tests d'eau arrivant à échéance. |
| `ActivityLog` | `(property_id, visibility, occurred_at DESC)` | B-Tree | Fil d'actualité patrimonial paginé et filtré par confidentialité. |
| `PropertyMembership` | `(user_id, is_active)` | B-Tree | Vérification des droits sur chaque requête authentifiée. |
