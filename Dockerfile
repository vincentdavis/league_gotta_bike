FROM ghcr.io/astral-sh/uv:python3.15-alpine

# Install Node.js and npm for Tailwind CSS build
RUN apk add --no-cache nodejs npm

# Create and change to the app directory.
WORKDIR /app

# UV_NO_DEV: install and run without the dev dependency group (debug toolbar, ruff, ...).
# UV_NO_SYNC: `uv run` uses the venv built below as-is instead of re-syncing it on every
# container start (which would otherwise try to install the dev group at boot).
ENV UV_NO_DEV=1 \
    UV_NO_SYNC=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1

# Install dependencies first, without the project source, so this layer is cached
# until pyproject.toml or uv.lock change.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Install Tailwind CSS (npm) dependencies, also cached until package*.json change.
COPY theme/static_src/package.json theme/static_src/package-lock.json theme/static_src/
RUN cd theme/static_src && npm ci

# Copy local code to the container image.
COPY . .

# Install the project itself.
RUN uv sync --frozen --no-dev

# Build Tailwind CSS. --skip-checks (it must come before the subcommand): the build has no
# SECRET_KEY, and the production SECRET_KEY check runs at deploy time via migrate instead.
RUN uv run python manage.py tailwind --skip-checks build

# Collect static files (WhiteNoise serves from this directory)
RUN uv run python manage.py collectstatic --noinput

# Entrypoint script to handle migrations, superuser, and start the app.
RUN chmod +x /app/entrypoint.sh

# Run the app using the script.
CMD ["/app/entrypoint.sh"]
