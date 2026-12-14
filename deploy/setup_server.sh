#!/bin/bash
# ------------------------------------------------------------------
#  One-time server setup for BBF NGO Accounts (Ubuntu 22.04 / 24.04)
#  Usage:  bash setup_server.sh
#  Optional env:  REPO=<git url>  DEMO=0 (no demo data)  DOMAIN=accounts.example.org  EMAIL=you@x.org
# ------------------------------------------------------------------
set -e
REPO="${REPO:-https://github.com/austroboy/bbf_ngo_accounting.git}"
APP_DIR=/opt/bbf
DEMO="${DEMO:-1}"
RUN_USER="$(whoami)"

echo "==> 1/7 Installing system packages"
sudo apt-get update -y -q
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -q python3 python3-venv python3-pip git nginx sqlite3 curl

echo "==> 2/7 Getting the code"
sudo mkdir -p "$APP_DIR" && sudo chown "$RUN_USER:$RUN_USER" "$APP_DIR"
if [ -d "$APP_DIR/.git" ]; then git -C "$APP_DIR" pull --ff-only; else git clone "$REPO" "$APP_DIR"; fi
cd "$APP_DIR"

echo "==> 3/7 Python environment"
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt

echo "==> 4/7 Configuration"
PUBLIC_IP="$(curl -s --max-time 5 http://checkip.amazonaws.com || hostname -I | awk '{print $1}')"
if [ ! -f .env ]; then
  ADMIN_PASS="$(openssl rand -base64 18 | tr -dc 'A-Za-z0-9' | head -c 14)"
  cat > .env <<ENV
DJANGO_DEBUG=0
DJANGO_ALLOWED_HOSTS=${PUBLIC_IP},localhost,127.0.0.1${DOMAIN:+,$DOMAIN}
DJANGO_CSRF_ORIGINS=http://${PUBLIC_IP}${DOMAIN:+,http://$DOMAIN,https://$DOMAIN}
BBF_ADMIN_PASSWORD=${ADMIN_PASS}
BBF_DEMO_USERS=0
ENV
  chmod 600 .env
fi
set -a; . ./.env; set +a

echo "==> 5/7 Database"
.venv/bin/python manage.py migrate --noinput -v0
.venv/bin/python manage.py collectstatic --noinput -v0
if [ ! -f .seeded ]; then
  if [ "$DEMO" = "0" ]; then .venv/bin/python manage.py setup_ngo --no-demo; else .venv/bin/python manage.py setup_ngo; fi
  touch .seeded
fi
mkdir -p media backups

echo "==> 6/7 App service (gunicorn) + web server (nginx)"
sudo tee /etc/systemd/system/bbf.service >/dev/null <<UNIT
[Unit]
Description=BBF NGO Accounts
After=network.target

[Service]
User=${RUN_USER}
WorkingDirectory=${APP_DIR}
ExecStart=${APP_DIR}/.venv/bin/gunicorn config.wsgi:application --bind 127.0.0.1:8001 --workers 3 --timeout 120
Restart=always

[Install]
WantedBy=multi-user.target
UNIT
sudo tee /etc/nginx/sites-available/bbf >/dev/null <<NGINX
server {
    listen 80 default_server;
    server_name ${DOMAIN:-_};
    client_max_body_size 20M;
    location /static/ { alias ${APP_DIR}/staticfiles/; expires 7d; }
    location /media/  { alias ${APP_DIR}/media/; }
    location / {
        proxy_pass http://127.0.0.1:8001;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 120s;
    }
}
NGINX
sudo rm -f /etc/nginx/sites-enabled/default
sudo ln -sf /etc/nginx/sites-available/bbf /etc/nginx/sites-enabled/bbf
chmod o+x /opt "$APP_DIR" 2>/dev/null || true
sudo systemctl daemon-reload
sudo systemctl enable --now bbf >/dev/null
sudo systemctl restart bbf
sudo nginx -t -q && sudo systemctl restart nginx

echo "==> 7/7 Daily database backup (keeps 30 days)"
( crontab -l 2>/dev/null | grep -v bbf_backup; echo "30 2 * * * cd $APP_DIR && sqlite3 db.sqlite3 \".backup backups/db-\$(date +\%F).sqlite3\" && find backups -name 'db-*.sqlite3' -mtime +30 -delete # bbf_backup" ) | crontab -

if [ -n "$DOMAIN" ] && [ -n "$EMAIL" ]; then
  echo "==> HTTPS for $DOMAIN"
  sudo apt-get install -y -q certbot python3-certbot-nginx
  sudo certbot --nginx -d "$DOMAIN" --non-interactive --agree-tos -m "$EMAIL" --redirect
  grep -q DJANGO_HTTPS .env || echo "DJANGO_HTTPS=1" >> .env
  sudo systemctl restart bbf
fi

sleep 2
CODE=$(curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1/login/ || true)
echo ""
echo "=================================================================="
echo " BBF NGO Accounts is LIVE   (health check: HTTP $CODE)"
echo " Open:      http://${PUBLIC_IP}${DOMAIN:+   or   https://$DOMAIN}"
echo " Username:  admin"
echo " Password:  $(grep BBF_ADMIN_PASSWORD .env | cut -d= -f2)"
echo " (save this password; change it after login → My profile)"
echo "=================================================================="
