# Architecture de CoopeV3

## Arborescence

| Chemin | Rôle |
|---|---|
| `coopeV3/` | Projet Django : settings, urls racine, vues transverses (home, about, stats, wall of fame, coope-runner), `acl.py` (décorateurs de droits), `utils.py` (`compute_price`), templatetags `vip` (président, messages globaux, documents), commandes `gencontributors` et `seed_demo`. |
| `gestion/` | Cœur caisse : produits, catégories, fûts, menus, commandes, rechargements, remboursements, stocks, relevés et factures PDF, statistiques de ventes (`stats.py`, vue `salesStats`, perm `gestion.view_consumptionhistory`). `views.py` ≈ 1400 lignes. |
| `users/` | Utilisateurs (modèle `User` de Django + `Profile`), écoles, cotisations, accès gracieux, bannissements, groupes/droits, export CSV, bulletin d'adhésion PDF. |
| `preferences/` | `GeneralPreferences` (singleton pk=1), moyens de paiement, types de cotisation, profils de prix, répartitions, propositions d'amélioration. |
| `search/` | Recherche globale (barre en haut de chaque page). |
| `templates/` | Templates globaux (`base.html`, `nav.html`, `form.html` générique, pages registration). |
| `staticfiles/` | Sources statiques (thème HTML5 UP « Stellar », jQuery plugins, Chart.js, `manage.js` = JS de la caisse). `static/` = sortie de `collectstatic` (gitignoré). |
| `docs/` | Ancienne doc Sphinx (autodoc) ; `docs/_build` est du généré versionné. `docs/dev/` = notes dev. |

## Modèles principaux

`gestion.models`
- `Category` (`order = 0` ⇒ masquée de la caisse), `Product` (prix `amount`, `stock`, `use_stocks`,
  `adherentRequired`, `draft_category` : aucun / pinte / demi / galopin, `deg`, `volume` en cL).
- `Keg` (fût) → FK `pinte`, `demi`, `galopin` vers `Product`. `stockHold` = fûts en soute.
  `KegHistory` = une ouverture de fût (`isCurrentKegHistory`, `quantitySold` en L, `amountSold` en €).
- `Menu` (M2M `articles` → Product), `MenuHistory`.
- `ConsumptionHistory` (une ligne par vente), `Consumption` (total cumulé par client × produit, sert aux
  classements et graphiques).
- `Reload` (rechargement), `Refund` (remboursement). Le suivi des pintes prêtées a été supprimé (2026).

`users.models`
- `Profile` (OneToOne User, créé par signal) : `credit`, `debit`, `cotisationEnd`,
  `school`, `alcohol`. Propriétés : `balance = credit - debit`, `is_adherent` (cotisation en cours et pas
  banni), `rank`.
- `CotisationHistory`, `WhiteListHistory` (accès gracieux, prolonge `cotisationEnd`), `BanishmentHistory`,
  `School`.

`preferences.models`
- `GeneralPreferences` (toujours `get_or_create(pk=1)`), `PaymentMethod` (`affect_balance` ⇒ paiement sur
  le compte, sinon « direct »), `Cotisation`, `PriceProfile` (paramètres de `compute_price`, un seul
  `use_for_draft`), `DivideHistory`, `Improvement`.

## Flux d'argent (important)

Le solde n'est **pas recalculé** depuis l'historique : ce sont des compteurs sur `Profile`.

