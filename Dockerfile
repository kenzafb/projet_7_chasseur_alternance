# Image du Chasseur (D272) : application web et planificateur, même image.
# Construction : docker compose build (docs/HEBERGEMENT.md). Aucun secret
# dans l'image : .env et data/ sont exclus (.dockerignore), la
# configuration arrive par le fichier d'environnement de compose.
FROM python:3.13-slim-trixie

# Paquets système : Pango et HarfBuzz pour WeasyPrint (lettres PDF),
# pdftotext pour l'import de CV, police Carlito pour les lettres, tzdata
# pour TZ=Europe/Paris (compose.yaml)
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 \
      poppler-utils fonts-crosextra-carlito fonts-liberation tzdata \
 && rm -rf /var/lib/apt/lists/* \
 && fc-cache -f

# Utilisateur non root ; UID et GID réglables pour coller à un dossier de l'hôte
ARG UID=1000
ARG GID=1000
RUN groupadd --gid "${GID}" chasseur \
 && useradd --uid "${UID}" --gid "${GID}" --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin chasseur

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DATA_DIR=/donnees \
    SAUVEGARDES_DIR=/sauvegardes \
    XDG_CACHE_HOME=/tmp/cache

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

# Code (lecture seule pour l'utilisateur chasseur : il appartient à root)
COPY . .

# Points de montage des volumes : un volume nommé neuf reprend ce
# propriétaire et ces droits (chasseur, 700)
RUN install -d -o chasseur -g chasseur -m 700 /donnees /sauvegardes

USER chasseur
EXPOSE 5002
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:5002/login', timeout=4).status == 200 else 1)"]
ENTRYPOINT ["python", "scripts/demarrer.py"]
CMD ["app"]
