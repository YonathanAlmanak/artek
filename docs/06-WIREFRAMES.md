# 06 — Wireframes Fonctionnels des 5 Écrans Fondamentaux (Étape F)

---

## 1. Distinction méthodologique : Wireframe vs Prototype vs Application

| Artefact | Nature | Objectif | Ce qu'il contient / exclut |
| :--- | :--- | :--- | :--- |
| **Wireframe (présent document)** | Schéma structurel basse/moyenne fidélité (zoning) | Valider l'organisation de l'information, les priorités visuelles et **les différences concrètes entre rôles** | Zones fonctionnelles, hiérarchie, actions, champs visibles ou masqués. **Aucun CSS définitif, aucune logique serveur.** |
| **Prototype** *(ex. `artefact-capture/index.html`)* | Maquette interactive statique | Tester l'ergonomie terrain (taille des boutons, flux de saisie mobile) | Données factices en mémoire navigateur, pas de base PostgreSQL ni de RBAC serveur. |
| **Application fonctionnelle** *(ARTEC Django + HTMX)* | Logiciel de production | Exploiter le dossier patrimonial réel avec sécurité serveur | PostgreSQL, Nextcloud proxyfié, Twenty CRM, tests automatisés. |

---

## 2. Matrice comparative des 5 écrans selon les 3 profils

```mermaid
flowchart LR
    LOGIN["Connexion ARTEC"] --> ROLE{"Profil utilisateur"}
    ROLE -- "Intendant" --> NAV_INT["5 écrans complets :\nTableau de bord | Propriétés | Inspections & Ops | Participants | Mémoire doc"]
    ROLE -- "Propriétaire" --> NAV_PROP["5 écrans adaptés :\nAccueil | Ma Propriété | Suivi & Demandes | Équipe & Intervenants | Documents"]
    ROLE -- "Fournisseur" --> NAV_FOURN["Portail ciblé (même app) :\nMes Missions | Détail Mission & Lieu | Mes Documents de mission"]
```

| Écran fondamental | Intendant | Propriétaire | Fournisseur / Sous-traitant |
| :--- | :--- | :--- | :--- |
| **1. Tableau de bord** | Portefeuille multi-propriétés, alertes sécurité, visites à relire, travaux à vérifier | Vue rassurante de ses biens, dernier résumé validé, travaux en cours, bouton *Faire une demande* | Liste unique de **ses missions assignées** (`À faire`, `En cours`, `À vérifier`, `Clôturées`) |
| **2. Propriété** | Dossier complet : identité, Section A, profil `D01`–`D13`, bâtis/composantes/équipements, chronologie, **Notes internes 🔒**, lien Twenty | Dossier complet **sans notes internes**, sans lien Twenty/Nextcloud, profil affiché en clair | **Pas d'accès au dossier complet.** Encart minimal contextualisé dans la mission (adresse, espace ciblé, fiche de l'équipement concerné uniquement) |
| **3. Inspections & Opérations** | Saisie visite mobile (23 pts + 6 modules MVP), revue, extraction `T-XXXX`, assignation fournisseur, clôture | Rapports de visites `VALIDATED_SHARED`, suivi d'avancement des travaux, soumission de demandes | Fiche d'exécution de mission uniquement : consignes, photos initiales, dépôt rapport + photos avant/après |
| **4. Participants** | Annuaire complet, liens Twenty CRM, gestion des droits `PropertyMembership`, notes internes 🔒 | Annuaire de confiance filtré (`OWNER_VISIBLE`) : intendant, copropriétaires, intervenants validés (zéro PII CRM) | **Écran bloqué (HTTP 403).** Ne voit que le nom de l'intendant référent dans sa mission |
| **5. Mémoire documentaire** | Tous documents Nextcloud, gestion visibilité (`INTERNAL_ONLY` / `OWNER` / `CONTRACTOR`), archivage/versions | Documents `OWNER_VISIBLE` (factures masquées si `can_view_financials=False`), zéro document interne | **Vue restreinte « Documents de mission »** : uniquement pièces marquées `CONTRACTOR_SHARED` sur ses missions + ses propres dépôts |

---

## 3. Écran 1 — TABLEAU DE BORD