| Opération | Effets |
|---|---|
| Rechargement (`gestion:reload` ou dans `order`) | `Reload` + `profile.credit += montant` |
| Remboursement | `Refund` + `profile.credit -= montant` (refusé si solde insuffisant) |
| Vente produit (`gestion:order`) | `ConsumptionHistory` + `Consumption.quantity +=` + stock `-=` (si `use_stocks`) + `KegHistory` (pressions : 0,5 / 0,25 / 0,125 L) + `profile.alcohol +=` + `debit +=` si `affect_balance` (sinon rien sur le profil) |
| Vente menu | `MenuHistory` + idem pour chaque article |
| Cotisation | `CotisationHistory` + `cotisationEnd` prolongée + `debit` si payée sur le compte (sinon seulement l'historique) |
| Annulation (`cancelConsumption`, `cancelMenu`, `cancelReload`, `deleteCotisationHistory`) | Doit défaire **tous** les effets ci-dessus. |

`gestion.views.order` reçoit un POST (`user`, `paymentMethod`, `order`, `menus`, `cotisations`,
`reloads` — JSON) envoyé par `staticfiles/manage.js`, dans un `transaction.atomic()` ; les erreurs métier
sont des `OrderError` renvoyées en texte brut (« Impossible d'effectuer la transaction : … »).
La caisse paie tout sur le compte (moyen de paiement `affect_balance=True`) ; un rechargement optionnel
(un seul, montant libre, payé en espèces/Lydia…) peut être joint : il est crédité avant les débits, ce qui
permet un achat « en direct ». La commande est refusée si solde + rechargement < total.
Réponse spéciale `"fame"` quand le client passe 1000 € de débit (wall of fame).

## Droits

- Permissions Django standard (`app.add_model`, `view_…`, `change_…`, `delete_…`) + custom :
  `gestion.open_keg`, `gestion.close_keg`, `users.can_generate_invoices`, `users.can_change_user_perm`,
  `preferences.can_divide`.
- `coopeV3/acl.py` : `active_required` (site désactivable via `GeneralPreferences.is_active`),
  `admin_required` (is_staff), `superuser_required`, `self_or_has_perm(pk, perm)`, `acl_or`, `acl_and`.
- En pratique : groupes (ex. Barmen, Bureau dans les données de démo) qui portent les permissions.

## Front

Interface « mobile first » (refonte 2026), sans framework CSS :

- `staticfiles/css/coope.css` : tout le design system (variables `--brand`, `--ink-*`…, app bar, tiroir,
  barre de navigation basse, `.card`, `.btn` / `.btn-primary` / `.btn-sm`, `.form-auto`, `.kv`, `.stats`,
  `.chips`, `.segmented`, `.modal` (bottom sheet), `.toast`, grille de caisse `.pos` et panier `.cart`).
  `table.responsive` se transforme en cartes sous 720 px : mettre `data-label` sur chaque `<td>`,
  `class="cell-title"` sur la cellule titre et `class="actions"` sur celle des boutons.
  L'ancien thème (`main.css`, `js/main.js`…) n'est plus chargé.
- `staticfiles/app.js` : tiroir, recherche de l'app bar, lien actif, sous-navigation (`{% block navbar %}`
  → chips collantes, masquées s'il y a moins de 2 liens), `window.coopeToast(msg, kind)`.
- `base.html` : blocs `entete` (titre de l'app bar et de l'onglet), `navbar`/`subnav`, `content`,
  `footer`, `body_class`, `end_script`. `form.html` est le gabarit générique des formulaires
  (`form_title`, `form_p`, `form_button`, `form_button_icon`, `extra_html`).
- Les CSS/JS sont inclus avec `?v=X.Y.Z` : **incrémenter ce numéro** après toute modification pour casser
  le cache des téléphones.
- Font Awesome 5 via CDN, jQuery 3.7.1 (vendored par l'admin Django) dans le `<head>` de `base.html`.
- Les selects d'autocomplétion utilisent DAL (`autocomplete.ModelSelect2(url=…)`) ; les vues
  `*Autocomplete` sont dans `gestion/views.py` et `users/views.py`. Inclure `{{ form.media }}` une seule
  fois par page (additionner les `Media` si plusieurs formulaires, cf. `manage`).
- Caisse : la vue `manage` construit des `sections` d'articles rendus par `gestion/pos_item.html`
  (`data-kind`, `data-pk`, `data-amount`…). `staticfiles/manage.js` gère le panier, la modale de quantité
  (1 par défaut), le rechargement optionnel replié, puis POST `order` ; une réponse commençant par « Impossible » est affichée
  en toast d'erreur et le panier est conservé.
- Graphiques : Chart.js 2 (`chart.min.js`, `randomColor.js`) sur profils, fûts et statistiques de ventes.

## PDF (LaTeX)

`django_tex.views.render_to_pdf` + moteur `tex` (Jinja2, environnement `gestion.environment.my_environment`
qui ajoute le filtre `latex_safe`). Templates : `gestion/invoice.tex`, `gestion/releve.tex`,
`users/bulletin.tex`. Nécessite une distribution TeX (`lualatex`) sur la machine.

## URLs

`/` redirige ; `/home`, `/about`, `/stats`, `/wall-of-fame/<pk>`, `/admin/`, puis préfixes `users/`,
`gestion/`, `preferences/`, `search/` (voir chaque `urls.py`, noms en camelCase historiques).
