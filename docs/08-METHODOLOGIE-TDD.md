# 08 — Méthodologie de Développement : BDD & TDD (RED – GREEN – REFACTOR)

> **Statut :** Exigence permanente et versionnée du projet ARTEC.  
> **Portée :** Applicable à tout développeur humain ou agent IA contribuant au code source d'ARTEC.

---

## 1. Complémentarité BDD + TDD

ARTEC combine deux disciplines complémentaires :

1. **BDD (*Behavior-Driven Development*) — Définir le besoin métier** :
   - Chaque cycle démarre par l'expression claire d'un ou plusieurs scénarios métier dans le langage des utilisateurs (*Propriétaire*, *Intendant*, *Fournisseur*).
   - Format retenu : *« En tant que [rôle], je veux [action], afin de [bénéfice] »* décliné en *Étant donné / Quand / Alors*.
2. **TDD (*Test-Driven Development*) — Construire et prouver le logiciel** :
   - Chaque scénario métier est traduit en tests automatisés vérifiant techniquement le comportement, les permissions, la confidentialité et les contraintes PostgreSQL **avant toute écriture de code de production**.

---

## 2. Le cycle obligatoire : RED – GREEN – REFACTOR

### Étape 1 — RED (Test rouge)
Avant d'écrire la moindre ligne de code de production :
- Identifier précisément le comportement attendu.
- Écrire un ou plusieurs tests automatisés (`pytest` / `pytest-django`) décrivant ce comportement et ses cas limites.
- Exécuter les tests et **observer concrètement l'échec pour la raison métier/technique attendue** (ex. modèle absent, permission non appliquée, contrainte manquante).
- Ne jamais poursuivre si l'échec provient d'une erreur d'environnement ou de syntaxe sans rapport avec le comportement testé.

### Étape 2 — GREEN (Test vert)
- Écrire **le strict minimum de code** nécessaire pour faire passer les nouveaux tests.
- Exécuter les nouveaux tests **ainsi que toute la suite de non-régression existante** sur **PostgreSQL**.
- Ne jamais contourner, désactiver (`skip`/`xfail`) ou affaiblir un test pour obtenir artificiellement du vert.

### Étape 3 — REFACTOR (Refactorisation)
Une fois tous les tests au vert :
- Améliorer la lisibilité, la clarté et la modularité (éliminer les duplications).
- Respecter le découpage strict du monolithe modulaire Django (`models.py`, `services.py`, `policies.py`, `views.py`, `forms.py`).
- Relancer **l'intégralité de la suite `pytest` et le linter `ruff`** après chaque refactorisation.

---

## 3. Exigences de couverture spécifiques à ARTEC

Les suites de tests doivent systématiquement couvrir :

- **Permissions par rôle et par propriété** (`PropertyMembership`, `Role`, fenêtres `valid_from` / `valid_until`).
- **Accès directs aux ressources (anti-IDOR)** : tests HTTP directs sur URL, UUID et endpoints HTMX, pas uniquement la présence/absence de liens dans les menus.
- **Confidentialité & Loi 25** : non-exposition de `internal_notes`, protection des `access_instructions`, révocation sans perte d'historique et anonymisation non destructive (`anonymized_at`).
- **Règles métier et contraintes PostgreSQL réelles** : index `GIN`, `UniqueConstraint` partiels, `CheckConstraint`, `on_delete=PROTECT`.
- **Immutabilité de l'historique patrimonial (`ActivityLog` append-only)** : l'interdiction de modifier (`UPDATE`) ou supprimer (`DELETE`) une entrée doit être verrouillée au niveau modèle/ORM/base de données, pas uniquement dans l'interface utilisateur.
- **Cohérence inter-propriété stricte** : impossibilité de rattacher un bâtiment, un espace, une composante, un équipement, une observation, une intervention ou une activité à une autre propriété, même par manipulation directe d'une requête ou d'un appel ORM.
- **Accès aux documents et médias** : contrôle d'accès serveur sur le proxy Django → Nextcloud.
- **Cas limites et gestion d'erreurs**.

---

## 4. Transparence, traçabilité et découpage par petits cycles

- **Petits cycles indépendants** : on ne développe jamais plusieurs fonctionnalités majeures en bloc avant de les tester. Un cycle suivant n'est démarré qu'après validation explicite du cycle précédent.
- **Rapport de traçabilité obligatoire en fin de chaque cycle** :
  1. Scénario(s) BDD et comportement attendu.
  2. Test rouge (`RED`) et sortie réelle observée.
  3. Code minimal écrit pour obtenir le vert (`GREEN`).
  4. Refactorisation effectuée (`REFACTOR`) et résultat réel de la suite complète (`pytest` + `ruff`).
  5. Tests non réalisés ou risques résiduels éventuels.
- **Règle d'honnêteté absolue** : ne jamais déclarer un cycle terminé sans avoir exécuté le `RED`, ni affirmer qu'un test réussit sans l'avoir réellement exécuté.
