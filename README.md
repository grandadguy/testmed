# testmed

Application web locale de gestion de cas cliniques d’hématologie pour les frottis sanguins et les graphiques des automates XN.

## Fonctionnalités

- Espace administrateur protégé par identifiant et mot de passe.
- Création, consultation, modification et suppression de cas cliniques.
- Numéro de lame physique unique, avec recherche par lame, patient ou diagnostic.
- Référence patient pseudonymisée et informations cliniques libres.
- Association de plusieurs images de graphiques XN par cas.
- Modèles de compteurs cellulaires paramétrables par l’administrateur.
- Enregistrement de plusieurs compteurs par cas, avec les champs définis par le modèle choisi.
- Interface en français et stockage SQLite local.

Un modèle « Formule leucocytaire » est créé au premier lancement.

## Prérequis

Python 3.11 ou supérieur. Aucune dépendance Python externe n’est nécessaire.

## Démarrage

Définissez un mot de passe administrateur d’au moins 8 caractères, puis lancez le serveur :

```bash
export ADMIN_PASSWORD='votre-mot-de-passe'
python3 app.py
```

L’application écoute uniquement sur `127.0.0.1` et est disponible sur [http://127.0.0.1:8000](http://127.0.0.1:8000).

Variables d’environnement optionnelles :

- `ADMIN_USERNAME` : identifiant administrateur, `admin` par défaut.
- `DATABASE_PATH` : chemin de la base SQLite, `testmed.db` par défaut.
- `PORT` : port local, `8000` par défaut.

Le mot de passe est stocké sous forme de hash PBKDF2. Les sessions sont stockées en base avec une durée de vie de sept jours. Sauvegardez le fichier SQLite pour conserver les cas, les images et les compteurs.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## Structure

- `app.py` : point d’entrée du serveur local.
- `testmed/` : base SQLite, sécurité et application WSGI.
- `static/` : interface HTML, JavaScript et CSS.
- `tests/` : tests des routes et des règles de gestion.