### 3.1 Variante Intendant *(Pilotage multi-propriétés)*

```text
+-----------------------------------------------------------------------------------+
| [ARTEC]   Tableau de bord | Propriétés | Inspections & Ops | Participants | Docs  |
|                                              [ + Nouvelle visite ]  [ Intendant ] |
+-----------------------------------------------------------------------------------+
| FILTRES : [ Toutes les propriétés v ] [ Priorité v ]   Recherche : [__________]   |
+-----------------------------------------------------------------------------------+
| KPIS SYNTHÈSE                                                                     |
| +-----------------+  +-----------------+  +-----------------+  +----------------+ |
| | Propriétés      |  | Alertes actives |  | Visites à relire|  | Travaux ouverts| |
| | 12 actives      |  | 3 Sécurité/Déf. |  | 2 en attente    |  | 7 (2 à vérifier| |
| +-----------------+  +-----------------+  +-----------------+  +----------------+ |
+---------------------------------------+-------------------------------------------+
| TÂCHES PRIORITAIRES & ALERTES         | VISITES & INTERVENTIONS À VENIR           |
| - [SÉCURITÉ] P-0001 : Détecteur CO    | - 03 déc : Visite Hivernage — P-0004      |
|   expiré (C23) -> [Créer T-XXXX]      | - 05 déc : Plomberie Tremblay — T-0012    |
| - [À VÉRIFIER] T-0008 rapport reçu    | - 12 déc : Échéance ramonage — P-0001     |
| - [DEMANDE PROP.] P-0003 bruit pompe  |                                           |
+---------------------------------------+-------------------------------------------+
| PORTEFEUILLE PROPRIÉTÉS               | ACTIVITÉ RÉCENTE (Toutes visibilités)     |
| +-----------------+ +---------------+ | 16:40 T-0008 passé À VÉRIFIER (Fourn.)    |
| | P-0001 Ste-Émél.| | P-0002 Sutton | | 14:15 Visite V-0102 publiée               |
| | À surveiller    | | Sain          | | Hier  Note interne 🔒 ajoutée sur P-0003  |
| +-----------------+ +---------------+ |                                           |
+-----------------------------------------------------------------------------------+
```

### 3.2 Variante Propriétaire *(Clarté & sérénité patrimoniale)*

```text
+-----------------------------------------------------------------------------------+
| [ARTEC]   Accueil | Ma Propriété | Suivi & Demandes | Intervenants | Documents    |
| Bien affiché : [ P-0001 — Chalet Ste-Émélie v ]             [ + Faire une demande]|
+-----------------------------------------------------------------------------------+
| SYNTHÈSE DE VOTRE PROPRIÉTÉ                                                       |
| +-------------------------------------------------------------------------------+ |
| | État général : [● À surveiller — 1 point mineur suivi]                        | |
| | Votre intendant : Yonathan  |  Dernière visite validée : 23 nov 2026 (BSI)    | |
| | Prochaine visite recommandée : Printemps 2027 (Réouverture d'eau)             | |
| +-------------------------------------------------------------------------------+ |
+---------------------------------------+-------------------------------------------+
| DERNIER RÉSUMÉ DE VISITE (UC-03)      | TRAVAUX & DEMANDES EN COURS               |
| "Toiture tôle impeccable, vide        | - [PLANIFIÉ] T-0004 Soupape chauffe-eau   |
|  sanitaire sec. Soupape chauffe-eau   |   Intervention prévue : 05 déc            |
|  à remplacer préventivement."         | - [DEMANDE] Bruit pompe puisard (en revue)|
| [ Consulter le rapport V-0101 -> ]    |                                           |
+---------------------------------------+-------------------------------------------+
| ENTRETIENS PRÉVENTIFS À VENIR         | ACTIVITÉ RÉCENTE (OWNER_VISIBLE seul.)    |
| - Test d'eau du puits (échéance mai)  | - 28 nov : Facture toiture ajoutée        |
| - Vidange fosse septique (été 2027)   | - 24 nov : Rapport BSI V-0101 partagé     |
+---------------------------------------+-------------------------------------------+
```

### 3.3 Variante Fournisseur *(Portail missions assignées uniquement)*

