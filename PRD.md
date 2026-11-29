# Product Requirements Document (PRD) — v11.0
## Study Reviewer — Flashcards Multimídia Anki FSRS-4.5, Árvores RPG & Repetição Espaçada (Zero IA)

> **Resumo da Versão v11.0:**
> - **Zero IA por Design:** Nenhum módulo, variável, endpoint ou fluxo de inteligência artificial generativa. Todo o sistema opera de forma determinística e previsível.
> - **Motor Anki FSRS-4.5 Unificado:** Implementação pura em Python do algoritmo **FSRS-4.5** (retenção alvo configurável, padrão `0.90`; 4 botões *Errei / Difícil / Bom / Fácil* com preview dinâmico de intervalo) aplicado tanto a **Flashcards** quanto a **Provações Abertas**.
> - **Sistema de Flashcards Estilo Anki Completo:** Baralhos hierárquicos (`Pai::Filho`), cotas diárias de cartões novos e revisões, cartões Frente/Verso em Markdown/LaTeX com imagens (`Ctrl+V` / arquivo) e gravações de áudio (`MediaRecorder`), edição rápida inline, suspensão, desfazer (*Undo*), navegador de cartões e importação de pacotes `.apkg`.
> - **Códice de Habilidades (Árvore RPG):** Grafo acíclico dirigido (DAG) com níveis `0..6` derivados da estabilidade $S$ FSRS, modo Treino Livre, Tomo Teórico Markdown e materiais didáticos locais (`.pdf`, `.docx`, `.txt`, `.md`).
> - **Google OAuth 2.0 & Infraestrutura Cloud:** Autenticação exclusiva via Google OAuth2 / OIDC com cookies AES-256-GCM, deploy em AWS Lambda + Neon PostgreSQL e mídia privada em Amazon S3 (`Presigned URLs`).
> - **Crônicas & LGPD:** Retenção real (*True Retention*), itens maduros ($\ge 21$ dias), previsão dos próximos 7 dias, auditoria histórica imutável, exportação **CSV/JSON** e exclusão completa de conta.

---

## 1. Visão Geral do Produto

### 1.1 Pilares Funcionais (4 Abas Principais Dark RPG)
1. **⚔️ Códice (`/study-maps`):** Árvores RPG de conhecimento em grafo DAG com pré-requisitos por nível FSRS, Tomo Teórico em Markdown, biblioteca local de materiais por nó e arena de questões discursivas.
2. **🃏 Flashcards (`/flashcards`):** Hub hierárquico de baralhos estilo Anki (`Novos / Aprendendo / Revisar`), Estúdio Multimídia (Frente/Verso + Imagens + Áudio/Microfone + Lote CSV + Importador `.apkg`), Sessão FSRS com atalhos (`Espaço`, `1-4`, `R`, `E`, `@`, `Ctrl+Z`) e Navegador de Cartões.
3. **🔥 Provações (`/questions/study`):** Fila unificada de perguntas abertas vencidas com rascunho escrito opcional, revelação de gabarito e 4 botões FSRS com preview de intervalo.
4. **🏆 Crônicas (`/performance`):** Dashboard FSRS-4.5 com Retenção Real, contagem de itens maduros ($\ge 21$ dias), previsão de carga de 7 dias, filtro de auditoria histórica e exportação completa CSV/JSON.

---

## 2. Arquitetura (Clean Architecture em 4 Camadas)

```text
src/
├── domain/           # Entidades, exceções e motor FSRS-4.5 puro (zero I/O)
├── application/      # Casos de uso, DTOs e portas (IDeckRepository, IMediaStorage, etc.)
├── adapters/         # API REST FastAPI, Web Jinja2/HTMX, Persistência SQLAlchemy e Storage S3/Local
└── infrastructure/   # Config Pydantic, SQLite/PostgreSQL, OAuth Google, AES-256-GCM, Mangum Lambda
```

### 2.1 Persistência Limpa (10 Tabelas de Domínio)
`users`, `decks`, `flashcards`, `study_maps`, `study_nodes`, `study_edges`, `knowledge_sources`, `questions`, `user_question_progress`, `review_audit_logs` (baseline Alembic `0001_clean_anki_fsrs`).
