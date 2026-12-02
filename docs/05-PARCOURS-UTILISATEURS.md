# 05 — Parcours Utilisateurs Fondamentaux (Étape E)

> **Principe transversal :** Les trois parcours suivants s'articulent autour du même dossier patrimonial central dans ARTEC, tout en respectant le cloisonnement commercial/Loi 25 avec **Twenty CRM** et le stockage sécurisé dans **Nextcloud**.

---

## Parcours 1 — Un propriétaire découvre Artefact, devient client et intègre sa propriété

### Contexte & Objectif
Un propriétaire de résidence secondaire ou de bien patrimonial souhaite être accompagné dans le suivi à long terme de sa propriété. Le passage du prospect commercial (Twenty CRM) au client actif (ARTEC) doit être fluide, rassurant et conforme à la Loi 25.

### Étapes détaillées

1. **Découverte & qualification commerciale *(Hors ARTEC → Twenty CRM)*** :
   - Le propriétaire prend contact avec l'Agence Artefact (site web, recommandation).
   - L'intendant/conseiller crée la fiche personne, ses coordonnées complètes (courriel, téléphone, adresse de facturation) et l'opportunité commerciale dans **Twenty CRM**.
2. **Signature du mandat & création du dossier *(Twenty CRM → ARTEC)*** :
   - Une fois l'entente signée, l'intendant initialise la propriété dans **ARTEC** (`Property`, statut `ONBOARDING`, code ex. `P-0001-ste-emelie`).
   - Il renseigne la référence `twenty_deal_or_account_id` sur `Property` et crée le dossier racine dans Nextcloud (`nextcloud_root_path`).
   - Il crée le `Participant` (`OWNER`, `is_primary=True`, lié à `twenty_contact_id`) sans dupliquer téléphone ni coordonnées bancaires.
3. **Activation du portail propriétaire** :
   - L'intendant crée le compte `User` du propriétaire et lui attribue un `PropertyMembership` (`role=OWNER`, `can_view_financials=True`, `can_submit_requests=True`).
   - Le propriétaire reçoit un courriel d'activation sécurisé et définit son mot de passe.
4. **Première connexion & pré-remplissage rassurant** :
   - Le propriétaire découvre son espace épuré (*Tableau de bord* + fiche *Propriété* en statut `ONBOARDING`).
   - Il voit la date planifiée de sa première visite (**BSI — Bilan de Santé Initial**) avec son intendant attitré.
   - Optionnellement, il peut déjà déposer ses premiers documents existants (plans anciens, certificat de localisation, dernière facture de fosse) dans *Mémoire documentaire* ou partager des éléments de l'histoire du lieu (`story_roots`, `owner_dreams_projects`).

```mermaid
sequenceDiagram
    actor Prop as Propriétaire
    participant Twenty as Twenty CRM
    actor Int as Intendant Artefact
    participant ARTEC as ARTEC (Django + PG)
    participant NC as Nextcloud

    Prop->>Int: Demande d'information / Rencontre découverte
    Int->>Twenty: Crée Contact PII + Opportunité commerciale
    Prop->>Int: Signe le mandat d'intendance
    Int->>ARTEC: Crée Property (ONBOARDING) + lien twenty_id
    ARTEC->>NC: Initialise l'arborescence dossier propriété
    Int->>ARTEC: Crée Participant (OWNER) + PropertyMembership + User
    ARTEC-->>Prop: Envoie lien d'activation sécurisé
    Prop->>ARTEC: Se connecte, consulte date du BSI et dépose premiers plans
    ARTEC->>NC: Stocke les plans via proxy sécurisé
```

---

## Parcours 2 — Un intendant réalise une première visite (BSI) et constitue le dossier patrimonial

### Contexte & Objectif
C'est le moment fondateur du **dossier patrimonial vivant**. L'intendant se rend sur place avec son téléphone ou sa tablette, transforme la fiche terrain *Artefact — Capture Terrain & Photos* en données structurées, tout en préservant la dimension humaine et la confidentialité interne.

