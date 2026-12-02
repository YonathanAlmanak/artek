# 01 — Vision Produit & Principes Fondateurs d'ARTEC

> **Projet :** ARTEC — Plateforme d'intendance et de gestion patrimoniale  
> **Organisation :** Agence Artefact  
> **Statut :** Document de cadrage (Phase Conception — Avant implémentation)

---

## 1. Mission et principe fondateur

**ARTEC** est une plateforme SaaS d'intendance patrimoniale conçue pour permettre aux propriétaires et aux intendants de **prendre soin des propriétés, d'en assurer le suivi rigoureux et d'en préserver la mémoire à long terme**.

> **Principe fondateur :**  
> **Chaque propriété possède un dossier patrimonial vivant.**  
> La propriété est le centre de gravité du système. Les visites, inspections, observations et interventions enrichissent sa mémoire chronologique **sans jamais effacer ni écraser les informations antérieures**.

### Ce que rassemble progressivement le dossier vivant

1. **Identité et caractéristiques** : localisation, type de bien, année de construction, profil technique (puits, fosse, chauffage, hivernage, etc.).
2. **Histoire et dimension humaine** : racines du lieu, attachements, inquiétudes et rêves des propriétaires (hérités de la section A *La Rencontre*).
3. **Bâtiments, espaces et composantes** : structure physique durable (toiture, fondations, enveloppe, galeries, dépendances).
4. **Équipements et systèmes techniques** : appareils à cycle de vie propre (chauffe-eau, thermopompe, pompe de puisard, VRC, poêle à bois).
5. **Inspections et observations** : constats datés sur une grille structurée (Noyau 23 points + Modules spécifiques).
6. **Interventions et travaux** : actions correctives et entretien préventif, du constat initial jusqu'à la preuve de résolution.
7. **Projets** : chantiers coordonnés regroupant plusieurs interventions et budgets.
8. **Participants** : propriétaires, occupants, intendants, fournisseurs et professionnels avec habilitations ciblées.
9. **Mémoire documentaire** : contrats, plans, factures, garanties, photographies, croquis et rapports archivés dans Nextcloud.
10. **Historique complet** : journal chronologique immuable de la vie du lieu.

---

## 2. Profils utilisateurs et cloisonnement des responsabilités

ARTEC est **une application unique** dotée d'interfaces adaptées au rôle et de permissions strictement vérifiées **côté serveur** :

| Profil | Objectif principal | Périmètre d'accès | Restrictions critiques |
| :--- | :--- | :--- | :--- |
| **Propriétaire** | Suivre la santé de son bien en toute sérénité | Ses propriétés, rapports validés, observations/documents partagés (`OWNER_VISIBLE`), suivi des interventions/projets, soumission de demandes | **Aucun accès** aux notes internes Artefact (`INTERNAL_ONLY`), ni aux dossiers d'autres clients |
| **Intendant** | Piloter les propriétés au quotidien et sur le terrain | Dossier complet des propriétés gérées, visites, grilles, notes internes, coordination fournisseurs, validation des rapports, lien Twenty CRM | Accès journalisé ; respect strict de la séparation PII (Loi 25) |
| **Fournisseur / Sous-traitant** | Exécuter efficacement une mission assignée | Uniquement les interventions qui lui sont assignées, consignes d'accès/sécurité utiles, médias et documents partagés (`CONTRACTOR_SHARED`), saisie d'avancement et rapport | **Aucun accès** aux autres interventions, au récit humain (Section A), aux coûts globaux, ni aux notes internes |

---

## 3. Distinction conceptuelle des objets métier

Pour éviter la confusion fréquente des logiciels immobiliers génériques (qui mélangent un bâtiment avec une simple fiche de tâche), ARTEC impose une séparation stricte de 9 concepts :

```mermaid
flowchart TB
    P["Propriété (Objet permanent)"] --> B["Bâtiment & Espace (Structure)"]
    B --> C["Composante (Élément physique du bâti)"]
    B --> E["Équipement (Système à cycle de vie propre)"]
    P --> V["Visite (Événement daté)"]
    V --> O["Observation (Constat figé dans le temps)"]
    O -. "peut concerner" .-> C
    O -. "peut concerner" .-> E
    O -. "peut déclencher" .-> I["Intervention (Action corrective / préventive)"]
    PR["Projet (Ensemble organisé de travaux)"] --> I
    D["Document & Média (Archive Nextcloud)"] -. "documente" .-> P
    D -. "prouve" .-> O
    D -. "justifie" .-> I
    PA["Participant (Personne / Entreprise)"] -. "intervient sur" .-> P
    PA -. "exécute" .-> I
```

---

## 4. Identité visuelle et direction UX/UI

ARTEC doit évoquer **la confiance, le soin, la compétence et la pérennité**, loin de l'austérité d'un progiciel administratif traditionnel.

- **Palette chromatique envisagée** :
  - **Vert forêt profond** (`#2E3D30` / nuances de sauge sombre) : ancrage patrimonial, calme, identité Artefact.
  - **Noir graphite** (`#1F2421` / `#212529`) : lisibilité typographique élevée, sobriété.
  - **Or champagne** (`#C5A059` / déclinaisons chaudes) : accent de précision et de qualité haut de gamme.
  - **Fonds ivoire / blanc cassé** (`#F9F8F5`) et cartes blanc pur (`#FFFFFF`) : respiration visuelle et espace blanc généreux.
- **Codes sémantiques terrain conservés** (hérités de la fiche terrain) :
  - `RAS` (Vert), `Indice` (Ambre/Or), `Défectuosité` (Orange brûlé), `Sécurité` (Rouge), `Non inspecté` (Gris ardoise).
- **Ergonomie bi-contexte** :
  - **Bureau (ordinateur)** : lecture confortable, comparaison multi-visites, gestion documentaire, pilotage des projets.
  - **Terrain (téléphone / tablette)** : cibles tactiles larges, saisie rapide des statuts à une main, prise de photo directe (`capture="environment"`), navigation par ancres.

---

## 5. Pédagogie : distinguer les 5 écrans fondamentaux

L'application s'organise autour de cinq espaces cohérents dont le contenu s'adapte dynamiquement au rôle connecté :

1. **Tableau de bord** : poste de pilotage (alertes, tâches prioritaires, visites et travaux à venir, activité récente).
2. **Propriété** : le dossier patrimonial vivant (identité, portrait humain, bâtiments/espaces, composantes, équipements, état général et chronologie).
3. **Inspections et Opérations** : le cœur opérationnel (visites, grilles d'inspection 23 points + modules, observations, recommandations, interventions correctives/préventives).
4. **Participants** : l'écosystème humain autour du bien (propriétaires, occupants, intendants, fournisseurs, professionnels, permissions et passerelle Twenty CRM).
5. **Mémoire documentaire** : les archives pérennes (contrats, plans, factures, garanties, photos, rapports générés, indexés dans PostgreSQL et hébergés dans Nextcloud).
