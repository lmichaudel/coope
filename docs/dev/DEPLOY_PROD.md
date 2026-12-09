# Mise en production de la version Django 6.1 (déc. 2026)

Plan pour passer la prod (`coope.rezo-rm.fr`, VM `letavernier`, 10.70.0.61) de la version 2019
(commit `3f970fe`, Django 2.1) à `master`. **Il y a de l'argent sur les comptes : on ne touche à la base
qu'après une sauvegarde vérifiée, et on compare les empreintes avant/après.**

## Déploiement courant (« corrige X et déploie »)

Depuis le 07/12/2026 la prod tourne sur `master` (`/var/www/coopeV4`). Pour livrer un correctif :

1. Corriger, ajouter un test, puis `make test` et `make check` doivent passer.
2. Si un fichier statique a changé (`staticfiles/*.js`, `staticfiles/css/*.css`), incrémenter son `?v=`
   dans le template qui l'inclut (`templates/base.html`, `gestion/templates/gestion/manage.html`…),
   sinon les téléphones gardent l'ancienne version en cache.
3. Commit sur `master` et `git push origin master` (pas de branche ni de PR).
4. `deploy/deploy.sh` depuis la machine de dev (clé SSH `~/.ssh/rezo/id_ed25519`, compte sudo sur
   10.70.0.61, joint par le rebond `ssh -J foreuse.rennes` ; `COOPE_SSH_JUMP=` pour une connexion
   directe). Le script refuse si le dépôt local n'est pas identique à `origin/master`, puis sur le
   serveur : sauvegarde de la base (`/usr/local/sbin/coope-backup`, dans `/var/backups/coope/daily`),
   `git pull --ff-only`, vérification des migrations, `collectstatic`, redémarrage de
   `coope-gunicorn`, contrôle que `/users/login` répond 200. Il affiche le commit précédent pour un
   retour arrière.