### Étapes détaillées

1. **Préparation de la visite** :
   - Au bureau ou avant d'arriver, l'intendant ouvre la propriété et crée une `Visit` de type `BSI` (`statut = IN_PROGRESS`), liée au modèle `InspectionTemplate` standard.
2. **Temps A — La Rencontre *(20 min humaines)*** :
   - Sur place avec le propriétaire, l'intendant capture l'histoire du lieu (`story_roots`), les inquiétudes (`owner_attachment_concerns`), les projets rêvés (`owner_dreams_projects`) et le mode de vie (`lifestyle_preferences`).
   - Il capture ou rattache les premières photos générales (4 façades, croquis papier photographiés) dans `Media` (`stage=GENERAL` ou `SKETCH`).
3. **Temps B — Profil de la propriété *(Aiguillages D01–D13)*** :
   - L'intendant coche les caractéristiques réelles du bien (`D01` Puits, `D02` Fosse septique, `D03` Chauffage bois, `D07` Chalet fermé l'hiver, `D10` Vide sanitaire, `D13` Dépendances, etc.).
   - En HTMX, l'interface active dynamiquement les modules d'inspection correspondants dans la section D.
4. **Temps C & D — Inspection systématique (23 points + Modules actifs)** :
   - L'intendant parcourt `C01` à `C23` et les modules `Dxx` activés.
   - Pour chaque point, il touche la pilule de statut (`RAS`, `Indice`, `Défectuosité`, `Sécurité`, `Non inspecté`), dicte/saisit une note factuelle, et prend des photos directement (`capture="environment"`), envoyées vers Nextcloud via ARTEC.
   - S'il relève un appareil important (ex. `C15` Chauffe-eau fabriqué en 2015, `D06` Thermopompe), il crée ou enrichit la fiche `Equipment` correspondante (marque, modèle, date fabrication, prochaine maintenance) et les `Building` / `Component` majeurs.
5. **Temps E — Clôture & séparation confidentielle** :
   - L'intendant rédige :
     1. *Ce qui va bien* (`positive_highlights`),
     2. *Résumé pour le propriétaire* (`owner_summary`),
     3. *Prochaine visite recommandée* (`next_visit_recommendation`),
     4. *Notes internes Artefact* (`internal_notes` — strictement invisibles du propriétaire et des fournisseurs).
   - La visite passe en statut `TO_REVIEW`.
6. **Revue au bureau, extraction des travaux & publication** :
   - De retour au bureau, l'intendant relit les constats. Pour chaque `Observation` marquée `DEFECT` ou `SAFETY`, ARTEC propose de générer en un clic une `Intervention` (`T-0001`, `T-0002`...) pré-reliée via `source_observation`.
   - Il ajuste les visibilités (`OWNER_VISIBLE` vs `INTERNAL_ONLY`), passe la propriété en `ACTIVE` et valide la visite (`VALIDATED_SHARED`).
   - ARTEC génère/archive le rapport PDF dans `Document` (`INSPECTION_REPORT`), enregistre l'événement dans `ActivityLog` et notifie le propriétaire.

```mermaid
flowchart TD
    A["1. Créer Visit BSI (IN_PROGRESS)"] --> B["2. Temps A : Histoire & Rencontre + Photos façades"]
    B --> C["3. Temps B : Cocher profil D01..D13"]
    C --> D["4. Temps C (23 pts) + Temps D (Modules activés)"]
    D --> E["Enrichir Building / Component / Equipment rencontrés"]
    D --> F["5. Temps E : Points positifs, Résumé client, Notes internes"]
    F --> G["6. Passer Visit en TO_REVIEW"]
    G --> H{"Constats DEFECT ou SAFETY ?"}
    H -- Oui --> I["Créer Interventions T-XXXX liées à source_observation"]
    H -- Non --> J["Valider synthèse & visibilités"]
    I --> J
    J --> K["7. Valider Visit (VALIDATED_SHARED) -> Rapport PDF + Notification Propriétaire"]
```

