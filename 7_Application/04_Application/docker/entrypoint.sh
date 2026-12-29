#!/bin/sh
# Point d'entrée de l'image Tontine+.
#   web        : initialise la base au premier démarrage, crée le super admin, puis lance gunicorn
#   scheduler  : exécute les tâches quotidiennes toutes les heures (retards, pénalités, prêts, litiges)
#   test       : lance la suite de tests
#   autre      : exécute la commande telle quelle (ex. flask creer-super-admin)
set -e

attendre_base() {
  python - <<'EOF'
import os, sys, time
import psycopg
for i in range(60):
    try:
        psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=3).close()
        sys.exit(0)
    except Exception as e:
        print(f"Base indisponible ({e.__class__.__name__}), nouvel essai…", flush=True)
        time.sleep(2)
sys.exit("Base de données injoignable")
EOF
}

attendre_schema() {
  # Le conteneur web crée le schéma au premier démarrage : les autres services l'attendent
  python - <<'EOF'
import os, sys, time
import psycopg
for i in range(150):
    with psycopg.connect(os.environ["DATABASE_URL"]) as c:
        if c.execute("SELECT to_regclass('tontine.utilisateur') IS NOT NULL").fetchone()[0]:
            sys.exit(0)
    time.sleep(2)
sys.exit("Schéma absent : le service web doit initialiser la base")
EOF
}

case "$1" in
  web)
    attendre_base
    flask init-db
    if [ -n "$SUPERADMIN_TELEPHONE" ] && [ -n "$SUPERADMIN_PASSWORD" ]; then
      flask creer-super-admin --si-absent
    fi
    exec gunicorn -c gunicorn.conf.py wsgi:app
    ;;
  scheduler)
    attendre_base
    attendre_schema
    while true; do
      flask taches-quotidiennes || echo "Échec des tâches quotidiennes, nouvel essai dans une heure"
      sleep "${SCHEDULER_INTERVAL:-3600}"
    done
    ;;
  test)
    shift
    exec python -m pytest -q "$@"
    ;;
  *)
    exec "$@"
    ;;
esac
