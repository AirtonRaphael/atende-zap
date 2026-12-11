# Alvos:
#   dev  — desenvolvimento (compose): dependências de dev, --reload, código montado em /srv.
#   prod — produção: só dependências de runtime, usuário não-root, sem --reload.

FROM python:3.12-slim AS dev
WORKDIR /srv
COPY pyproject.toml .
RUN pip install --no-cache-dir -e ".[dev]" || true
COPY . .
RUN pip install --no-cache-dir -e ".[dev]"
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]

FROM python:3.12-slim AS prod
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/srv
WORKDIR /srv
COPY pyproject.toml .
# Instala só as dependências de runtime. O código vem da cópia abaixo: os templates do painel
# são lidos ao lado do código-fonte, e PYTHONPATH=/srv faz esta cópia valer sobre o pacote instalado.
RUN python -c "import subprocess, sys, tomllib; \
d = tomllib.load(open('pyproject.toml', 'rb'))['project']['dependencies']; \
subprocess.check_call([sys.executable, '-m', 'pip', 'install', '--no-cache-dir', *d])"
COPY app ./app
COPY migrations ./migrations
COPY alembic.ini ./
RUN useradd --system --uid 10001 --no-create-home atende
USER atende
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
