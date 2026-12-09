#!/usr/bin/env bash
# Routine deploy of origin/master to prod (letavernier, 10.70.0.61), run from a dev machine.
#
#   deploy/deploy.sh             # backup, pull, collectstatic, restart; refuses if migrations are pending
#   deploy/deploy.sh --migrate   # same, and applies the pending migrations (after the backup)
#
# Prerequisites: the commit is pushed to origin/master, `make test` and `make check` pass,
# and the ?v= of every changed static file is bumped in the templates (browser cache).
# Env: COOPE_SSH (default "lmichaudel@10.70.0.61"), COOPE_SSH_KEY (default ~/.ssh/rezo/id_ed25519),
# COOPE_SSH_JUMP (default "foreuse.rennes": 10.70.0.61 is reached through this jump host; empty = direct).
set -euo pipefail

MIGRATE=0
case "${1:-}" in
	"") ;;
	--migrate) MIGRATE=1 ;;
	*) echo "usage: $0 [--migrate]" >&2; exit 2 ;;
esac

SSH_TARGET="${COOPE_SSH:-lmichaudel@10.70.0.61}"
SSH_KEY="${COOPE_SSH_KEY:-$HOME/.ssh/rezo/id_ed25519}"
SSH_JUMP="${COOPE_SSH_JUMP-foreuse.rennes}"
SSH_OPTS=(-i "$SSH_KEY")
if [ -n "$SSH_JUMP" ]; then SSH_OPTS+=(-J "$SSH_JUMP"); fi

# Never deploy something that is not on origin/master.
git fetch -q origin master
if [ -n "$(git status --porcelain --untracked-files=no)" ] || [ "$(git rev-parse HEAD)" != "$(git rev-parse origin/master)" ]; then
	echo "Le dépôt local n'est pas identique à origin/master (modifs non commitées ou non poussées)." >&2
	exit 1
fi
echo "Déploiement de $(git log --oneline -1)"

ssh "${SSH_OPTS[@]}" "$SSH_TARGET" "MIGRATE=$MIGRATE bash -s" <<'REMOTE'
set -euo pipefail
cd /var/www/coopeV4
PY="sudo -u www-data ./venv/bin/python"

echo "== Sauvegarde"
sudo /usr/local/sbin/coope-backup
echo "   $(sudo ls -t /var/backups/coope/daily | head -1)"

PREVIOUS=$(sudo -u www-data git rev-parse --short HEAD)
echo "== Code ($PREVIOUS -> origin/master)"
sudo -u www-data git pull -q --ff-only
sudo -u www-data git log --oneline -1

echo "== Migrations"
if ! $PY manage.py migrate --check >/dev/null 2>&1; then
	$PY manage.py showmigrations --plan | grep '\[ \]' || true
	if [ "$MIGRATE" != 1 ]; then
		echo "Migrations en attente : relancer avec --migrate. Retour au code précédent." >&2
		sudo -u www-data git reset -q --hard "$PREVIOUS"
		exit 1
	fi
	$PY manage.py migrate --noinput
fi
echo "   ok"

echo "== Statiques + redémarrage"
$PY manage.py collectstatic --noinput | tail -1
sudo systemctl restart coope-gunicorn
sleep 2
systemctl is-active coope-gunicorn
CODE=$(curl -sk -o /dev/null -w "%{http_code}" -H "Host: coope.rezo-rm.fr" https://127.0.0.1/users/login)
echo "   /users/login -> $CODE"
[ "$CODE" = 200 ]
echo "Retour arrière du code si besoin : cd /var/www/coopeV4 && sudo -u www-data git reset --hard $PREVIOUS && sudo systemctl restart coope-gunicorn"
REMOTE