5. Migrations : le script s'arrête (et remet le code précédent) s'il en reste à appliquer. Relire la
   migration (données d'argent : `Profile.credit/debit`, historiques), puis `deploy/deploy.sh --migrate`,
   qui sauvegarde avant d'appliquer. Pour une migration lourde ou risquée, suivre plutôt la démarche
   de la bascule ci-dessous (répétition sur une copie, empreintes avant/après).
6. Vérifier sur `https://coope.rezo-rm.fr` (et sur téléphone pour le front).

Retour arrière : sans migration, `cd /var/www/coopeV4 && sudo -u www-data git reset --hard <commit
précédent> && sudo systemctl restart coope-gunicorn` (+ `collectstatic`). Avec migration, restaurer
aussi la sauvegarde prise juste avant (`zcat /var/backups/coope/daily/<fichier>.sql.gz | sudo mysql`),
bar fermé.

## Mise en prod effectuée le 07/12/2026 (16:33–16:36)

Faite directement, sans préprod publique : répétition sur une copie de la base **sur le serveur**
(migration, ~80 pages, aller-retour commande/rechargement/annulations, 3 PDF), puis bascule.

- Coupure : 16:33 → 16:36 (page de maintenance). Dernière écriture en caisse avant : 15:26.
- Sauvegarde juste avant migration : `/var/backups/coope/daily/coopeV3-20261207-163318.sql.gz`
  (copies : `/root/coope-backups/avant-migration-*.sql.gz` et `~/coope-backups/avant-migration-20261207-163318/`
  sur le Mac du respo, SHA-256 `c349aa6c…d2acc`).
- Empreintes avant/après (`/root/avant.txt`, `/root/apres.txt`) : seule différence, « Chèque » désactivé.
- En service : `/var/www/coopeV4` (Python 3.12, gunicorn `coope-gunicorn`, vhost `coope-v4.conf`).
  L'ancien vhost `coope.conf` et `/var/www/coopeV3` sont intacts (désactivés) pour le retour arrière.
- Sauvegarde quotidienne active (`/etc/cron.d/coope-backup`, 4h30, `/var/backups/coope`).
- Ajouté en cours de route : chargement des fuseaux horaires dans MariaDB
  (`mysql_tzinfo_to_sql /usr/share/zoneinfo | mysql mysql`), sinon la page « Stats de ventes » plante.
- Reste à faire : copie régulière de `/var/backups/coope` hors de la VM ; intitulé « Vice-président·e »
  dans Réglages → Bureau si besoin ; Ctrl+F5 sur les postes du bar.

Retour arrière, si besoin : `sudo systemctl disable --now coope-gunicorn && sudo a2dissite coope-v4`,
restaurer le dump ci-dessus (`zcat … | sudo mysql`), `sudo a2ensite coope && sudo systemctl reload apache2`.

## État de la prod (relevé le 07/12/2026)

| | |
|---|---|
| OS | Debian 12, **Python 3.11.2** (Django 6.1 exige ≥ 3.12) |
| Web | Apache 2 + `libapache2-mod-wsgi-py3` (compilé pour 3.11), vhost `/etc/apache2/sites-enabled/coope.conf` |
| Base | MariaDB 10.11 (OK pour Django 6.1), base `coopeV3`, tables InnoDB en **latin1** |
| Code | `/var/www/coopeV3`, git sur `nanoy42/coope` @ `3f970fe` + modifs locales non commitées |
| venv | `/var/www/coopeV3/venv` (Django 2.1, mysqlclient 2.3.1) |
| Réglages | `local_settings.py` avec **`DEBUG = True`** (pages de debug servies aux scanners) |
| LaTeX | **absent** (`lualatex`/`pdflatex` introuvables) : les PDF ne marchent pas aujourd'hui |
| Sauvegardes | **aucune automatique** (pas de cron) ; un vieux `coope-mysql-dump.sql` de 2021 dans le dossier |
| Divers | tables orphelines `votation_*` (ancienne app, hors dépôt) : on les laisse |

Modifs faites à la main en prod et absentes du dépôt d'origine : debug toolbar commentée (gérée
proprement maintenant), `wsgi.py` (inchangé fonctionnellement), faute « utitisateur » (corrigée dans
master), et dans le pied de page « Présidente », « Trésorière », « Vice-président ». Les intitulés du
bureau sont maintenant **modifiables dans Réglages → Bureau** (défauts inclusifs : Président·e,
Trésorier·ère, Secrétaire, Responsable Phœnix) : après la bascule, mettre « Vice-président·e » en
intitulé du 4ᵉ poste si c'est toujours le cas.

Les migrations à appliquer s'enchaînent directement sur celles de la prod (gestion 0015→0018,
preferences 0021→0027, users 0014→0015, auth 0010→0012).

## Sauvegardes déjà faites (07/12/2026 16:11)

Sur le serveur : `/root/coope-backups/20261207-161108/` (root, 700). Copie vérifiée (SHA-256) sur le Mac du
respo info : `~/coope-backups/prod-20261207-161108/`.

- `coopeV3.sql.gz` : dump complet cohérent (`--single-transaction`, utf8mb4) ;
- `coopeV3-schema.sql`, `tables.txt`, `grants.txt` ;
- `var-www-coopeV3.tar.gz` : code, venv, médias, `local_settings.py` ;
- `apache2-etc.tar.gz`, `pip-freeze.txt`, `SHA256SUMS` ;
- en local seulement, extraction lisible de ce que la migration supprime :
  `donnees-supprimees-tables.sql` (fûts, historique des fûts, pintes, profils de prix, suggestions),
  `donnees-supprimees-direct_debit.tsv` (compteur « Débit (non compte) » par adhérent),
  `donnees-supprimees-colonnes.tsv` (message global, catégorie pression / stock des produits).

## Répétition déjà faite sur une copie de la base prod

