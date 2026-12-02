# 07 — Roadmap de Développement du MVP

> **Méthode :** Construction incrémentale par jalons testables. Chaque phase produit un livrable utilisable et vérifiable par des tests automatisés avant de passer à la suivante.

---

## Vue d'ensemble des phases

```mermaid
flowchart LR
    P0["Phase 0\nSocle Django & Design System"] --> P1["Phase 1\nModèles & Permissions RBAC"]
    P1 --> P2["Phase 2\nDossier Propriété (Écran 2)"]
    P2 --> P3["Phase 3\nVisite Terrain & Grille (Écran 3a)"]
    P3 --> P4["Phase 4\nInterventions & Fournisseurs (Écran 3b)"]
    P4 --> P5["Phase 5\nNextcloud, Documents & Participants (Écrans 4 & 5)"]
    P5 --> P6["Phase 6\nTableaux de bord, Twenty CRM & Durcissement (Écran 1)"]
```

---

## Détail des jalons

### Phase 0 — Initialisation technique & socle UI *(Fondations)*
- Initialisation du projet Django dans `artec/` avec structure modulaire (`config/` + `apps/`).
- Configuration PostgreSQL, variables d'environnement (`django-environ`), gestion des settings dev/prod.
- Intégration de **Tailwind CSS** (palette vert forêt, graphite, or champagne, ivoire) et **HTMX**.
- Mise en place des modèles de base (`UUIDModel`, `TimeStampedModel`) et des outils qualité (`pytest`, `ruff`).
- **Critère de sortie :** Serveur local fonctionnel, page de connexion élégante, connexion PostgreSQL validée.

### Phase 1 — Utilisateurs, Rôles, Permissions serveur & Loi 25 (`accounts`)
- Modèles `User` (avec `anonymized_at`), `Role`, `PropertyMembership` (`valid_from` / `valid_until`).
- Service central de permissions (`apps/accounts/policies.py`) et sélecteurs objet anti-IDOR (`get_authorized_object_or_404`) appliqués à chaque vue et endpoint HTMX.
- Services de **révocation fournisseur** (coupure immédiate des accès sans supprimer `assigned_participant` ni les travaux passés) et d'**anonymisation Loi 25 non destructive** (`anonymize_user` / `anonymize_participant` préservant `on_delete=PROTECT`).
- Jeu de tests automatisés anti-IDOR prouvant qu'un `OWNER` ou `CONTRACTOR` appelant directement une URL ou un endpoint HTMX ne peut jamais lire un objet d'une autre propriété, un écran interdit ni aucun champ `internal_notes`, et que l'historique reste intact après révocation ou anonymisation.
- **Critère de sortie :** 100 % des règles de cloisonnement, d'anti-IDOR, de révocation et d'anonymisation Loi 25 couvertes par des tests unitaires et d'intégration.

### Fil rouge transverse : Propriété pilote fictive de bout en bout
Pour valider chaque phase dans des conditions réalistes avant d'élargir le périmètre, nous construisons et enrichissons progressivement une **commande de jeu d'essai reproductible (`manage.py seed_pilot_data`)** modélisant un scénario complet :
- **1 propriété pilote** (`P-0001-chalet-pilote`, avec 1 bâtiment, 1 espace, 1 composante et 1 équipement),
- **1 propriétaire** (`OWNER`), **1 intendant** (`STEWARD_LEAD`), **1 fournisseur** (`CONTRACTOR`),
- **1 visite BSI** → **1 observation qualifiée** (`DEFECT`) → **1 intervention (`T-0001`)** assignée, documentée et clôturée de bout en bout.

### Phase 2 — Le Dossier Patrimonial (`properties`, `timeline`)
- Modèles `Property`, `Building`, `Space`, `Component`, `Equipment`, `ActivityLog`.
- Implémentation de l'**Écran 2 (Propriété)** avec navigation HTMX par onglets et vue adaptée Intendant / Propriétaire.
- Reprise complète des champs humains (Section A) et du profil technique `D01`–`D13` (Section B).
- **Critère de sortie :** Un intendant peut créer une propriété complète, ses bâtiments, ses équipements et voir son fil d'activité s'alimenter.

