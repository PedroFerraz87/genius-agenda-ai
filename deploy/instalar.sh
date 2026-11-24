#!/usr/bin/env bash
# Instala o Genius Agenda AI num servidor Linux como dois serviços systemd.
#
# Pré-requisitos: Python 3.11+, python3-venv, Node.js 22+ e, para os cards,
# uma fonte TrueType (ex.: fonts-dejavu-core); deploy/preparar-ubuntu.sh instala
# tudo isso no Ubuntu. Rode como o usuário que vai
# executar o assistente (precisa de sudo para registrar os serviços):
#
#   bash deploy/instalar.sh
#
# O script não inicia nada: primeiro copie .env, credentials.json e token.json
# para a raiz do projeto e pareie o WhatsApp (cd bridge && node index.js).
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
USUARIO="$(id -un)"

python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' \
  || { echo "Python 3.11 ou mais novo é necessário."; exit 1; }
NODE="$(command -v node)" || { echo "Node.js não encontrado (instale a versão 22 ou mais nova)."; exit 1; }
"$NODE" -e 'process.exit(Number(process.versions.node.split(".")[0]) >= 22 ? 0 : 1)' \
  || { echo "Node.js 22 ou mais novo é necessário (a ponte carrega o Baileys, que é um módulo ES)."; exit 1; }

cd "$DIR"
echo "1/3 Ambiente Python em $DIR/.venv"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt

echo "2/3 Dependências da ponte"
(cd bridge && npm ci --omit=dev --no-audit --no-fund)

echo "3/3 Serviços systemd"
for nome in genius-server genius-bridge; do
  sed -e "s|__USER__|$USUARIO|g" -e "s|__DIR__|$DIR|g" -e "s|__NODE__|$NODE|g" \
    "deploy/$nome.service" | sudo tee "/etc/systemd/system/$nome.service" > /dev/null
done
sudo systemctl daemon-reload
sudo systemctl enable genius-server genius-bridge

cat <<EOF

Instalado. Próximos passos:
  1. Copie .env, credentials.json e token.json para $DIR
  2. Pareie o WhatsApp:   cd $DIR/bridge && node index.js   (escaneie o QR, espere [conectado], Ctrl+C)
  3. Inicie:              sudo systemctl start genius-server genius-bridge
  4. Acompanhe:           journalctl -u genius-server -u genius-bridge -f
EOF
