#!/usr/bin/env bash
# Pregătește un VPS Ubuntu 24.04 gol pentru site-ul Aris Expert. Se rulează o singură dată, ca root:
#
#   scp -r deploy root@IP:/root/deploy
#   ssh root@IP 'bash /root/deploy/pregateste-serverul.sh arisexpert.ro "ssh-ed25519 AAAA... github-actions"'
#
# Argumente:
#   1. domeniul, fără www (de exemplu arisexpert.ro)
#   2. cheia publică SSH cu care GitHub Actions urcă codul (fișierul .pub, pe un singur rând)
#
# Ce pune pe server:
#   /srv/aris-expert          codul (build.py, static/, cms/), urcat de GitHub Actions prin utilizatorul deploy
#   /var/lib/aris-expert      textele (depozit git), conturile și previzualizarea; le scrie numai utilizatorul aris
#   /var/www/aris-expert/site site-ul public, generat de panou; îl servește Caddy
#   aris-admin.service        panoul de administrare (/admin), pe 127.0.0.1:8090
#   /usr/local/bin/aris-admin conturile panoului: sudo aris-admin utilizator --email … --nume … --rol admin
#
# Înainte: puneți certificatul Cloudflare Origin CA în /etc/caddy/certs/origin.pem și cheia în
# /etc/caddy/certs/origin.key (vezi deploy/README.md). Fără ele, Caddy nu pornește.
#
# Scriptul poate fi rulat din nou fără probleme (de exemplu ca să actualizeze lista IP-urilor Cloudflare).
set -euo pipefail

DOMENIU=${1:?"Dați domeniul, de exemplu: $0 arisexpert.ro 'ssh-ed25519 AAAA...'"}
CHEIE_DEPLOY=${2:?"Dați cheia publică SSH pentru GitHub Actions (al doilea argument)."}
AICI=$(cd "$(dirname "$0")" && pwd)
COD=/srv/aris-expert
DATE=/var/lib/aris-expert
WWW=/var/www/aris-expert

[ "$(id -u)" = 0 ] || { echo "Rulați ca root (sudo -i)." >&2; exit 1; }
grep -q '^VERSION_ID="24.04"' /etc/os-release || echo "Atenție: scriptul a fost scris pentru Ubuntu 24.04." >&2
case "$CHEIE_DEPLOY" in ssh-ed25519\ *|ecdsa-sha2-*|ssh-rsa\ *) ;; *) echo "Al doilea argument nu pare o cheie publică SSH." >&2; exit 1;; esac

echo "== 1. Actualizări și pachete"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get -y -q upgrade
apt-get -y -q install curl gpg debian-keyring debian-archive-keyring apt-transport-https rsync ufw fail2ban unattended-upgrades logrotate \
  git python3 python3-pil sudo
timedatectl set-timezone Europe/Bucharest 2>/dev/null || true

echo "== 2. Caddy, din depozitul oficial (https://caddyserver.com/docs/install#debian-ubuntu-raspbian)"
if [ ! -f /usr/share/keyrings/caddy-stable-archive-keyring.gpg ]; then
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' > /etc/apt/sources.list.d/caddy-stable.list
  chmod o+r /usr/share/keyrings/caddy-stable-archive-keyring.gpg /etc/apt/sources.list.d/caddy-stable.list
  apt-get update -q
fi
apt-get -y -q install caddy

echo "== 3. Utilizatorii: deploy (poate doar să urce codul în $COD, prin rrsync) și aris (panoul)"
id deploy >/dev/null 2>&1 || useradd --create-home --shell /bin/bash deploy
id aris >/dev/null 2>&1 || useradd --system --home-dir "$DATE" --no-create-home --shell /usr/sbin/nologin aris
mkdir -p "$COD" "$DATE" "$WWW/site" /home/deploy/.ssh /etc/aris-expert
chown deploy:deploy "$COD" && chmod 755 "$COD"
chown aris:aris "$DATE" "$WWW" "$WWW/site" && chmod 750 "$DATE" && chmod 755 "$WWW" "$WWW/site"
RRSYNC=$(command -v rrsync || echo /usr/bin/rrsync)
[ -x "$RRSYNC" ] || { echo "Nu găsesc rrsync (vine cu pachetul rsync)." >&2; exit 1; }
echo "command=\"$RRSYNC $COD\",restrict $CHEIE_DEPLOY" > /home/deploy/.ssh/authorized_keys
chown -R deploy:deploy /home/deploy/.ssh
chmod 700 /home/deploy/.ssh
chmod 600 /home/deploy/.ssh/authorized_keys
if [ ! -f "$WWW/site/index.html" ]; then
  printf '<!DOCTYPE html><meta charset="utf-8"><title>În curând</title><p>Site-ul se publică în câteva minute.</p>\n' > "$WWW/site/index.html"
  chown aris:aris "$WWW/site/index.html"
fi

echo "== 3b. Panoul de administrare (serviciul aris-admin)"
# Setările panoului. ARIS_OGLINDA (opțional): un depozit git privat în care panoul copiază istoricul
# după fiecare publicare, de exemplu git@github.com:cont/aris-expert-continut.git (vezi deploy/README.md).
if [ ! -f /etc/aris-expert/env ]; then
  printf 'ARIS_DOMENIU=%s\n# ARIS_OGLINDA=git@github.com:CONT/aris-expert-continut.git\n' "$DOMENIU" > /etc/aris-expert/env
