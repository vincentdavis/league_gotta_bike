#!/bin/sh

# Exit immediately if a command exits with a non-zero status.
set -e

# Record when this deploy started (UTC), shown in the site footer with the commit.
export DEPLOYED_AT="$(date -u +'%Y-%m-%d %H:%M UTC')"

# Run Django migrations.
echo "Running migrations..."
uv run manage.py migrate --noinput

# Create or update the superuser from DJANGO_SUPERUSER_* (skips quietly if they are unset).
# Non-fatal: a superuser problem must never keep the web server from starting.
echo "Ensuring superuser..."
uv run manage.py ensure_superuser || echo "warning: ensure_superuser failed"

# Start the background task worker.
echo "Starting background task worker..."
uv run manage.py db_worker &

# Start the server with Daphne (ASGI, for WebSocket support).
# Bind :: rather than 0.0.0.0. Railway's private network is IPv6-only, so a service
# listening on 0.0.0.0 is unreachable at its *.railway.internal name. On Linux a ::
# socket is dual-stack, so IPv4 traffic from the public edge is still accepted.
# Falls back to 0.0.0.0 where the kernel has no IPv6 (Daphne would otherwise exit).
if [ -z "$BIND_HOST" ]; then
  if [ -f /proc/net/if_inet6 ]; then BIND_HOST="::"; else BIND_HOST="0.0.0.0"; fi
fi
# exec makes Daphne PID 1, so it receives Railway's SIGTERM and shuts down cleanly.
echo "Starting Daphne server on ${BIND_HOST} port ${PORT:-8000}..."
# Client IP: Railway's edge sits behind Cloudflare, so the first X-Forwarded-For entry it
# forwards is a Cloudflare edge address shared by many visitors. Railway puts the visitor's
# real IP in X-Real-IP, so Daphne reads the address from that header instead. REMOTE_ADDR
# then holds the visitor's IP, which allauth's per-IP login rate limits key on.
exec uv run daphne -b "$BIND_HOST" -p "${PORT:-8000}" --proxy-headers --proxy-headers-host X-Real-IP league_gotta_bike.asgi:application
