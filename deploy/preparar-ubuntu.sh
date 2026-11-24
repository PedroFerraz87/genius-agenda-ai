#!/usr/bin/env bash
# Prepara um Ubuntu 24.04 recém-criado para o Genius Agenda AI:
# pacotes do sistema, Node.js 22 e, em máquinas com pouca memória, 1 GB de swap.
# Rode uma vez, antes de deploy/instalar.sh:
#
#   bash deploy/preparar-ubuntu.sh
set -euo pipefail

echo "1/3 Pacotes do sistema"
sudo apt-get update -qq
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq \
  python3-venv git curl ca-certificates fonts-dejavu-core

echo "2/3 Node.js 22"
if ! command -v node > /dev/null || [ "$(node -p 'process.versions.node.split(".")[0]')" -lt 22 ]; then
  curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash - > /dev/null
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq nodejs
fi
echo "    node $(node --version)"

echo "3/3 Swap"
MEM_MB="$(awk '/MemTotal/ {print int($2 / 1024)}' /proc/meminfo)"
if [ "$MEM_MB" -lt 2000 ] && [ "$(swapon --noheadings | wc -l)" -eq 0 ]; then
  sudo fallocate -l 1G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile > /dev/null
  sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab > /dev/null
  echo "    1 GB de swap criado (memória: ${MEM_MB} MB)"
else
  echo "    não é necessário (memória: ${MEM_MB} MB)"
fi

echo "Pronto. Agora: bash deploy/instalar.sh"
