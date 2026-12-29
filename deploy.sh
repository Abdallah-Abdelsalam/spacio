#!/bin/bash
#
# One-command update script for Spacio.tech
# Usage: bash /srv/spacio/spacio/deploy.sh
#
set -e

PROJECT_ROOT=/srv/spacio/spacio
VENV=/srv/spacio/.venv

echo "🚀 Updating Spacio.tech..."

cd "$PROJECT_ROOT"

echo "📥 Pulling latest code from GitHub..."
# Stash any local changes so pull never fails
git stash push -m "auto-stash-$(date +%s)" 2>/dev/null || true
git pull origin main
# Note: .env is git-ignored and preserved

echo "🐍 Activating venv..."
source "$VENV/bin/activate"

echo "📦 Installing any new Python dependencies..."
pip install -q -r requirements.txt

echo "🗄️  Applying database migrations..."
python manage.py migrate --no-input

echo "🎨 Collecting static files..."
python manage.py collectstatic --no-input --clear

echo "🔍 Running Django check..."
python manage.py check

echo "♻️  Restarting Gunicorn..."
systemctl restart spacio-tech

echo "🔄 Reloading Nginx..."
systemctl reload nginx

echo ""
echo "✅ Deploy complete!"
echo ""
echo "Services:"
systemctl is-active spacio-tech nginx
echo ""
echo "Site:      https://spacio.tech/"
echo "Admin:     https://spacio.tech/admin/"
echo "Portal:    https://spacio.tech/portal/"
