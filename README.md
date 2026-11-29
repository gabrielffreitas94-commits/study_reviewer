# Study Reviewer

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**Study Reviewer** é uma plataforma web de revisão ativa e repetição espaçada movida pelo algoritmo **Anki FSRS-4.5** (*Zero IA*), construída com **FastAPI**, **Jinja2**, **HTMX**, **Tailwind CSS**, **SQLAlchemy**, **Google OAuth 2.0**, **AWS Lambda Zip (Always Free, Zero S3/ECR)**, **Cloudflare Workers Free** e **PostgreSQL (Neon Free Tier) / SQLite** segundo a **Clean Architecture**.

## Recursos Principais

- **🃏 Flashcards Estilo Anki (FSRS-4.5):**
  - Baralhos e sub-baralhos hierárquicos (`Pai::Filho`) com contadores *Novos / Aprendendo / Revisar* e cotas diárias configuráveis.
  - Cartões Frente/Verso com Markdown + LaTeX, upload ou colagem (`Ctrl+V`) de imagens, gravação de áudio no navegador (`MediaRecorder`) e autoplay.
  - Atalhos de estudo (`Espaço` revelar, `1–4` Errei/Difícil/Bom/Fácil com preview de intervalo, `R` repetir áudio, `E` editar inline, `@` suspender, `Ctrl+Z` desfazer).
  - Criação unitária, importação em lote CSV/TSV e importação de pacotes **Anki `.apkg`** (incluindo `collection.anki21b` zstd e mídias embutidas).
- **⚔️ Códice de Habilidades (Árvore RPG):**
  - Canvas interativo em grafo DAG com pré-requisitos e níveis `0..6` derivados da estabilidade $S$ do FSRS-4.5.
  - Tomo Teórico Markdown, extração local de materiais (`.pdf`, `.docx`, `.txt`, `.md`) e Modo Treino Livre.
- **🔥 Provações Abertas (`/questions/study`) & 🏆 Crônicas (`/performance`):**
  - Fila FSRS unificada de perguntas discursivas, métricas de Retenção Real, maturidade ($\ge 21$ dias), previsão de 7 dias, auditoria imutável e exportação **LGPD (CSV/JSON)**.

---

## Arquitetura do Projeto

Consulte [ADR-001](docs/adrs/ADR-001-clean-architecture-layering.md) e [ADR-011](docs/adrs/ADR-011-anki-fsrs-s3-zero-ai-architecture.md).

```text
src/
├── domain/           # Entidades puras, exceções e motor FSRS-4.5
├── application/      # Casos de uso, DTOs e portas (repositórios e IMediaStorage)
├── adapters/         # Controllers FastAPI/HTMX, Storage DB/Local, Repositórios SQLAlchemy
└── infrastructure/   # Config, DB, Google OAuth, AES-256-GCM, Security Headers, Lambda Mangum
```

---

## Setup Rápido Local

```bash
uv sync --all-extras --dev
npm install
npm run build:css
cp .env.example .env
uv run alembic upgrade head
uv run uvicorn src.main:app --reload
```

## Verificação de Qualidade e Cobertura (100%)

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy src tests
uv run pytest tests/ --cov=src --cov-report=term-missing --cov-fail-under=100
```
