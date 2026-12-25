#!/bin/sh
# Sube el mapa al VPS y lo levanta. Se corre desde la PC: sh web/despliegue/subir.sh
set -eu
cd "$(dirname "$0")/.."
VPS="${VPS:-nicooss@189.12.121.101}"
SSH="ssh -i $HOME/.ssh/hostinger -o IdentitiesOnly=yes"

copia=$(mktemp -d)
trap 'rm -rf "$copia"' EXIT
git ls-files -co --exclude-standard -- app requirements.txt Dockerfile .dockerignore |
  rsync -a --files-from=- ./ "$copia/codigo/"
cp despliegue/compose.yaml despliegue/.env.ejemplo "$copia/"

# El .env y los datos (base y fotos) del VPS quedan como están.
$SSH "$VPS" 'sudo mkdir -p /srv/mapa/datos && sudo chown -R "$USER" /srv/mapa && sudo chown 10001:10001 /srv/mapa/datos'
rsync -a --delete --filter "P .env" --filter "P datos/" -e "$SSH" "$copia/" "$VPS:/srv/mapa/"
$SSH "$VPS" 'cd /srv/mapa && test -f .env || { echo "Falta /srv/mapa/.env (ver .env.ejemplo)"; exit 1; }; sudo docker compose up -d --build --wait'