fi
chmod 644 /etc/aris-expert/env
install -m 644 "$AICI/aris-admin.service" /etc/systemd/system/aris-admin.service
install -m 644 "$AICI/aris-admin.path" /etc/systemd/system/aris-admin.path
install -m 755 "$AICI/aris-admin" /usr/local/bin/aris-admin
systemctl daemon-reload
# Panoul pornește singur când GitHub urcă prima dată codul (aris-admin.path), apoi la fiecare repornire.
systemctl enable aris-admin.service aris-admin.path >/dev/null
systemctl start aris-admin.path
[ -f "$COD/cms/server.py" ] && systemctl restart aris-admin.service

# Adresele Cloudflare (fișierele lor nu se termină cu rând nou, deci le despărțim explicit)
CF_IPS=$( { curl -fsS https://www.cloudflare.com/ips-v4; echo; curl -fsS https://www.cloudflare.com/ips-v6; echo; } | tr -s '[:space:]' ' ')
[ -n "${CF_IPS// /}" ] || { echo "Nu am putut descărca lista IP-urilor Cloudflare." >&2; exit 1; }

echo "== 4. Configurația Caddy"
mkdir -p /etc/caddy/certs /var/log/caddy
chown caddy:caddy /var/log/caddy
sed "s/DOMENIU\.ro/$DOMENIU/g" "$AICI/Caddyfile" > /etc/caddy/Caddyfile
{
  echo "# Generat de pregateste-serverul.sh din https://www.cloudflare.com/ips-v4 și /ips-v6 la $(date -I)"
  echo "trusted_proxies static $CF_IPS"
} > /etc/caddy/cloudflare-ips.caddy
if [ -f /etc/caddy/certs/origin.pem ] && [ -f /etc/caddy/certs/origin.key ]; then
  chown root:caddy /etc/caddy/certs/origin.pem /etc/caddy/certs/origin.key
  chmod 640 /etc/caddy/certs/origin.key
  chmod 644 /etc/caddy/certs/origin.pem
  caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
  # validate (rulat ca root) creează fișierele de jurnal; Caddy rulează ca utilizatorul caddy
  chown -R caddy:caddy /var/log/caddy
  systemctl enable caddy
  systemctl reload caddy 2>/dev/null || systemctl restart caddy
else
  echo "ATENȚIE: lipsește certificatul Cloudflare din /etc/caddy/certs/. Puneți-l și rulați din nou scriptul." >&2
fi

echo "== 5. Ștergerea jurnalelor: acces după 14 zile, consimțământ după 3 ani"
cat > /etc/logrotate.d/aris-expert <<'EOF'
/var/log/caddy/acces.log {
    su caddy caddy
    daily
    rotate 14
    maxage 14
    missingok
    notifempty
    compress
    delaycompress
    copytruncate
}
/var/log/caddy/consimtamant.log {
    su caddy caddy
    monthly
    rotate 36
    missingok
    notifempty
    compress
    delaycompress
    copytruncate
}
EOF

echo "== 6. Paravanul de protecție: SSH pentru toți, web numai prin Cloudflare"
ufw --force reset >/dev/null
ufw default deny incoming
ufw default allow outgoing
ufw allow OpenSSH
for ip in $CF_IPS; do
  ufw allow proto tcp from "$ip" to any port 80,443 comment cloudflare >/dev/null
done
ufw --force enable

echo "== 7. SSH numai cu chei, fail2ban, actualizări automate de securitate"
ADMIN_CHEI=0
for f in /root/.ssh/authorized_keys /home/*/.ssh/authorized_keys; do
  case "$f" in /home/deploy/*) continue;; esac   # cheia deploy e restrânsă la rrsync: nu e o cheie de administrare
  [ -s "$f" ] && ADMIN_CHEI=1
done
if [ "$ADMIN_CHEI" = 1 ]; then
  mkdir -p /etc/ssh/sshd_config.d
  cat > /etc/ssh/sshd_config.d/10-aris-expert.conf <<'EOF'
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin prohibit-password
EOF
  sshd -t && (systemctl reload ssh 2>/dev/null || systemctl reload sshd 2>/dev/null || true)
else
  echo "ATENȚIE: nu există nicio cheie SSH pentru administrare; las parola activă ca să nu vă blocați." >&2
fi
systemctl enable --now fail2ban >/dev/null 2>&1 || true
cat > /etc/apt/apt.conf.d/52aris-expert-upgrades <<'EOF'
Unattended-Upgrade::Automatic-Reboot "true";
Unattended-Upgrade::Automatic-Reboot-Time "04:30";
EOF
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF

echo
echo "Gata. Verificați:"
echo "  - în Cloudflare, înregistrările A pentru $DOMENIU și www arată spre IP-ul acestui server, cu norul portocaliu"
echo "  - în GitHub: variabilele VPS_HOST și DOMENIU, secretele VPS_SSH_KEY și VPS_KNOWN_HOSTS (deploy/README.md)"
echo "  - după prima publicare din GitHub: sudo aris-admin utilizator --email … --nume … --rol admin"
echo "  - ssh-keyscan pentru VPS_KNOWN_HOSTS: ssh-keyscan -t ed25519 $(hostname -I | awk '{print $1}')"
