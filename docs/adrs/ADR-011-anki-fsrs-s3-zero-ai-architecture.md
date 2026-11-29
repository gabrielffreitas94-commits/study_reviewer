# ADR-011: Remoção Total de IA, Algoritmo Anki FSRS-4.5 Unificado e Flashcards Multimídia em S3

* **Status:** `Aceito`
* **Data:** 2026-11-29
* **Autor:** Equipe de Arquitetura — Study Reviewer
* **Contexto Técnico:** [PRD.md](../../PRD.md), [ADR-001](ADR-001-clean-architecture-layering.md), [ADR-007](ADR-007-session-management-aes-256-gcm.md), [ADR-009](ADR-009-audit-logs-and-historical-retention.md), [ADR-010](ADR-010-local-offline-auth-and-workspace-architecture.md)

---

## 1. Contexto

A evolução do **Study Reviewer** consolidou três demandas estruturais:

1. **Remoção Completa de IA e Legado Não-SRS:** Eliminar 100% de integrações, prompts, estimativas de chunks (`knowledge_chunks`), ledgers de tokens (`token_ledgers`) e fluxos obsoletos (`Subject`, `Topic`, Pool estocástica sem repetição espaçada), evitando complexidade desnecessária, custos externos e poluição cognitiva.
2. **Unificação de Repetição Espaçada com Anki FSRS-4.5:** O espaçamento por níveis fixos `[1, 7, 15, 30, 60, 90, 180]` era rígido demais e não refletia a curva matemática real de retenção e estabilidade individual de memória. Adotar o **FSRS-4.5** (*Free Spaced Repetition Scheduler*, retenção alvo padrão de `0.90` e 4 botões *Errei / Difícil / Bom / Fácil*) aproxima o sistema do estado da arte do Anki.
3. **Sistema Completo de Flashcards Multimídia em AWS + Neon:** Construir um sistema de flashcards no estilo Anki com baralhos hierárquicos (`Pai::Filho`), cartões Frente/Verso em Markdown + imagens (upload, `Ctrl+V`) + gravação/reprodução de áudio (`MediaRecorder`), desfazer última revisão (*Undo*), navegador de cartões e importação de pacotes `.apkg` (incluindo `collection.anki21b` compactado com `zstandard`).

---

## 2. Decisão

Adotamos a seguinte arquitetura em quatro pilares:

### 2.1 Governança Zero-IA Estrita
* Nenhum SDK, endpoint, variável de ambiente, tabela ou botão de cópia de prompt para IA pode existir no código-fonte, infraestrutura AWS, pipelines CI/CD ou templates HTML/JS.
* Imposições automatizadas são verificadas continuamente por `tests/governance/test_no_ai_governance.py`.

### 2.2 Motor Determinístico FSRS-4.5 Unificado
* Implementado em Python puro na camada de Domínio (`src/domain/fsrs.py` — `FSRSSchedulerService`), respeitando Clean Architecture ([ADR-001](ADR-001-clean-architecture-layering.md)).
* Aplicado uniformemente tanto em **Flashcards** quanto em **Perguntas Abertas** (incluindo a Arena do **Grimório do Nó RPG**, mantendo Modo Treino Livre quando `state == "REVIEW"` e `due_at > today`).
* Os níveis RPG (`0` a `6`) dos nós derivam deterministicamente da estabilidade $S$ em dias (`derive_mastery_level`).
* `ReviewAuditLog` preserva snapshots completos de estado pré/pós-revisão (`state_before/after`, `stability_before/after`, `difficulty_before/after`, `due_before/after`, `reps_before`, `lapses_before`, `step_before`), viabilizando auditoria e **Undo** sem perda de histórico.

### 2.3 Autenticação Google OAuth2 / OIDC & Persistência Limpa (10 Tabelas)
* Autenticação realizada exclusivamente via Google OAuth 2.0 / OIDC com sessões stateless cifradas em **AES-256-GCM** ([ADR-007](ADR-007-session-management-aes-256-gcm.md)).
* Schema enxuto de 10 tabelas de domínio no Neon PostgreSQL (`production` e `staging` resetados para a baseline `0001_clean_anki_fsrs`): `users`, `decks`, `flashcards`, `study_maps`, `study_nodes`, `study_edges`, `knowledge_sources`, `questions`, `user_question_progress` e `review_audit_logs`.

### 2.4 Armazenamento Privado de Mídia em Amazon S3 e Disco Local
* Porta `IMediaStorage` em `src/application/ports/media_storage.py` com dois adaptadores em `src/adapters/storage/media_storage.py`:
  * `S3MediaStorageAdapter`: bucket S3 privado por ambiente (`MediaBucket` no CloudFormation/SAM) com CORS para upload direto via **URL pré-assinada PUT** e leitura via **URL pré-assinada GET** temporária.
  * `LocalMediaStorageAdapter`: armazenamento em disco `.local_media/` para desenvolvimento/testes com proteção explícita anti-Path Traversal (`resolve().is_relative_to(...)`).
* Isolamento estrito de posse (`users/{user_id}/...`) imposto em pré-assinatura, upload, leitura e vínculo ao flashcard.

---

## 3. Consequências

### Positivas:
* **Fidelidade Cognitiva Anki FSRS-4.5:** Intervalos adaptativos baseados em estabilidade $S$, dificuldade $D$ e previsibilidade nos 4 botões aumentam a eficiência do estudo diário.
* **Portabilidade Completa Anki:** Suporte nativo a pacotes `.apkg` (zstd `anki21b` e legados `anki21`/`anki2`), sub-baralhos `Pai::Filho`, mídias embutidas e CSV/TSV.
* **Arquitetura Enxuta e Segura:** Remoção de código morto, bloqueio contra Zip-Slip, Zip-Bomb, Path Traversal e IDOR, com zero custos de APIs de IA.

### Negativas / Mitigações:
* **Necessidade de bucket S3 em nuvem para mídias:** Provisionado declarativamente em `infra/template.yaml` com política privada e regras CORS mínimas. *Mitigação:* `LocalMediaStorageAdapter` permite execução e testes completos localmente sem AWS.
* **Importações `.apkg` muito grandes:** Pacotes acima de 100 MB ou 250 MB descomprimidos são bloqueados preventivamente para evitar exaustão de memória em AWS Lambda.