```text
+-----------------------------------------------------------------------------------+
| [ARTEC — Espace Partenaire]   Mes Missions              [ Plomberie Tremblay inc. ]|
+-----------------------------------------------------------------------------------+
| MES INTERVENTIONS ASSIGNÉES                                                       |
| Onglets : [ À faire / En cours (2) ]  [ En attente validation (1) ] [ Clôturées ] |
+-----------------------------------------------------------------------------------+
| +-------------------------------------------------------------------------------+ |
| | [PLANIFIÉ] T-0004 — Remplacement soupape chauffe-eau                          | |
| | Propriété : P-0001 Ste-Émélie (124 ch. du Lac)  |  Créneau : 05 déc 09h-12h   | |
| | Intendant référent : Yonathan                   |  [ Ouvrir la mission -> ]   | |
| +-------------------------------------------------------------------------------+ |
| | [EN COURS] T-0011 — Inspection clapet pompe puisard                           | |
| | Propriété : P-0003 Rawdon                       |  Échéance : 08 déc          | |
| |                                                 |  [ Déposer rapport -> ]     | |
| +-------------------------------------------------------------------------------+ |
+-----------------------------------------------------------------------------------+
```

---

## 4. Écran 2 — PROPRIÉTÉ *(Le dossier patrimonial vivant)*

### 4.1 Variante Intendant *(Dossier complet + outils de gestion)*

```text
+-----------------------------------------------------------------------------------+
| EN-TÊTE PATRIMONIAL (Intendant)                                                   |
| [Photo façade] P-0001 — Chalet de Ste-Émélie         État : [● À SURVEILLER v]    |
|                124 ch. du Lac | Bâti ~1978 | Statut : ACTIF | Lien Twenty [↗]     |
|                [ + Démarrer une visite ]  [ + Ajouter bâtiment / équipement ]     |
+-----------------------------------------------------------------------------------+
| ONGLETS HTMX : [ Portrait & Histoire ] [ Bâtiments & Espaces ] [ Composantes ]    |
|                [ Équipements ] [ Profil D01-D13 ] [ Chronologie ] [ Notes 🔒 ]    |
+-----------------------------------------------------------------------------------+
| +-------------------------------------+ +---------------------------------------+ |
| | MÉMOIRE HUMAINE (Section A) [Éditer]| | COMPOSANTES & ÉQUIPEMENTS CLÉS          | |
| | - Histoire : Bâti en 1978 par...    | | [Toiture tôle]    Bon état (2021)     | |
| | - Attachement/Craintes : Toiture... | | [Fondation béton] Indice fissure      | |
| | - Mode de vie : Fermé l'hiver       | | [Chauffe-eau 60g] À surveiller (2015) | |
| +-------------------------------------+ +---------------------------------------+ |
| | CONSIGNES D'ACCÈS (Loi 25)  [Éditer]| | PROFIL TECHNIQUE (6 MVP + 7 Vague 2)    | |
| | "Boîte à clé 4821 derrière cabanon" | | Actifs : D01 Puits, D02 Fosse, D03... | |
| +-------------------------------------+ +---------------------------------------+ |
| | 🔒 NOTES INTERNES ARTEFACT (Visible Intendant uniquement)                       | |
| | "Propriétaire sensible aux délais ; vérifier déneigement avant chaque visite."  | |
| +-------------------------------------------------------------------------------+ |
```

### 4.2 Variante Propriétaire *(Consultation patrimoniale & récit de vie)*