Dump restauré dans MariaDB 10.11 + Python 3.12 (Docker), puis :

- empreintes `deploy/invariants.sql` : copie restaurée identique à la prod vivante ;
- `migrate` : OK en quelques secondes ;
- après migration : **soldes, rechargements, consommations, menus, cotisations, remboursements,
  produits, utilisateurs, droits : identiques à l'octet près**. Seul changement : moyen « Chèque »
  désactivé (attendu ; l'historique payé par chèque est conservé) ;
- `makemigrations --check` : rien ; 65 tests passent sur MariaDB ;
- ~80 pages (caisse, profils, stats, admin…) en 200/302 sur les vraies données ;
- commande + rechargement puis annulation des deux sur un vrai compte : solde, débit et alcool
  reviennent exactement à l'état initial ;
- gunicorn + `deploy/local_settings.prod.example.py` derrière en-têtes de proxy : connexion (POST)
  OK, Host inconnu → 400 sans page de debug.

## Exposition

La VM a **directement une IP publique** (`eth0` 193.48.225.61 ; `eth1` 10.70.0.61 sur le réseau interne),
sans reverse proxy devant. `coope.rezo-rm.fr` est un enregistrement A vers cette IP, et
`wiki-coope.rezo-rm.fr` un CNAME vers `coope.rezo-rm.fr`. Apache répond sur 80/443 et choisit le vhost
selon le nom (`ServerName`). Certificats Let's Encrypt via certbot (plugin apache, renouvellement par
`certbot.timer`).

Pour la préprod en parallèle, il suffit d'ajouter dans la zone `rezo-rm.fr` (serveurs `dns*.rezo-rm.fr`,
gérés par le Rézo) :

```
coopev2    IN CNAME    coope.rezo-rm.fr.
```

puis un vhost `coopev2.rezo-rm.fr` sur la même VM (voir Phase 1).

## Choix techniques

- **Python 3.12 sans changer d'OS** : installé avec `uv` dans `/opt` (le wiki DokuWiki tourne sur la
  même VM : pas de `dist-upgrade` le jour J).
- **gunicorn derrière Apache** (`mod_proxy`) au lieu de mod_wsgi, qui est lié au Python 3.11 du système.
- **Nouveau dossier `/var/www/coopeV4`** : l'ancien `/var/www/coopeV3` reste intact → retour arrière =
  restaurer le dump + remettre l'ancien vhost.
