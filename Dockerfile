# syntax=docker/dockerfile:1
FROM python:3.13-slim

# Install dependencies first (separate layer) so that editing source code
# does NOT invalidate this layer — pip is skipped entirely on code-only rebuilds.
# The BuildKit cache mount keeps downloaded wheels between builds, so even when
# requirements.txt changes, unchanged packages are reused instead of re-downloaded.
COPY ./requirements.txt ./requirements.txt
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install -r ./requirements.txt

COPY ./src ./src

CMD ["python", "./src/app.py"]
