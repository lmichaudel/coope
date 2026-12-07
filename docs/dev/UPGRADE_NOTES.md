# Mise à jour des dépendances (déc. 2026)

| Paquet | Avant | Après |
|---|---|---|
| Django | 2.1 | 6.1.4 |
| django-autocomplete-light | 3.3.2 | 5.0.0 |
| django-simple-history | 2.5.1 | 3.13.0 |
| django-tex | 1.1.7 | 1.1.12 |
| Jinja2 | 2.10 | 3.1.6 |
| django-debug-toolbar | (non listé) | 8.0.0 (dev) |
| simplejson, pytz, docutils, Sphinx | — | supprimés |

## Changements de code

- `settings.py` : `pathlib`, défauts dev + variables `COOPE_*`, `local_settings.py` optionnel et
  prioritaire, `DEFAULT_AUTO_FIELD = AutoField` (pas de migration des PK), `USE_L10N` retiré (supprimé en
  Django 5), `django.contrib.admindocs` ajouté aux apps, debug toolbar conditionnelle,
  `LATEX_INTERPRETER` configurable.
- `simplejson` → `json` de la stdlib avec `default=float` pour les `Decimal`.
- `urlsafe_base64_encode(...)` renvoie déjà un `str` (plus de `.decode()`).
- `gestion/environment.py` : chaînes brutes (`r'\_'`) pour éviter les `SyntaxWarning` de Python 3.12+.
- `gencontributors` réécrit sans `shell=True`.
- jQuery chargé une fois dans `base.html` (DAL ≥ 3.9 ne l'injecte plus) ; doublons supprimés dans
  `profile.html` et `stocks.html` ; médias des 3 formulaires de la caisse fusionnés.
- Nouvelles migrations django-simple-history : `gestion/0015`, `preferences/0021`, `users/0014`
  (index sur `history_date`, options Meta, FK historiques). Sans perte de données.

## Déploiement en prod

Voir [DEPLOY_PROD.md](DEPLOY_PROD.md) : état de la prod, sauvegardes, répétition sur une copie de la base
et procédure de bascule / retour arrière.