```text
+-----------------------------------------------------------------------------------+
| EN-TÊTE PATRIMONIAL (Propriétaire)                                                |
| [Photo façade] Chalet de Ste-Émélie                  État : [● À SURVEILLER]      |
|                Ste-Émélie-de-l'Énergie | Bâti ~1978  | Intendant : Yonathan       |
+-----------------------------------------------------------------------------------+
| ONGLETS HTMX : [ Portrait & Histoire ] [ Bâtiments & Espaces ] [ Composantes ]    |
|                [ Équipements ] [ Caractéristiques ] [ Chronologie ]               |
|  (Absent : onglet Notes 🔒, boutons de gestion admin, identifiants Twenty/NC)     |
+-----------------------------------------------------------------------------------+
| +-------------------------------------+ +---------------------------------------+ |
| | HISTOIRE & PROJETS DU LIEU          | | ÉTAT DE VOS COMPOSANTES & ÉQUIPEMENTS   | |
| | - Histoire : Bâti en 1978 par...    | | [Toiture tôle]    Bon état (2021)     | |
| | - Projets rêvés : Véranda...        | | [Fondation béton] Suivi mineur        | |
| |   [ Compléter notre histoire ]      | | [Chauffe-eau 60g] Entretien recommandé| |
| +-------------------------------------+ +---------------------------------------+ |
| | CARACTÉRISTIQUES RECONNUES DU BIEN  | | PROCHAINS ENTRETIENS PRÉVENTIFS         | |
| | • Puits artésien  • Fosse septique  | | • Test d'eau : mai 2027               | |
| | • Chauffage bois  • Hivernage       | | • Ramonage poêle : octobre 2027       | |
| +-------------------------------------+ +---------------------------------------+ |
```

### 4.3 Variante Fournisseur *(Encart contextuel limité à la mission)*

```text
+-----------------------------------------------------------------------------------+
| ACCÈS LIEU & ÉQUIPEMENT CIBLÉ (Affiché dans la fiche mission T-0004 uniquement)   |
| (Le fournisseur ne voit ni la Section A, ni les autres composantes, ni l'état)    |
+-----------------------------------------------------------------------------------+
| Propriété : Chalet de Ste-Émélie — 124 ch. du Lac (GPS : 46.21, -73.81)           |
| Espace d'intervention : Résidence principale > Sous-sol > Salle mécanique         |
| Équipement ciblé : Chauffe-eau Giant 60 gal (Modèle X, fabriqué 2015)             |
| Consignes temporaires de mission : "Clé dans boîte 4821 (valide jusqu'au 06 déc)" |
+-----------------------------------------------------------------------------------+
```

---

## 5. Écran 3 — INSPECTIONS ET OPÉRATIONS

### 5.1 Variante Intendant — Saisie Terrain *(Mobile / Tablette)* & Pilotage Bureau

```text
+-----------------------------------+  +--------------------------------------------+
| TERRAIN MOBILE (Visite V-0101)    |  | BUREAU (Pilotage Opérations P-0001)        |
| P-0001 | BSI | [24 médias]        |  | [Visites][Interventions][Projets][Prév.]   |
| [0][A][B][C.23][D.Mod][E.Clôt]    |  | +----------------------------------------+ |
+-----------------------------------+  | | T-0004 Soupape chauffe-eau [PLANIFIÉ]  | |
| B. PROFIL -> ACTIVE Dxx EN LIVE   |  | | Source : V-0101 (C15 Défectuosité)     | |
| [x] D01 Puits      [x] D07 Hivern.|  | | Assigné : Plomberie Tremblay           | |
| [ ] D06 Thermopompe (Vague 2)     |  | | Visibilité : [PROP + FOURN v]          | |
+-----------------------------------+  | | 🔒 Note interne : "Comparer 2 devis"   | |
| C15 Chauffe-eau                   |  | +----------------------------------------+ |
| [RAS][Ind][Déf*][Séc][N/I] (HTMX) |  | | T-0005 Garde-corps galerie [À VÉRIFIER]| |
| Note : [Soupape suinte légèrement]|  | | Rapport fournisseur reçu -> [Clôturer] | |
| [📷 Photo] [📎 Doc] [Brouillon ✓] |  | +----------------------------------------+ |
| Note interne 🔒 : [À surveiller]  |  |                                            |
+-----------------------------------+  +--------------------------------------------+
```
*Préparation hors-ligne :* chaque carte `Cxx` / `Dxx` porte son propre `client_sync_id` et déclenche une sauvegarde atomique avec indicateur d'état (`Enregistré` / `En attente`).

### 5.2 Variante Propriétaire *(Rapports validés, suivi travaux & demandes)*

