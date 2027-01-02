FROM docker.io/library/python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /usr/local/bin/uv

ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1

WORKDIR /app
# The dependencies first, so that a change to the code does not install them again.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY README.md LICENSE ./
COPY tutor ./tutor
RUN uv sync --frozen --no-dev

# The history database. A new volume takes over the owner of this folder.
RUN useradd --create-home app && mkdir /data && chown app /data
USER app

CMD ["/opt/venv/bin/uvicorn", "--factory", "tutor.web:create_app", "--host", "0.0.0.0", "--port", "8000"]
