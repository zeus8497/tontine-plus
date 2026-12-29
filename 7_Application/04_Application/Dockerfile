# syntax=docker/dockerfile:1
# Image de production Tontine+.
# Contexte de construction : le dossier du projet (parent de 04_Application), pour embarquer
# le schéma SQL de 02_Base_de_donnees, source unique de vérité de la base.
#   docker build -f 04_Application/Dockerfile -t tontineplus:1.0.0 .

# ---------------------------------------------------------------- étape 1 : dépendances
FROM python:3.12-slim AS builder
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /venv
COPY 04_Application/requirements.txt /tmp/requirements.txt
RUN /venv/bin/pip install -r /tmp/requirements.txt

# ---------------------------------------------------------------- étape 2 : exécution
FROM python:3.12-slim
LABEL org.opencontainers.image.title="Tontine+" \
      org.opencontainers.image.version="1.0.0" \
      org.opencontainers.image.description="Plateforme de gestion de tontines : cotisations, tours, prêts, Wave et Orange Money"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/venv/bin:$PATH" \
    FLASK_APP=wsgi.py \
    SQL_DIR=/srv/sql

COPY --from=builder /venv /venv
WORKDIR /srv
COPY 04_Application/app ./app
COPY 04_Application/tests ./tests
COPY 04_Application/wsgi.py 04_Application/gunicorn.conf.py ./
COPY 02_Base_de_donnees/01_schema_tontine_plus.sql 02_Base_de_donnees/02_donnees_test.sql ./sql/
COPY 04_Application/docker/entrypoint.sh /usr/local/bin/entrypoint.sh

# Fins de ligne Unix (dépôt édité sous Windows) et utilisateur sans privilèges
RUN sed -i 's/\r$//' /usr/local/bin/entrypoint.sh \
 && chmod 0755 /usr/local/bin/entrypoint.sh \
 && useradd --create-home --uid 10001 tontine \
 && chown -R tontine /srv
USER tontine

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/sante', timeout=4).status == 200 else 1)"

ENTRYPOINT ["entrypoint.sh"]
CMD ["web"]
