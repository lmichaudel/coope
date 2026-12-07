# Bugs et dette technique

## Restant à traiter

### Sécurité
- Les ACL renvoient vers la page de login au lieu d'un 403 quand l'utilisateur est connecté.
- `preferences:getConfig` et `wall-of-fame/<pk>` sont accessibles sans connexion.
- La déconnexion (`users:logout`) reste en GET (utilisée aussi par la déconnexion automatique en JS).

### Performance
- `stats`, l'export CSV
  « adhérents » et `Profile.rank` chargent tous les users en Python.
- `User.__str__` appelle `profile.is_adherent` (requête bannissements) — coûteux dans les listes.

### Dette / vieillot
- Soldes dénormalisés (`credit`/`debit`) modifiés à la main : risque de dérive.
  Les opérations sont maintenant centralisées dans des helpers de `gestion/views.py`
  (`charge`, `uncharge`, `add_consumption`, `remove_consumption`, `alcohol_quantity`).
- `Profile.__getattr__` qui délègue à `User` ; `User.add_to_class("__str__", …)`.
- Nommage incohérent (camelCase / snake_case, champ `Reload.PaymentMethod` en majuscule,
  route `swicthActivateMenu`, champ de formulaire `client_address_fisrt_line`).
- `gen_releve` ne totalise que les moyens de paiement nommés « Espèces » et « Lydia ».
- Annuler un menu se base sur ses articles **actuels** (si le menu a été modifié depuis la vente,
  les consommations / l'alcool remis à jour ne correspondent pas exactement ; idem pour les stats de ventes).
- Les permissions `gestion.open_keg` / `close_keg` / `*_keg*` des fûts supprimés restent en base tant que
  `manage.py remove_stale_contenttypes` n'a pas été lancé (elles ne servent plus à rien).
- `docs/_build/` (Sphinx généré) versionné ; Font Awesome 5.6.3 via CDN.

## Simplification de la caisse et du menu (déc. 2026)

- Moyen de paiement « Chèque » retiré : migration `preferences/0025` (supprimé, ou désactivé s'il a déjà servi),
  plus de ligne Chèques dans le relevé ni dans la démo.
- « Recharger un compte » et « Annuler un rechargement » sont des pages du tiroir (groupe Bar), la caisse
  ne contient plus que la commande ; barre de catégories (Pressions, Bouteilles…) supprimée.
- Remboursement remplacé par l'annulation d'un rechargement (vue `refund`, `RefundForm` supprimés ; le modèle
  `Refund` reste pour l'historique et le relevé). La caisse demande `add_consumptionhistory` ; l'accueil envoie
  un compte qui n'a que `add_reload` sur la page de rechargement.
- Supprimés : suggestions d'amélioration (`Improvement`), profils de prix (`PriceProfile`) et calcul de prix
  (`coopeV3/utils.py`) : migration `preferences/0024` (**supprime leurs tables**).
- Pied de page : lien Facebook retiré, « © 2026 Coopé Technopôle Metz ».
- Métadonnées au nom de la Coopé : page À propos réécrite (contributeurs et date de mise à jour lus dans git,
  `.mailmap`), lien vers github.com/lmichaudel/coope, balises `<meta>` description/auteur, ligne de copyright
  Coopé ajoutée à `LICENSE` (celle de Yoann Pietri est conservée, la licence MIT l'impose), README et `docs/conf.py`.
- Citations du jour supprimées (`GeneralPreferences.global_message`, migration `preferences/0026`).
- Au passage : montant de rechargement 0 refusé ; `cancelReload` accepte un `next` (vérifié) pour revenir
  sur la liste des rechargements.

## Retrait des fûts et des stocks (déc. 2026)

- Supprimés : modèles `Keg` / `KegHistory`, champs `Product.stock`, `use_stocks`, `draft_category`,
  `PriceProfile.use_for_draft`, pages et entrées de menu « Fûts » et « Stocks », section fûts de la recherche,
  des chiffres clés et de l'index produits. Migrations `gestion/0018` et `preferences/0023`
  (**suppriment les tables et l'historique des fûts : sauvegarder la base avant `migrate`**).
- Les pressions sont des produits normaux, affichés dans leur catégorie en caisse s'ils sont actifs.
- Les validateurs `isPinte`/`isDemi`/`isGalopin` ont été retirés des anciennes migrations (sans effet sur le schéma).

Bugs corrigés au passage :
- **Commande** : payload malformé (`order` non liste, `pk` non numérique, ligne sans quantité…),
  rechargement `NaN`/`Infinity` ou à `pk` invalide → 500 ; rechargement payé « sur le compte » (moyen
  `affect_balance` + `is_usable_in_reload`) créditait de l'argent à partir de rien (aussi dans `ReloadForm`) ;
  montant de rechargement non arrondi au centime (crédit ≠ montant enregistré).
- **Caisse** : un barman sans `auth.view_user` ne pouvait pas sélectionner de client (`getUser` refusé).
- **Utilisateurs** : impossible de créer un 2ᵉ compte sans e-mail (« adresse déjà utilisée ») ; unicité de
  l'e-mail sensible à la casse ; changer son mot de passe déconnectait.
- **Classement par produit** : un produit jamais vendu affichait l'onglet « Dépenses » au lieu d'un classement vide ;
  `Product.ranking` faisait une requête par utilisateur (une seule requête maintenant).
- **Admin** : recherche dans « Consommations totales » et « Historiques de menu » → 500 (`search_fields` sur des FK).
- **Démo** : le menu vendu dans `seed_demo` ne comptait pas ses articles dans les consommations.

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
