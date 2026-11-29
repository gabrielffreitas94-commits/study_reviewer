# ADR-011: Remoção Total de IA, Algoritmo Anki FSRS-4.5 Unificado e Mídia Always Free no Neon PostgreSQL

* **Status:** `Aceito`
* **Data:** 2026-11-29
* **Autor:** Equipe de Arquitetura — Study Reviewer
* **Contexto Técnico:** [PRD.md](../../PRD.md), [ADR-001](ADR-001-clean-architecture-layering.md), [ADR-007](ADR-007-session-management-aes-256-gcm.md), [ADR-009](ADR-009-audit-logs-and-historical-retention.md), [ADR-010](ADR-010-local-offline-auth-and-workspace-architecture.md)

---

## 1. Contexto

A evolução do **Study Reviewer** consolidou três demandas estruturais combinadas ao requisito de custo operacional **R\$ 0,00 perpétuo (Always Free)**:

1. **Remoção Completa de IA e Legado Não-SRS:** Eliminar 100% de integrações, prompts, estimativas de chunks, ledgers de tokens e fluxos obsoletos (`Subject`, `Topic`, Pool estocástica sem repetição espaçada), evitando complexidade desnecessária, custos externos e poluição cognitiva.
2. **Unificação de Repetição Espaçada com Anki FSRS-4.5:** O espaçamento por níveis fixos `[1, 7, 15, 30, 60, 90, 180]` era rígido demais e não refletia a curva matemática real de retenção e estabilidade individual de memória. Adotar o **FSRS-4.5** (*Free Spaced Repetition Scheduler*, retenção alvo padrão de `0.90` e 4 botões *Errei / Difícil / Bom / Fácil*) aproxima o sistema do estado da arte do Anki.
3. **Sistema Completo de Flashcards Multimídia em Infraestrutura 100% Gratuita (R\$ 0,00):** Construir um sistema de flashcards no estilo Anki com baralhos hierárquicos (`Pai::Filho`), cartões Frente/Verso em Markdown + imagens (upload, `Ctrl+V`) + gravação/reprodução de áudio (`MediaRecorder`), desfazer última revisão (*Undo*), navegador de cartões e importação de pacotes `.apkg` (incluindo `collection.anki21b` compactado com `zstandard`) sem utilizar Amazon S3 pago (evitando cobrança após o período Free Tier de 12 meses e eliminando necessidade de permissões S3 adicionais na AWS).

---

## 2. Decisão

Adotamos a seguinte arquitetura em quatro pilares **100% Always Free**:

### 2.1 Governança Zero-IA Estrita
* Nenhum SDK, endpoint, variável de ambiente, tabela ou botão de cópia de prompt para IA pode existir no código-fonte, infraestrutura AWS, pipelines CI/CD ou templates HTML/JS.
* Imposições automatizadas são verificadas continuamente por `tests/governance/test_no_ai_governance.py`.

### 2.2 Motor Determinístico FSRS-4.5 Unificado
* Implementado em Python puro na camada de Domínio (`src/domain/fsrs.py` — `FSRSSchedulerService`), respeitando Clean Architecture ([ADR-001](ADR-001-clean-architecture-layering.md)).
* Aplicado uniformemente tanto em **Flashcards** quanto em **Perguntas Abertas** (incluindo a Arena do **Grimório do Nó RPG**, mantendo Modo Treino Livre quando `state == "REVIEW"` e `due_at > today`).
* Os níveis RPG (`0` a `6`) dos nós derivam deterministicamente da estabilidade $S$ em dias (`derive_mastery_level`).
* `ReviewAuditLog` preserva snapshots completos de estado pré/pós-revisão (`state_before/after`, `stability_before/after`, `difficulty_before/after`, `due_before/after`, `reps_before`, `lapses_before`, `step_before`), viabilizando auditoria e **Undo** sem perda de histórico.

### 2.3 Autenticação Google OAuth2 / OIDC & Persistência Limpa (11 Tabelas Always Free)
* Autenticação realizada exclusivamente via Google OAuth 2.0 / OIDC com sessões stateless cifradas em **AES-256-GCM** ([ADR-007](ADR-007-session-management-aes-256-gcm.md)), sem Redis pago.
* Schema enxuto no Neon PostgreSQL Free Plan (0,5 GB gratuitos perpétuos): `users`, `decks`, `flashcards`, `study_maps`, `study_nodes`, `study_edges`, `knowledge_sources`, `questions`, `user_question_progress`, `review_audit_logs` (`0001_clean_anki_fsrs`) e `media_objects` (`0002_media_objects`).

### 2.4 Armazenamento Privado de Mídia no Neon PostgreSQL (`DatabaseMediaStorageAdapter`) e Disco Local
* Porta `IMediaStorage` em `src/application/ports/media_storage.py` com dois adaptadores em `src/adapters/storage/media_storage.py`:
  * `DatabaseMediaStorageAdapter`: persiste objetos binários (`LargeBinary`) diretamente na tabela `media_objects` do Neon PostgreSQL Free Tier com `ON DELETE CASCADE` vinculado ao usuário e limpeza explícita na exclusão LGPD de conta, servido por endpoints autenticados (`/api/v1/media/upload` e `/api/v1/media/files/{key}`).
  * `LocalMediaStorageAdapter`: armazenamento em disco `.local_media/` para desenvolvimento/testes com proteção explícita anti-Path Traversal (`resolve().is_relative_to(...)`).
* Remoção total de `boto3`, `moto`, Amazon S3 e DynamoDB da aplicação e do CloudFormation, reduzindo a imagem Docker/ECR em ~100 MB e garantindo permanência dentro dos limites gratuitos do Amazon ECR (< 500 MB com limpeza automática de imagens antigas/sem tag), AWS Lambda Always Free (1M reqs/mês + 400.000 GB-s/mês) e Cloudflare Workers Free.
* Isolamento estrito de posse (`users/{user_id}/...`) imposto em validação de chave, upload, leitura e vínculo ao flashcard.

---

## 3. Consequências

### Positivas:
* **Custo R\$ 0,00 Perpétuo (Always Free):** Zero serviços AWS sujeitos a expiração de 12 meses (sem S3, RDS, NAT Gateway, ALB ou Redis gerenciado) e menor imagem de container no Amazon ECR (< 500 MB).
* **Fidelidade Cognitiva Anki FSRS-4.5:** Intervalos adaptativos baseados em estabilidade $S$, dificuldade $D$ e previsibilidade nos 4 botões aumentam a eficiência do estudo diário.
* **Portabilidade Completa Anki:** Suporte nativo a pacotes `.apkg` (zstd `anki21b` e legados `anki21`/`anki2`), sub-baralhos `Pai::Filho`, mídias embutidas e CSV/TSV.
* **Arquitetura Enxuta e Segura:** Remoção de código morto e dependências AWS pesadas (`boto3`), bloqueio contra Zip-Slip, Zip-Bomb, Path Traversal e IDOR, com exclusão LGPD completa (`ON DELETE CASCADE`).

### Negativas / Mitigações:
* **Cota de 0,5 GB no Neon Free Plan para mídias embutidas:** Imagens e áudios consomem armazenamento do PostgreSQL em nuvem. *Mitigação:* Limites estritos de tamanho por arquivo (`10 MB` imagem / `20 MB` áudio / payload HTTP seguro do Lambda Web Adapter) e remoção automática em cascata ao excluir flashcards ou conta.
* **Importações `.apkg` muito grandes:** Pacotes acima de 100 MB ou 250 MB descomprimidos são bloqueados preventivamente para evitar exaustão de memória em AWS Lambda.
