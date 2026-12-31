#!/bin/sh
set -e

# Fail closed: config/settings.py falls back to insecure development defaults
# (DEBUG=True, a known SECRET_KEY, SQLite, the "dev-alpha" Mercadito token)
# when these are unset, so refuse to start rather than quietly run production
# with them. `set -e` makes a failed `:?` expansion abort the script.
: "${SECRET_KEY:?SECRET_KEY debe estar definida}"
: "${ALLOWED_HOSTS:?ALLOWED_HOSTS debe estar definida}"
: "${DATABASE_URL:?DATABASE_URL debe estar definida}"
: "${ANALYTICS_SALT:?ANALYTICS_SALT debe estar definida}"
: "${MERCADITO_ALPHA_URL_TOKEN:?MERCADITO_ALPHA_URL_TOKEN debe estar definida}"

# Production never runs with debug on, whatever the environment says.
export DEBUG=False

uv run manage.py collectstatic --noinput
uv run manage.py migrate
exec uv run gunicorn config.wsgi:application --bind "0.0.0.0:${PORT:-8000}" --workers 3