---

## Parcours 3 — Un fournisseur reçoit une mission, intervient et transmet son rapport

### Contexte & Objectif
Un entrepreneur spécialisé (couvreur, plombier, ramoneur, électricien) doit intervenir sur un problème identifié. Il doit recevoir exactement les informations utiles à son travail, **sans exposition des notes internes Artefact ni du reste du dossier patrimonial**, et sa clôture doit enrichir durablement la mémoire de la propriété.

### Étapes détaillées

1. **Attribution de la mission par l'intendant** :
   - Sur l'`Intervention` `T-0004` (ex. *Remplacement soupape et vérification chauffe-eau*, issue de l'observation `C15`), l'intendant sélectionne le `Participant` fournisseur (`assigned_participant`), vérifie que ce fournisseur possède un compte `User` + `PropertyMembership` (`role=CONTRACTOR`).
   - Il rédige les `contractor_instructions` (consignes d'accès, boîte à clé, sécurité) et marque uniquement les photos/plans utiles en `CONTRACTOR_SHARED`.
   - L'intervention passe à `SCHEDULED` avec une fenêtre de dates (`scheduled_start` / `scheduled_end`).
2. **Réception & consultation ciblée par le fournisseur** :
   - Le fournisseur reçoit une notification et se connecte à ARTEC.
   - Son interface n'affiche **que** ses missions assignées (`assigned_participant.user == current_user`).
   - Il consulte le constat initial partagé, les consignes d'accès, la localisation (`Building`/`Space`/`Equipment`) et les photos/documents `CONTRACTOR_SHARED`.
3. **Exécution terrain & suivi d'avancement** :
   - À son arrivée ou au démarrage, il passe le statut à `IN_PROGRESS` (tracé dans `ActivityLog`).
   - Il ajoute des photos `DURING_WORK` puis `AFTER_WORK` (`Media`), directement vers Nextcloud.
   - Travaux terminés, il rédige son compte rendu technique (`contractor_report`), dépose la facture ou garantie si applicable (`Document`), et passe le statut à `COMPLETED_TO_VERIFY`.
4. **Vérification & clôture patrimoniale par l'intendant** :
   - L'intendant est alerté sur son *Tableau de bord*.
   - Il vérifie les photos `AFTER_WORK` et le rapport, saisit le résultat final (`verification_outcome`), ajuste si besoin la fiche `Equipment` (ex. nouvelle date d'entretien `next_service_due_at`, ou remplacement complet via `replaced_by`), publie les éléments pertinents au propriétaire (`OWNER_VISIBLE`) et passe l'intervention à `CLOSED`.
   - **Mémoire préservée** : quiconque ouvre la fiche du chauffe-eau dans 5 ans retrouve le constat initial (`Observation`), les photos avant/après (`Media`), le rapport du plombier (`contractor_report`), la facture (`Document`) et la validation finale (`verification_outcome`).

```mermaid
sequenceDiagram
    actor Int as Intendant
    participant ARTEC as ARTEC (Django)
    actor Fourn as Fournisseur
    actor Prop as Propriétaire

    Int->>ARTEC: Assigne Intervention T-0004 au Fournisseur + consignes + médias CONTRACTOR_SHARED
    ARTEC-->>Fourn: Notification nouvelle mission planifiée
    Fourn->>ARTEC: Se connecte (accès restreint à T-0004 uniquement)
    Fourn->>ARTEC: Passe statut -> IN_PROGRESS
    Fourn->>ARTEC: Upload photos DURING_WORK / AFTER_WORK + contractor_report -> COMPLETED_TO_VERIFY
    ARTEC-->>Int: Alerte « Mission à vérifier »
    Int->>ARTEC: Vérifie preuves, saisit verification_outcome, met à jour Equipment, passe -> CLOSED
    ARTEC->>ARTEC: Enregistre ActivityLog + rend synthèse OWNER_VISIBLE
    ARTEC-->>Prop: Notification « Travaux T-0004 clôturés »
```