- Tables laissées en latin1 (conversion = autre chantier). Content types obsolètes laissés (les
  supprimer effacerait aussi des entrées du journal d'admin).

## Phase 0 — tout de suite, indépendamment de la mise à jour

1. Passer `DEBUG = False` dans `/var/www/coopeV3/coopeV3/local_settings.py` puis `sudo systemctl reload apache2`
   (la prod affiche ses réglages et son code à quiconque envoie un mauvais en-tête Host).
2. Installer la sauvegarde quotidienne :
   ```bash
   sudo install -m 700 deploy/backup.sh /usr/local/sbin/coope-backup
   echo '30 4 * * * root /usr/local/sbin/coope-backup' | sudo tee /etc/cron.d/coope-backup
   sudo /usr/local/sbin/coope-backup && sudo ls -l /var/backups/coope/daily
   ```
3. Copier régulièrement `/var/backups/coope` hors de la VM (Mac du respo, autre serveur du Rézo) :
   une sauvegarde sur la même machine ne protège pas d'une perte de la VM.

## Phase 1 — préparation (site en service, aucune coupure)

```bash
# Paquets : compilation de mysqlclient, proxy Apache, LaTeX pour les PDF (~1 Go)
sudo apt install default-libmysqlclient-dev pkg-config build-essential git \
    texlive-luatex texlive-latex-extra texlive-lang-french
sudo a2enmod proxy proxy_http headers rewrite      # pas de reload pour l'instant
sudo sh -c 'mysql_tzinfo_to_sql /usr/share/zoneinfo | mysql mysql'   # fuseaux (stats de ventes)

# Python 3.12 dans /opt
curl -LsSf https://astral.sh/uv/install.sh | sudo env UV_INSTALL_DIR=/usr/local/bin sh
sudo UV_PYTHON_INSTALL_DIR=/opt/python uv python install 3.12

# Code
sudo git clone https://github.com/lmichaudel/coope /var/www/coopeV4
cd /var/www/coopeV4
sudo UV_PYTHON_INSTALL_DIR=/opt/python uv venv --python 3.12 venv
sudo VIRTUAL_ENV=venv uv pip install -r requirements-prod.txt
sudo cp deploy/local_settings.prod.example.py coopeV3/local_settings.py
#   → y reporter SECRET_KEY, mot de passe MariaDB, ADMINS depuis /var/www/coopeV3/coopeV3/local_settings.py
sudo chmod 640 coopeV3/local_settings.py
sudo cp -a /var/www/coopeV3/mediafiles/. mediafiles/
sudo venv/bin/python manage.py collectstatic --noinput
sudo chown -R www-data:www-data /var/www/coopeV4
sudo -u www-data venv/bin/python manage.py check --deploy
```

### Préprod `coopev2.rezo-rm.fr` (en parallèle, sur une copie de la base)

**On ne peut pas brancher la nouvelle version sur la vraie base** tant que l'ancienne tourne : la
migration supprime des tables et des colonnes dont l'ancien code a besoin. La préprod utilise donc une
copie, `coopeV3_preprod`. **Ce qui est fait sur la préprod (commandes, rechargements) n'existe pas en
vrai** : d'où le mot de passe Apache devant, pour que personne n'y encaisse par erreur.

```bash
# 1. Copie de la base (dump SANS --databases : il ne peut pas écrire dans coopeV3 par erreur)
sudo mysql -e "CREATE DATABASE coopeV3_preprod CHARACTER SET latin1"
sudo mysqldump --single-transaction --default-character-set=utf8mb4 coopeV3 | sudo mysql --default-character-set=utf8mb4 coopeV3_preprod
sudo mysql -e "GRANT ALL ON coopeV3_preprod.* TO 'coopeV3'@'localhost'"

# 2. coopeV3/local_settings.py de /var/www/coopeV4, le temps de la préprod :
#      DATABASES NAME = 'coopeV3_preprod'
#      ALLOWED_HOSTS = ['coopev2.rezo-rm.fr'] ; CSRF_TRUSTED_ORIGINS = ['https://coopev2.rezo-rm.fr']
#      EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'   # la copie contient les vrais e-mails
cd /var/www/coopeV4
sudo -u www-data venv/bin/python manage.py migrate
sudo mysql -N --default-character-set=utf8mb4 coopeV3_preprod < deploy/invariants.sql   # comparer à la prod

# 3. Service + vhost (après création du CNAME)
sudo cp deploy/coope-gunicorn.service /etc/systemd/system/ && sudo systemctl daemon-reload
sudo systemctl enable --now coope-gunicorn
sudo certbot certonly --apache -d coopev2.rezo-rm.fr
sudo htpasswd -c /etc/apache2/coopev2.htpasswd preprod
sudo cp deploy/apache-coopev2.conf /etc/apache2/sites-available/coopev2.conf
sudo a2ensite coopev2 && sudo apache2ctl configtest && sudo systemctl reload apache2
```

À tester sur `https://coopev2.rezo-rm.fr` (les comptes et mots de passe sont ceux de la prod) : caisse
(commande, rechargement, annulation), profils, stats, réglages (intitulés du bureau), génération d'un
relevé et d'une facture PDF, export CSV, admin. Pour repartir de données fraîches : `DROP DATABASE
coopeV3_preprod`, puis refaire 1 et le `migrate` du 2.

Préparer aussi `sudo mkdir /var/www/coope-maintenance && sudo cp deploy/maintenance.html /var/www/coope-maintenance/`.

## Phase 2 — bascule (bar fermé, ~30 min, 2 personnes idéalement)

Prévenir le bureau ; vérifier qu'aucune perm n'est en cours.

1. **Couper le site** (plus aucune écriture) : `sudo a2dissite coope && sudo systemctl reload apache2`.
2. **Sauvegarde finale** + empreintes :
   ```bash
   sudo /usr/local/sbin/coope-backup && sudo ls -l /var/backups/coope/daily | tail -1
   sudo mysql -N --default-character-set=utf8mb4 coopeV3 < /var/www/coopeV4/deploy/invariants.sql > ~/avant.txt
   ```
   Copier ce dump hors de la VM **avant** de continuer.
3. **Migrer la vraie base** : dans `/var/www/coopeV4/coopeV3/local_settings.py`, remettre
   `NAME = 'coopeV3'`, `ALLOWED_HOSTS = ['coope.rezo-rm.fr']`, `CSRF_TRUSTED_ORIGINS =
   ['https://coope.rezo-rm.fr']`, l'`EMAIL_BACKEND` SMTP ; couper la préprod
   (`sudo a2dissite coopev2`) ; puis
   `cd /var/www/coopeV4 && sudo -u www-data venv/bin/python manage.py migrate`
4. **Contrôler** :
   ```bash
   sudo mysql -N --default-character-set=utf8mb4 coopeV3 < deploy/invariants.sql > ~/apres.txt
   diff ~/avant.txt ~/apres.txt
   ```
   Seule différence admise : la ligne `paymentmethods 4:Chèque` (`1:1:1:0` → `0:0:0:0`).
   **Toute autre différence → retour arrière.**
5. **Démarrer** : `sudo systemctl restart coope-gunicorn`, installer `deploy/apache-coope.conf` à la
   place de `/etc/apache2/sites-available/coope.conf` (l'ancien est dans la sauvegarde
   `apache2-etc.tar.gz`), `sudo a2ensite coope && sudo apache2ctl configtest && sudo systemctl reload apache2`.
6. **Vérifier** : connexion, caisse (une vraie commande d'1 € sur un compte de test puis annulation),
   profil d'un adhérent (solde identique à avant), stats, génération d'un relevé PDF, mails
   (réinitialisation de mot de passe).
7. Sur **chaque poste du bar** : Ctrl+F5 (nouveau `manage.js` ; sinon commandes en 403).

## Retour arrière (si l'étape 4 ou 6 échoue)

```bash
sudo systemctl disable --now coope-gunicorn
sudo a2dissite coope
sudo zcat /var/backups/coope/daily/<dump de l'étape 2>.sql.gz | sudo mysql      # recrée la base telle quelle
sudo tar -xzf /root/coope-backups/20261207-161108/apache2-etc.tar.gz -C / etc/apache2/sites-available/coope.conf
sudo a2ensite coope && sudo systemctl reload apache2                           # ancienne version, /var/www/coopeV3
sudo mysql -N --default-character-set=utf8mb4 coopeV3 < /var/www/coopeV4/deploy/invariants.sql | diff ~/avant.txt -
```

Le dump contient `DROP TABLE` + `CREATE TABLE` pour chaque table : il remet aussi le schéma 2019 et la
table `django_migrations`.

## Phase 3 — après

- Garder `/var/www/coopeV3` et les sauvegardes du 07/12 au moins jusqu'à la fin de l'année scolaire.
- `DROP DATABASE coopeV3_preprod`. Garder le vhost `coopev2` désactivé pour les prochaines mises à jour.
- Supprimer le vieux `coope-mysql-dump.sql` (2021) du dossier web une fois tout validé.
- Plus tard, à froid : `a2dismod wsgi` ; envisager la conversion des tables en utf8mb4 ; HSTS.
