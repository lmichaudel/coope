# Bugs et dette technique

## Restant à traiter

### Sécurité
- Les ACL renvoient vers la page de login au lieu d'un 403 quand l'utilisateur est connecté.
- `preferences:getConfig` et `wall-of-fame/<pk>` sont accessibles sans connexion.
- La déconnexion (`users:logout`) reste en GET (utilisée aussi par la déconnexion automatique en JS).

### Performance
- `Product.ranking` : une requête par utilisateur. `stats`, `pintes_user_list`, l'export CSV
  « adhérents » et `Profile.rank` chargent tous les users en Python.
- `User.__str__` appelle `profile.is_adherent` (requête bannissements) — coûteux dans les listes.

### Dette / vieillot
- Soldes dénormalisés (`credit`/`debit`/`direct_debit`) modifiés à la main : risque de dérive.
  Les opérations sont maintenant centralisées dans des helpers de `gestion/views.py`
  (`charge`, `uncharge`, `add_to_keg_history`, `remove_from_keg_history`, `take_from_stock`, …).
- `Profile.__getattr__` qui délègue à `User` ; `User.add_to_class("__str__", …)`.
- Nommage incohérent (camelCase / snake_case, champ `Reload.PaymentMethod` en majuscule,
  route `swicthActivateMenu`, champ de formulaire `client_address_fisrt_line`).
- `gen_releve` ne totalise que les moyens de paiement nommés « Espèces », « Lydia », « Chèque ».
- Annuler un menu se base sur ses articles **actuels** (si le menu a été modifié depuis la vente,
  le stock / les fûts remis à jour ne correspondent pas exactement).
- `docs/_build/` (Sphinx généré) versionné ; Font Awesome 5.6.3 via CDN.
- Le suivi des pintes utilise `window.prompt` (bloqué dans certains navigateurs embarqués).

## Corrigé (déc. 2026)

Mise à jour des dépendances :
- `search` sans `q` → `UnboundLocalError` ; liens `profile:users` → `users:profile` ;
  `get_menu` itérait sur le manager et testait `category` ; LaTeX `tabu` → `xltabular`.

Correction des bugs :
- **Commande** (`gestion:order`) : les menus étaient facturés au prix d'un produit (variable résiduelle) ;
  montant de `MenuHistory` tronqué à l'euro ; fût et alcool des menus calculés sur le mauvais produit ;
  quantités négatives acceptées (crédit gratuit) ; moyen de paiement désactivé accepté ;
  rechargement seul impossible ; erreurs inattendues avalées sans rollback lisible.
- **Caisse** : les menus n'étaient jamais affichés (`menus` absent du contexte de `manage`) ;
  `@csrf_exempt` retiré (le JS envoie le jeton) ; nombre de pintes à renseigner basé sur les clics et non
  les quantités (et `getProduct` ne comptait jamais les pintes : `category` au lieu de `draft_category`) ;
  liste de pintes non réinitialisée après annulation du prompt ; quantités négatives/NaN dans le panier.
- **Annulations** : galopin qui augmentait le fût au lieu de le diminuer ; `cancel_menu` complètement cassé ;
  l'annulation après changement de fût modifie maintenant l'historique de fût ouvert au moment de la vente.
- **Fûts** : galopin créé en « Demi » (+ migration `gestion/0016` qui corrige les existants) ;
  formulaires de fût qui plantaient sans nom ; capacité ≤ 0 acceptée.
- **Accueil** : permission inexistante `gestion.can_manage` → les barmen arrivent sur la caisse.
- **Connexion** : `?next=` ignoré ; site désactivé = impossible de se connecter pour le réactiver
  (les superusers passent maintenant) ; routes `django.contrib.auth.urls` sans template retirées
  (reset de mot de passe conservé) ; lien du mail de bienvenue en `http` codé en dur.
- **Utilisateurs** : export CSV accessible **sans connexion** et colonnes décalées si champ vide ;
  autocomplétions accessibles sans connexion (exposaient noms + soldes) ; un membre ne pouvait pas changer
  son propre mot de passe sans `auth.change_user` ; `addSuperuser` mettait `is_admin` (inexistant) au lieu
  de `is_staff` ; accès gracieux ajouté à une date de fin passée (inutile) ; cotisation ajoutée/supprimée
  depuis le profil sans `direct_debit` et supprimée au prix actuel au lieu du prix payé ;
  `AdherentAutocomplete` cassé ; bouton « Modifier » d'école ; `print(uid)`.
- **Suppressions** d'école / cotisation / moyen de paiement déjà utilisés → 500 (`ProtectedError`).
- **PDF** : bulletin affichant les minutes à la place du mois (`%M`) ; dates en UTC au lieu de l'heure de
  Paris ; caractères `% & _ #…` non échappés (compilation cassée) dans les noms, factures ;
  relevé qui plantait sans moyen « Lydia »/« Chèque », qui oubliait les menus et dont les bornes de dates
  étaient incohérentes ; facture qui plantait sur une ligne vide.
- **Divers** : `update_stock` acceptait n'importe quelle chaîne ; ajout/libération de pintes plantait sur
  des espaces multiples ou un range vide ; calcul de prix accessible sans connexion ;
  `CotisationForm` plantait sans montant ; `Profile.__getattr__` pouvait boucler à l'infini ;
  plugin `jquery.scrolly` qui cassait `main.js` sur les menus à un seul lien ; route en double
  `catrgorisList`.

Passage en POST :
- Les 22 vues destructrices (`cancel*`, `delete*`, `remove*`, `switch*`, `release`, `openDirectKeg`,
  `closeDirectKeg`, `updateStock`, `changeImprovementState`) sont `@require_POST` (GET → 405).
  Les 32 liens correspondants sont des `<form method="post" class="post-link">` avec `{% csrf_token %}`
  et une confirmation JS pour les suppressions / annulations / retraits.
- Lien « Générer les informations » du profil jamais affiché (`perms.users.view_user` → `perms.auth.view_user`) ;
  bouton (dés)activer d'un menu dans la recherche (`menu_is_active` → `menu.is_active`).

Tests de non-régression : `gestion/tests.py`, `users/tests.py` (`make test`).
