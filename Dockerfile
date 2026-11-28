FROM ghcr.io/astral-sh/uv:python3.15-alpine

# Install Node.js and npm for Tailwind CSS build
# autobahn (daphne dependency) has no prebuilt wheels for Python 3.15, so it is built
# from source; skip its optional NVX C extension so no compiler is needed in the image.
ENV AUTOBAHN_USE_NVX=0

RUN apk add --no-cache nodejs npm

# Create and change to the app directory.
WORKDIR /app

# Copy local code to the container image.
COPY . .

# Install project dependencies.
RUN uv sync --frozen --compile-bytecode

# Install Tailwind CSS dependencies
RUN uv run python manage.py tailwind install

# Build Tailwind CSS
RUN uv run python manage.py tailwind build

# Collect static files (WhiteNoise serves from this directory)
RUN uv run python manage.py collectstatic --noinput

# Entrypoint script to handle migrations, superuser, and start the app.
COPY entrypoint.sh /app/entrypoint.sh
RUN chmod +x /app/entrypoint.sh

# Run the app using the script.
CMD ["/app/entrypoint.sh"]
