# Guide d'utilisation quotidienne d'ARTEC sous Windows

Ce guide permet d'ouvrir et fermer **ARTEC** chaque jour comme un logiciel normal, sans jamais ouvrir PowerShell ni taper de commande.

---

## 1. Ouvrir ARTEC

Double-cliquez sur le raccourci **`Ouvrir ARTEC`** sur votre Bureau *(ou sur `Demarrer-ARTEC.bat` dans le dossier du projet)*.

Ce qui se passe automatiquement :
1. ARTEC vérifie si **Docker Desktop** est démarré (et le lance automatiquement si besoin — comptez ~20 à 40 secondes lors d'un premier démarrage après redémarrage du PC).
2. ARTEC vérifie que la base de données **PostgreSQL (`artec_postgres`)** est prête.
3. ARTEC démarre le serveur local (ou détecte qu'il tourne déjà, sans jamais créer de doublon).
4. Votre navigateur s'ouvre automatiquement sur **`http://127.0.0.1:8000/connexion/`**.

> **Astuce :** si vous fermez accidentellement l'onglet du navigateur, double-cliquez simplement de nouveau sur **`Ouvrir ARTEC`** — cela rouvrira la page immédiatement sans relancer de second serveur.

---

## 2. Fermer ARTEC

Double-cliquez sur le raccourci **`Fermer ARTEC`** sur votre Bureau *(ou sur `Arreter-ARTEC.bat` dans le dossier du projet)*.

Ce qui se passe automatiquement :
- Le serveur web ARTEC s'arrête proprement.
- Aucun autre programme Python sur votre ordinateur n'est touché.
- **PostgreSQL reste actif en arrière-plan** afin que le prochain démarrage d'ARTEC soit quasi instantané (~2 secondes) et sans aucun risque pour vos données.

---

## 3. En cas de message d'erreur

Si une fenêtre reste ouverte avec un message d'erreur, lisez simplement le message affiché :

- **« Le port 8000 est déjà utilisé par une autre application »** : un autre programme utilise déjà l'adresse locale `127.0.0.1:8000`. ARTEC ne ferme jamais l'autre programme. Fermez cette autre application, puis double-cliquez à nouveau sur **`Ouvrir ARTEC`**.
- **« Docker Desktop ne répond pas »** : ouvrez **Docker Desktop** depuis le menu Démarrer Windows, attendez que son icône indique *Engine running*, puis relancez **`Ouvrir ARTEC`**.
- **Pour obtenir de l'aide ou diagnostiquer** : les journaux techniques locaux (sans mot de passe) se trouvent dans le dossier caché `.artec-runtime/` (`launcher.log` et `server.stderr.log`).

---

## 4. Emplacement des fichiers

| Élément | Emplacement |
| :--- | :--- |
| Raccourcis Bureau | `Ouvrir ARTEC` et `Fermer ARTEC` sur votre Bureau Windows |
| Lanceurs double-clic | `Demarrer-ARTEC.bat` et `Arreter-ARTEC.bat` à la racine du projet |
| Scripts internes | `scripts/start_artec.ps1` et `scripts/stop_artec.ps1` |
| Journaux & PID locaux | `.artec-runtime/` *(ignoré par Git, jamais partagé)* |
