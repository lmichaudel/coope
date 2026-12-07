# CoopeV3 — notes pour Claude

Site de gestion du bar associatif « Coopé Technopôle Metz » : caisse (commandes, rechargements,
annulation de rechargements), adhérents/cotisations, produits et menus, génération de PDF (LaTeX).
La gestion des fûts et des stocks, les remboursements, les profils/calcul de prix, les suggestions
d'amélioration et le moyen de paiement Chèque ont été retirés (déc. 2026) : ne pas les réintroduire.
Django monolithique, rendu serveur + un peu de jQuery. Code et UI en **français**, docstrings en anglais.

Docs détaillées pour le dev :
- [docs/dev/ARCHITECTURE.md](docs/dev/ARCHITECTURE.md) — apps, modèles, flux d'argent, permissions, front.
- [docs/dev/LOCAL_DEV.md](docs/dev/LOCAL_DEV.md) — environnement local, données de démo, comptes de test.
- [docs/dev/KNOWN_ISSUES.md](docs/dev/KNOWN_ISSUES.md) — bugs et dette repérés (à traiter / ne pas réintroduire).
- [docs/dev/UPGRADE_NOTES.md](docs/dev/UPGRADE_NOTES.md) — ce qui a changé lors du passage Django 2.1 → 6.1.
- [docs/dev/DEPLOY_PROD.md](docs/dev/DEPLOY_PROD.md) — plan de mise en prod (sauvegardes, migration, retour arrière) ; fichiers dans `deploy/`.

## Commandes

```bash
make install     # venv + requirements-dev.txt (Python 3.12+, testé en 3.14)
make demo        # migrate + seed_demo --flush (db.sqlite3 avec fausses données)
make run         # runserver sur :8000
make check       # manage.py check + makemigrations --check
make test        # tests Django (gestion/tests.py, users/tests.py)
```

Le venv est `./venv` ; toujours lancer via `./venv/bin/python manage.py …`.
Le `pip.conf` global de l'utilisateur force `user = true` : préfixer les `pip install` par `PIP_USER=0`.

## Déployer en prod

« Corrige X et déploie » : test + `make test` + `make check`, incrémenter le `?v=` des statiques modifiés,
commit et push sur `master`, puis `deploy/deploy.sh` (sauvegarde de la base, pull, collectstatic,
redémarrage, contrôle). Le script refuse s'il reste des migrations : les relire puis `--migrate`.
Détails et retour arrière : [docs/dev/DEPLOY_PROD.md](docs/dev/DEPLOY_PROD.md) § « Déploiement courant ».
Ne jamais déployer sans sauvegarde : il y a de l'argent sur les comptes.

## Stack

- Django 6.1, SQLite en local (prod : via `coopeV3/local_settings.py`, gitignoré).
- django-simple-history (`history = HistoricalRecords()` sur presque tous les modèles).
- django-autocomplete-light 5 (select2) — **ne fournit plus jQuery** : jQuery 3.7 (celui de l'admin Django)
  est chargé dans `templates/base.html`. Ne pas re-inclure jQuery dans les pages.
- django-tex + Jinja2 pour les PDF (`*.tex` dans les templates), interpréteur `lualatex` par défaut.
- django-debug-toolbar en dev seulement (`requirements-dev.txt`), activé si DEBUG et installé.

## Réglages

`coopeV3/settings.py` : défauts dev → variables d'env `COOPE_*` → `local_settings.py` (prioritaire).
Variables : `COOPE_SECRET_KEY`, `COOPE_DEBUG`, `COOPE_ALLOWED_HOSTS`, `COOPE_DB_PATH`,
`COOPE_EMAIL_BACKEND` (console par défaut), `COOPE_LATEX_INTERPRETER`, `COOPE_DISABLE_DEBUG_TOOLBAR`.
`BASE_DIR` est un `pathlib.Path` (utiliser `/`, pas de concaténation de chaînes).

## Conventions / pièges

- Les vues sont des fonctions empilant `@active_required @login_required @permission_required(...)`
  (voir `coopeV3/acl.py`). Garder cet ordre.
- Les soldes sont des **compteurs dénormalisés** sur `Profile` (`credit`, `debit`) mis à
  jour à la main dans les vues : toute opération ou annulation doit modifier le compteur ET l'historique
  ET `Consumption` (total par produit) ET `profile.alcohol`. Voir ARCHITECTURE.md.
- Sauvegarder le profil via `user.save()` (un signal `post_save` sur User sauve `user.profile`).
- `User.__str__` est surchargé (users/models.py) et `Profile.__getattr__` délègue à `User`.
- Les noms de moyens de paiement `"Espèces"` et `"Lydia"` sont codés en dur dans `gen_releve`.
- Les nouvelles migrations : `./venv/bin/python manage.py makemigrations` puis vérifier `make check`.
- Toute modification d'argent/consommation passe par les helpers de `gestion/views.py` (`charge`/`uncharge`,
  `add_consumption`/`remove_consumption`, `alcohol_quantity`). Les erreurs métier de `order` sont des
  `OrderError` (message affiché au barman), dans un `transaction.atomic()`.
- CSRF : `base.html` configure `$.ajaxSetup` avec l'en-tête `X-CSRFToken` pour tout appel jQuery.
- Une action qui modifie des données = vue `@require_POST` (au-dessus des autres décorateurs) + dans le
  template un `<form method="post" action="…" class="post-link">{% csrf_token %}<button class="button small">…</button></form>`
  (`class="link-button"` pour un bouton qui ressemble à un lien, `onsubmit="return confirm(…)"` pour une suppression).
  Jamais de lien `<a href>` vers une action.
- Les vues d'autocomplétion héritent de `coopeV3.acl.AutocompleteAccessMixin` (login + permissions).
- Dans les templates `.tex` : toujours `|latex_safe` sur le texte libre, `|date(...)` ou `|localtime`
  pour les dates (sinon UTC).
- Tests : `gestion/tests.py` (classe de base `CoopeTestCase` avec un petit catalogue) et `users/tests.py`.
  Ajouter un test pour chaque bug corrigé.
