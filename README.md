# ARTEC — Plateforme d'intendance patrimoniale (Agence Artefact)

Monolithe modulaire **Django 5.2 + PostgreSQL 16 + Tailwind CSS 4 + HTMX**.

## Démarrage local

1. **Démarrer PostgreSQL (Docker)** :
   ```powershell
   docker compose up -d postgres
   ```
2. **Copier la configuration locale** (`.env` est exclu de Git) :
   ```powershell
   Copy-Item .env.example .env
   ```
3. **Appliquer les migrations et initialiser les rôles + dossier pilote fictif** :
   ```powershell
   .\.venv\Scripts\python.exe manage.py migrate
   .\.venv\Scripts\python.exe manage.py seed_pilot_data
   ```
   *Pour initialiser un vrai dossier client localement (sans jamais commiter ses renseignements personnels dans Git — Loi 25) :*
   ```powershell
   .\.venv\Scripts\python.exe manage.py seed_pilot_data `
     --reference-code "P-0001-ste-emelie" `
     --property-name "Propriété de Sainte-Émélie" `
     --owner-first-name "Prénom" `
     --owner-last-name "Nom" `
     --owner-email "client@exemple.com"
   ```
4. **Compiler Tailwind CSS** (ou mode surveillance) :
   ```powershell
   npm run build:css
   # ou en développement continu :
   npm run watch:css
   ```
5. **Lancer le serveur local** :
   ```powershell
   .\.venv\Scripts\python.exe manage.py runserver
   ```
   Ouvrir `http://127.0.0.1:8000/connexion/`.

## Comptes de développement par défaut (jeu d'essai fictif)
- **Intendant (`STEWARD_LEAD`)** : `intendant@artec.local`
- **Propriétaire (`OWNER`)** : `proprietaire@pilot.artec.local`
- **Fournisseur test (`CONTRACTOR`)** : `partenaire@pilot.artec.local`
- Mot de passe dev par défaut (`seed_pilot_data`) : `ArtecPilote2026!` *(à ne jamais réutiliser en production)*

## Qualité & Tests automatisés (BDD + TDD)

```powershell
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\pytest.exe -v
```

## Documentation d'architecture
Tous les documents de cadrage et la méthodologie TDD se trouvent dans `/docs` (`01-VISION-PRODUIT.md` à `08-METHODOLOGIE-TDD.md`).
