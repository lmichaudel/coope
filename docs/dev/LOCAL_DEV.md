# Environnement de développement local

## Prérequis

- Python ≥ 3.12 (testé avec 3.14).
- Une distribution TeX avec `lualatex` (MacTeX / TeX Live) — seulement pour les PDF
  (relevés, factures, bulletins). Le reste du site fonctionne sans.

## Démarrage

```bash
make install   # crée ./venv et installe requirements-dev.txt
make demo      # crée db.sqlite3 et la remplit de fausses données
make run       # http://127.0.0.1:8000
```

Aucun `local_settings.py` n'est nécessaire en local : `settings.py` a des défauts de dev
(SQLite `db.sqlite3`, DEBUG, emails affichés dans la console, debug toolbar).

`make demo` est idempotent : il **efface** `db.sqlite3` (`seed_demo --flush`) et recrée tout.
`seed_demo` refuse de tourner si `DEBUG=False`.
Options : `./venv/bin/python manage.py seed_demo --flush --users 100 --seed 1`.

## Comptes de test

| Login | Mot de passe | Rôle |
|---|---|---|
| `admin` | `admin` | superuser (tout) |
| `bureau` | `bureau` | staff + groupe *Bureau* (gestion produits, prefs, cotisations…) |
| `barman` | `barman` | groupe *Barmen* (caisse, rechargements, annulations) |
| `membre` | `membre` | adhérent, gros consommateur (> 1000 €, wall of fame) |
| `nonadherent` | `nonadherent` | pas de cotisation (ne peut acheter que les softs/bouffe) |
| `banni` | `banni` | cotisation valide mais bannissement en cours |

Plus ~40 membres aléatoires (mot de passe `password`), certains adhérents, certains en accès gracieux.

## Données de démo

- Moyens de paiement : Compte (affecte le solde), Espèces, Lydia, CB.
- Catégories Pressions / Bouteilles / Softs / Bouffe (+ « Hors bar » masquée).
- Pressions (pinte/demi Kwak et Grimbergen actives, Cuvée des Trolls inactive), un menu,
  2 types de cotisation.
- Historique de rechargements et consommations sur ~4 mois.

## Astuces

- Masquer la debug toolbar : `COOPE_DISABLE_DEBUG_TOOLBAR=1 make run`.
- Shell : `./venv/bin/python manage.py shell` (les modèles sont auto-importés).
- Les emails (création de compte, reset de mot de passe) s'affichent dans la console du serveur.
- `.claude/launch.json` définit le serveur `coope` pour l'aperçu navigateur de Claude.