```text
+-----------------------------------------------------------------------------------+
| INSPECTIONS & TRAVAUX — Chalet de Ste-Émélie              [ + Soumettre demande ] |
| Onglets : [ Rapports de visite (2) ] [ Travaux & Interventions (3) ] [ Projets ]  |
+-----------------------------------------------------------------------------------+
| RAPPORT V-0101 — Bilan de Santé Initial (23 nov 2026) — Validé                    |
| • Ce qui va bien : Toiture saine, vide sanitaire sec...                           |
| • Résumé : 2 points à planifier (soupape chauffe-eau, détecteur CO).              |
| • Détail des 23 points & modules : [ Déplier la grille ]   [ Télécharger PDF ↓ ]  |
+-----------------------------------------------------------------------------------+
| SUIVI DES INTERVENTIONS (Chaîne transparente sans notes internes)                 |
| +-------------------------------------------------------------------------------+ |
| | T-0004 — Soupape chauffe-eau                        Statut : [PLANIFIÉ 05 déc]| |
| | 1. Constat initial (23 nov) -> 2. Travaux prévus -> 3. Vérification finale    | |
| +-------------------------------------------------------------------------------+ |
```

### 5.3 Variante Fournisseur *(Exécution mission & rapport)*

```text
+-----------------------------------------------------------------------------------+
| MISSION T-0004 — Remplacement soupape chauffe-eau        Statut : [ EN COURS v ]  |
+-----------------------------------------------------------------------------------+
| CONSTAT INITIAL PARTAGÉ & PIÈCES UTILES                                           |
| Description : Légère fuite à la soupape de décharge (constatée le 23/11).         |
| Médias / Plans partagés : [Photo_C15_avant.jpg]  [Schema_plomberie.pdf]           |
+-----------------------------------------------------------------------------------+
| MON RAPPORT D'INTERVENTION (Envoi vers Intendant)                                 |
| Avancement : ( ) Planifié   (•) En cours   ( ) Terminé — À vérifier               |
| Compte rendu technique : [______________________________________________________] |
| Photos Pendant / Après : [ 📷 Ajouter photo ]   [thumb_apres.jpg]                 |
| Facture / Garantie PDF : [ 📎 Joindre document ]                                  |
|                                              [ Enregistrer et transmettre -> ]    |
+-----------------------------------------------------------------------------------+
```

---

## 6. Écran 4 — PARTICIPANTS

### 6.1 Variante Intendant *(Gouvernance + passerelle Twenty CRM)*

```text
+-----------------------------------------------------------------------------------+
| PARTICIPANTS — P-0001                                     [ + Ajouter participant]|
+-----------------------------------------------------------------------------------+
| Filtres : [ Tous ] [ Propriétaires ] [ Occupants ] [ Intendants ] [ Fournisseurs ]|
+-----------------------------------------------------------------------------------+
| +-------------------------------------------------------------------------------+ |
| | Camille Lavoie        | Propriétaire (Principal) | Compte ARTEC : Actif       | |
| | Accès : Propriété + Financiers | Twenty CRM : [Ouvrir fiche Twenty ↗]         | |
| | [ Modifier droits PropertyMembership ]                                        | |
| +-------------------------------------------------------------------------------+ |
| | Plomberie Tremblay    | Fournisseur (Plomberie)  | Compte ARTEC : Actif       | |
| | Missions : T-0004 (Planifiée) | Twenty CRM : [Fiche Twenty ↗]                 | |
| | 🔒 Note interne : "Fiable l'hiver, tarif horaire confirmé."                   | |
| +-------------------------------------------------------------------------------+ |
```

### 6.2 Variante Propriétaire *(Annuaire de confiance filtré `OWNER_VISIBLE`)*

```text
+-----------------------------------------------------------------------------------+
| ÉQUIPE & INTERVENANTS — Chalet de Ste-Émélie                                      |
+-----------------------------------------------------------------------------------+
| VOTRE ÉQUIPE ARTEFACT                                                             |
| • Yonathan — Intendant principal                                                  |
+-----------------------------------------------------------------------------------+
| PROPRIÉTAIRES & OCCUPANTS AUTORISÉS                                               |
| • Camille Lavoie (Propriétaire principal) | • Marc Lavoie (Occupant lecture seule)|
+-----------------------------------------------------------------------------------+
| FOURNISSEURS & PROFESSIONNELS INTERVENUS SUR VOTRE PROPRIÉTÉ                      |
| • Plomberie Tremblay inc. — Plomberie (Mission T-0004)                            |
|  (Aucune note interne, aucun lien Twenty CRM, aucun numéro/courriel exposé)       |
+-----------------------------------------------------------------------------------+
```

