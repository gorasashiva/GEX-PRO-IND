#!/usr/bin/env bash
# One-time setup on a fresh Ubuntu 22.04/24.04 EC2 instance. Run from the repo root:
#   bash deploy/setup.sh [your.domain]
# No domain? It uses <public-ip>.sslip.io, which still gets a real HTTPS certificate.
set -euo pipefail
cd "$(dirname "$0")/.."
DIR=$(pwd)
USER_NAME=$(whoami)

DOMAIN=${1:-}
if [ -z "$DOMAIN" ]; then
  IMDS_TOKEN=$(curl -s -X PUT http://169.254.169.254/latest/api/token -H "X-aws-ec2-metadata-token-ttl-seconds: 60" || true)
  IP=$(curl -s -H "X-aws-ec2-metadata-token: $IMDS_TOKEN" http://169.254.169.254/latest/meta-data/public-ipv4 || true)
  [ -n "$IP" ] || IP=$(curl -s https://checkip.amazonaws.com)
  DOMAIN="$(echo "$IP" | tr . -).sslip.io"
fi
echo "==> Domain: $DOMAIN"

echo "==> System packages"
sudo apt-get update -y
sudo apt-get install -y python3-venv python3-pip curl debian-keyring debian-archive-keyring apt-transport-https gnupg
if ! command -v node >/dev/null || [ "$(node -v | cut -c2- | cut -d. -f1)" -lt 20 ]; then
  curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
  sudo apt-get install -y nodejs
fi
if ! command -v caddy >/dev/null; then
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
  sudo apt-get update -y && sudo apt-get install -y caddy
fi
sudo timedatectl set-timezone Asia/Kolkata || true

echo "==> App password"
touch .env && chmod 600 .env
if ! grep -q '^APP_PASSWORD=.\+' .env; then
  read -r -s -p "Choose the web login password (min 10 chars): " PW; echo
  [ ${#PW} -ge 10 ] || { echo "Too short"; exit 1; }
  sed -i '/^APP_PASSWORD=/d' .env
  echo "APP_PASSWORD=$PW" >> .env
fi

bash deploy/update.sh --no-restart

echo "==> Service + HTTPS"
sed -e "s#__DIR__#$DIR#g" -e "s#__USER__#$USER_NAME#g" deploy/gex.service | sudo tee /etc/systemd/system/gex.service >/dev/null
sed -e "s#__DOMAIN__#$DOMAIN#g" deploy/Caddyfile | sudo tee /etc/caddy/Caddyfile >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now gex
sudo systemctl restart gex
sudo systemctl reload caddy || sudo systemctl restart caddy

echo
echo "Done → https://$DOMAIN"
echo "Log in, then paste your Dhan token under Integrations."
echo "Logs: journalctl -u gex -f"