### Phase 3 — Moteur d'Inspections Terrain (`inspections`)
- Modèles `InspectionTemplate`, `InspectionPoint` (avec `implementation_wave`), `Visit`, `Observation` intégrant `client_sync_id` et `revision`.
- Commande de seed (`manage.py seed_artec_template`) chargeant les **23 points du Noyau (`C01`–`C23`)** et le catalogue des **13 modules (`D01`–`D13`)** : les **6 modules MVP (`MVP_WAVE_1` : `D01`, `D02`, `D03`, `D07`, `D10`, `D13`) actifs**, et les **7 modules Vague 2 (`WAVE_2_PLANNED` : `D04`, `D05`, `D06`, `D08`, `D09`, `D11`, `D12`) enregistrés et prêts à activer**.
- Interface mobile-first de saisie de visite avec sauvegarde atomique HTMX par point (compatible future file de synchronisation différée).
- Workflow `IN_PROGRESS` → `TO_REVIEW` → `VALIDATED_SHARED` avec comparaison possible avec la visite précédente sur chaque point.
- **Critère de sortie :** Réalisation d'un BSI complet de bout en bout sur mobile et génération de la vue rapport propriétaire sans fuite des notes internes.

### Phase 4 — Opérations, Travaux & Portail Fournisseur (`operations`)
- Modèles `Intervention` et `Project`.
- Extraction semi-automatique des cartes `T-XXXX` depuis les observations `DEFECT` / `SAFETY`.
- Gestion de l'entretien préventif récurrent lié aux `Equipment` (`next_service_due_at`).
- Formulaire de demande côté Propriétaire (`OWNER_REQUEST`).
- Portail épuré **Fournisseur** (consultation mission assignée, mise à jour statut, saisie `contractor_report`, vérification finale par l'intendant).
- **Critère de sortie :** Boucle complète *Constat initial → Intervention assignée → Rapport fournisseur → Clôture intendant* validée.

### Phase 5 — Nextcloud, Mémoire Documentaire & Participants (`documents`, `participants`, `integrations`)
- Intégration du client **Nextcloud WebDAV** (`NextcloudClient`) avec stockage local fallback en environnement de dev/test.
- Modèles `Media` (photos terrain avant/pendant/après) et `Document` (contrats, plans, factures, garanties, rapports PDF générés avec WeasyPrint).
- Proxy de téléchargement sécurisé Django vérifiant les permissions avant de streamer depuis Nextcloud.
- Implémentation des **Écrans 4 (Participants)** et **5 (Mémoire documentaire)**.
- **Critère de sortie :** Upload photo depuis mobile lors d'une visite visible dans Nextcloud et téléchargeable de façon sécurisée selon le rôle.

### Phase 6 — Tableaux de bord, Twenty CRM & Mise en production (`dashboard`, `integrations`)
- Implémentation de l'**Écran 1 (Tableau de bord)** pour chacun des 3 rôles (KPIs, alertes sécurité, échéances préventives, activité récente).
- Connecteur léger **Twenty CRM** (résolution/liaison sécurisée des `twenty_contact_id` dans l'interface intendant).
- Export / archivage PDF soigné des rapports de visite validés + **projection Markdown + YAML synchronisée vers Nextcloud** (cloisonnée `dossier-client/` vs `interne-artefact/` pour lecture IA et souveraineté Obsidian).
- Durcissement sécurité (CSRF, CSP, limites upload, sauvegardes PostgreSQL/Nextcloud, tâches d'anonymisation Loi 25).
- **Critère de sortie :** Premier pilote réel sur une propriété Artefact en conditions réelles.

### Post-MVP — Vague 2 (Planifiée après le pilote)
- Activation des **7 modules complémentaires (`D04`, `D05`, `D06`, `D08`, `D09`, `D11`, `D12`)** dans une révision mineure du template.
- **Mode terrain hors-ligne (PWA / IndexedDB)** s'appuyant sur les `client_sync_id` et `revision` déjà en place pour stocker les brouillons localement et synchroniser au retour du réseau.