### 6.3 Variante Fournisseur *(Accès refusé)*

```text
+-----------------------------------------------------------------------------------+
| [403 — Accès restreint]                                                           |
| L'annuaire des participants de la propriété n'est pas accessible aux partenaires. |
| Pour toute question sur une intervention, contactez votre intendant référent      |
| affiché sur la fiche de votre mission.     [ <- Retour à Mes Missions ]           |
+-----------------------------------------------------------------------------------+
```

---

## 7. Écran 5 — MÉMOIRE DOCUMENTAIRE

### 7.1 Variante Intendant *(Gouvernance complète Nextcloud)*

```text
+-----------------------------------------------------------------------------------+
| MÉMOIRE DOCUMENTAIRE — P-0001                            [ + Déposer un document ]|
+-----------------------------------------------------------------------------------+
| Catégories : [Tous][Contrats][Plans][Factures][Garanties][Rapports][Tests][Arch.] |
| Visibilité : [ Toutes v ]   Recherche : [__________]   [ Inclure archives ( ) ]   |
+-----------------------------------------------------------------------------------+
| TITRE                    | CATÉGORIE | LIÉ À          | VISIBILITÉ | ACTION       |
|--------------------------|-----------|----------------|------------|--------------|
| Rapport BSI V-0101.pdf   | Rapport   | Visite V-0101  | Prop [v]   | [↓] [Arch.]  |
| Test eau puits 2026.pdf  | Test eau  | Équip. Puits   | Prop [v]   | [↓] [Rempl.] |
| Facture toiture 2021.pdf | Facture   | Comp. Toiture  | Prop [v]   | [↓]          |
| Plan sous-sol.pdf        | Plan      | Résidence      | Prop+F [v] | [↓]          |
| Note assureur.pdf        | Archive   | Propriété      | 🔒 INT [v] | [↓]          |
+-----------------------------------------------------------------------------------+
```

### 7.2 Variante Propriétaire *(Archives partagées & respect droits financiers)*

```text
+-----------------------------------------------------------------------------------+
| DOCUMENTS & ARCHIVES — Chalet de Ste-Émélie              [ + Ajouter un document ]|
+-----------------------------------------------------------------------------------+
| Catégories : [Tous][Contrats][Plans][Factures*][Garanties][Rapports][Tests d'eau] |
| Recherche : [__________]   (* Onglet Factures masqué si can_view_financials=False)|
+-----------------------------------------------------------------------------------+
| TITRE                    | CATÉGORIE | LIÉ À          | DATE       | ACTION       |
|--------------------------|-----------|----------------|------------|--------------|
| Rapport BSI V-0101.pdf   | Rapport   | Visite V-0101  | 24/11/2026 | [Télécharger]|
| Test eau puits 2026.pdf  | Test eau  | Équip. Puits   | 14/08/2026 | [Télécharger]|
| Facture toiture 2021.pdf | Facture   | Comp. Toiture  | 12/07/2021 | [Télécharger]|
| Plan sous-sol.pdf        | Plan      | Résidence      | 1998       | [Télécharger]|
| (Note assureur.pdf et tous documents INTERNAL_ONLY sont absents côté serveur)     |
+-----------------------------------------------------------------------------------+
```

### 7.3 Variante Fournisseur *(Uniquement pièces partagées sur ses missions)*

```text
+-----------------------------------------------------------------------------------+
| MES DOCUMENTS DE MISSION (Accès strictement borné à mes interventions actives)    |
+-----------------------------------------------------------------------------------+
| MISSION | DOCUMENT                      | TYPE     | SENS        | ACTION         |
|---------|-------------------------------|----------|-------------|----------------|
| T-0004  | Plan sous-sol.pdf             | Plan     | Partagé INT | [Télécharger]  |
| T-0004  | Facture_Tremblay_T0004.pdf    | Facture  | Mon dépôt   | [Voir / Rempl.]|
| (Aucune visibilité sur l'historique documentaire complet de la propriété)         |
+-----------------------------------------------------------------------------------+
```
