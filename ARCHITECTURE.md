# StudyMind AI — Technical Architecture

**Version:** 3.1 (corrected implementation baseline)  
**Date:** 29 December 2026  
**Status:** Architecture approved as an implementation direction; provider/deployment gates remain open.  
**Companion document:** `PRD.md`

> This document consolidates the previously reviewed Architecture V3 and the corrections identified during review. It is not approval to use unapproved AI providers with real student documents or to launch publicly on unverified free tiers.

---

## 0. Decisions and gates

| Area | Decision | Status |
|---|---|---|
| Overall design | Modular monolith | Approved |
| Frontend | React + TypeScript + Vite | Approved |
| Backend | Python + FastAPI | Approved |
| Primary database | PostgreSQL + SQLAlchemy + Alembic | Approved |
| Vector search | Qdrant Cloud behind adapter | Conditional on provider limits and recovery test |
| PDF extraction | `pypdf` | Preferred; test complex/non-English fixtures |
| Object storage | Private S3-compatible storage behind adapter; R2 is a candidate | Provider/card/pricing/retention gate open |
| Embeddings | Hosted embedding provider behind `EmbeddingProvider` | Provider and terms gate open |
| LLM | `LLMProvider` abstraction | Provider and terms gate open |
| Hosting | Vercel frontend + Render FastAPI for prototype | Plan restrictions and runtime tests required |
| Background jobs | Durable PostgreSQL job table and in-process worker | Approved with strict concurrency/recovery controls |
| Public launch with real student documents | Not approved until provider/privacy gates close | Blocked |

### Mandatory preconditions

1. Use synthetic or public, non-personal PDFs until the chosen LLM and embedding providers' current official terms, age rules, data retention, region availability, and intended-use restrictions have been reviewed.
2. Gemini free tier is not approved for real student documents or a public student-facing launch. It may be used for development only with synthetic/public non-personal test content if current terms permit that use.
3. Groq is not selected for the consumer/student-facing application.
4. Vercel Hobby is only suitable if the project meets its current personal/non-commercial restrictions. Verify the official policy before deployment.
5. Render Free is a prototype/demo target, not a production reliability guarantee. Verify current CPU/RAM, sleep, bandwidth, timeout, and suspension conditions.
6. R2 is a candidate, not an unconditional choice. Verify official pricing, card requirement, upload method, retention, and data-handling terms before storing real user documents.
7. If a provider gate remains open, implement its adapter/interface and fake test adapter; do not send real user documents to it.

---

## 1. System overview

Use a **modular monolith**:

- One React single-page application.
- One FastAPI application/process.
- One durable PostgreSQL-backed job queue.
- Managed PostgreSQL, object storage, vector search, and AI providers.
- No Redis, Celery, or separate microservices for V1.

PostgreSQL is the source of truth. It stores document metadata, extracted chunks, conversations, quizzes, and durable jobs. Qdrant stores vectors and filter payloads only and must be rebuildable from PostgreSQL.

The browser calls the backend through `/api/*` on the frontend's origin using a Vercel rewrite, subject to a Day-4 proxy spike. PDF upload is streamed through the API in V1 so the backend can enforce the size limit while receiving bytes. If this proves unsuitable, revise the design explicitly and verify the storage provider's server-enforced upload-size policy before switching to direct signed uploads.

### Backend modules

```text
backend/
  app/
    api/              # versioned FastAPI routers
    core/             # settings, security, logging, exceptions
    db/               # SQLAlchemy session, base, migrations
    models/           # ORM models
    schemas/          # Pydantic request/response schemas
    repositories/     # user-scoped data access
    services/         # auth, documents, ingestion, RAG, quizzes, jobs
    providers/
      storage/
      vectors/
      embeddings/
      llm/
    workers/          # durable job claim/lease/dispatch
    main.py
  alembic/
  tests/
```

Routes call services. Services use repositories and provider interfaces. Every user-data repository operation receives the authenticated `user_id` or a validated parent resource.

---

## 2. Technology choices

| Layer | Choice | Notes |
|---|---|---|
| Frontend | React, TypeScript, Vite | React Router, TanStack Query, Tailwind, shadcn/ui |
| PDF viewing | react-pdf / PDF.js | Open exact physical page |
| Backend | Python, FastAPI, Pydantic, Uvicorn | One web process for prototype |
| ORM/migrations | SQLAlchemy 2, Alembic | PostgreSQL |
| Database | PostgreSQL (Neon candidate) | Confirm current limits/retention |
| Vector DB | Qdrant Cloud | One collection initially; vector dimension determined by selected embedding model |
| File storage | Private S3-compatible object storage | Adapter; R2 candidate |
| PDF extraction | `pypdf` | Extraction runs in a child process with limits |
| Embeddings | Hosted provider adapter | Do not hardcode one vendor into business logic |
| LLM | Hosted provider adapter | JSON/schema-constrained output |
| Authentication | Argon2id + short-lived access JWT + rotating opaque refresh token | Cookie-based refresh |
| Tests | pytest, Vitest, React Testing Library, Playwright | Unit, integration, one full E2E flow |
| Hosting | Vercel + Render prototype | Subject to terms and Day-4 tests |

Do not choose a model dimension, model name, token limit, rate limit, or pricing based on assumption. Store model/provider configuration centrally and validate against official provider documentation and account console.

---

## 3. Runtime topology

```mermaid
flowchart LR
  B[Browser: React SPA] -->|same-origin /api| V[Vercel static app + rewrite]
  V --> A[FastAPI]
  subgraph R[Render web service]
    A --> W[Durable job worker loop]
    W --> P[Isolated PDF subprocess]
  end
  A --> DB[(PostgreSQL)]
  W --> DB
  A --> S[(Private object storage)]
  W --> S
  A --> Q[(Qdrant)]
  W --> Q
  A --> E[Embedding provider]
  W --> E
  A --> L[LLM provider]
  W --> L
```

### Resource controls for a small Render instance

The API and worker share one service and its resource limits. Treat this as a prototype constraint, not an assumption that heavy processing will fit.

- One PDF ingestion job at a time.
- Bound embedding and LLM concurrency.
- Run PDF parsing in a child process with timeout and memory limits.
- Keep extraction imports isolated from the API process where possible.
- Do not load local embedding models into Render.
- Test a maximum permitted PDF under realistic concurrent API activity.
- Record peak memory, CPU time, total processing time, and API responsiveness.
- Initial gate: 100-page/10 MB fixture completes within 5 minutes and peak total memory remains below 400 MB. If it fails, reduce limits or move to a larger host; do not weaken safety checks.
- A sleeping/restarted service must recover jobs from PostgreSQL leases.

---

## 4. Database design and integrity

Use UUID primary keys and `timestamptz` timestamps. Apply migrations through Alembic.

### Core entities

- `users`
- `refresh_tokens`
- `documents`
- `document_chunks`
- `jobs`
- `conversations`
- `conversation_documents`
- `messages`
- `message_citations`
- `quizzes`
- `quiz_documents`
- `quiz_questions`
- `quiz_question_sources`
- `quiz_attempts`
- `quiz_attempt_answers`
- `usage_events`
- `rate_limits`

### Ownership constraints — mandatory

Application checks alone are insufficient. Use composite unique keys and foreign keys, or equivalent database constraints, to prevent cross-user relationships.

Recommended pattern:

- `documents`: unique `(id, user_id)`.
- `conversations`: unique `(id, user_id)`.
- `quizzes`: unique `(id, user_id)`.
- `conversation_documents` contains `conversation_id`, `document_id`, and `user_id`; composite FKs enforce that both parent rows have the same `user_id`.
- `quiz_documents` follows the same pattern for quiz and document.
- `quiz_attempts` carries `user_id` or has a composite FK through `(quiz_id, user_id)`.
- `quiz_questions` has a unique `(id, quiz_id)`.
- `quiz_attempt_answers` must enforce that the referenced question belongs to the same quiz as the attempt, using a composite key/FK or equivalent constraint.
- Every API still performs explicit ownership checks and returns 404 for missing and not-owned resources.

### Suggested table details

| Table | Important fields and constraints |
|---|---|
| `users` | id, normalized unique email, password_hash, created_at |
| `refresh_tokens` | user_id, token_hash unique, family_id, expires_at, family_expires_at, used_at, revoked_at |
| `documents` | id, user_id, title, original_filename, storage_key, size_bytes, sha256, page_count, status, failure_code, warning, chunk_count, index_version, deleted_at, purged_at |
| `document_chunks` | id (stable Qdrant point ID), document_id, chunk_index, page_number, content; unique `(document_id, chunk_index)` |
| `jobs` | type (`ingest`, `reindex`, `cleanup`, `quiz`), document_id?, quiz_id?, status, attempts, run_after, lease_token, lease_expires_at, last_error |
| `conversations` | id, user_id, title, created_at, updated_at |
| `conversation_documents` | conversation_id, document_id, user_id; composite primary/foreign keys |
| `messages` | id, conversation_id, role, content, status, reply_to_id?, client_request_id; unique request ID per conversation |
| `message_citations` | message_id, ordinal, document_id, source_chunk_id, page_number, snippet |
| `quizzes` | id, user_id, title, difficulty, question_count, status, failure_code |
| `quiz_documents` | quiz_id, document_id, user_id; composite primary/foreign keys |
| `quiz_questions` | id, quiz_id, ordinal, prompt, options, correct_index, explanation |
| `quiz_question_sources` | question_id, document_id, source_chunk_id, page_number, snippet |
| `quiz_attempts` | id, quiz_id, user_id, score, total, client_request_id, submitted_at |
| `quiz_attempt_answers` | attempt_id, quiz_id, question_id, selected_index, is_correct |
| `usage_events` | user_id, kind, units, reference_id, created_at |
| `rate_limits` | hashed key, window_start, count |

### Deletion semantics

- Deleting a conversation removes its messages and citations but never its PDFs.
- Deleting a quiz removes its questions, sources, and attempts.
- Deleting a document removes its chunks and vectors and the stored PDF through a durable cleanup job.
- When a document is deleted, citation/quiz source snippets derived from it must be cleared or redacted. Keep only minimal metadata needed to show “Source deleted” if the product requires it.
- Document deletion must not accidentally cascade-delete a conversation or quiz that also references other documents.

---

## 5. API conventions

Base path: `/api/v1`.

- JSON unless the endpoint streams PDF bytes.
- Authentication required except signup/login/refresh/health.
- A missing resource and a resource owned by another user both return 404.
- Validation errors return 422.
- Rate limits return 429 with `Retry-After`.
- Use consistent error shape, e.g. `{"error":{"code":"...","message":"...","details":{}}}`.
- List endpoints use bounded `limit` and cursor pagination.
- Use idempotency/client request IDs for retryable message, quiz, and attempt submissions.

### Authentication

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/auth/signup` | Create account |
| POST | `/auth/login` | Authenticate |
| POST | `/auth/refresh` | Rotate refresh token |
| POST | `/auth/logout` | Revoke session |
| GET | `/auth/me` | Current user |

### Documents

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/documents` | Stream/upload PDF; create processing record |
| GET | `/documents` | List own documents |
| GET | `/documents/{id}` | Get metadata/status |
| PATCH | `/documents/{id}` | Rename |
| DELETE | `/documents/{id}` | Begin durable deletion |
| GET | `/documents/{id}/file` | Ownership-checked PDF stream |
| GET | `/documents/{id}/status` | Processing progress |
| POST | `/documents/{id}/retry` | Retry eligible failed processing |

### Conversations and messages

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/conversations` | Create with `document_ids[]` |
| GET | `/conversations` | List history |
| GET | `/conversations/{id}` | Get conversation and selected docs |
| PATCH | `/conversations/{id}` | Rename/change selection if supported |
| DELETE | `/conversations/{id}` | Delete conversation only |
| GET | `/conversations/{id}/messages` | Read history |
| POST | `/conversations/{id}/messages` | Ask a question |

### Quizzes and attempts

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/quizzes` | Create generation job with `document_ids[]`, difficulty, question count |
| GET | `/quizzes` | List quizzes |
| GET | `/quizzes/{id}` | Get quiz questions without correct answers |
| DELETE | `/quizzes/{id}` | Delete quiz and attempts |
| POST | `/quizzes/{id}/attempts` | Submit and score |
| GET | `/quizzes/{id}/attempts` | List attempts |
| GET | `/quiz-attempts/{id}` | Review attempt |

### Health

- `GET /health/live`: process liveness only; no database query.
- `GET /health/ready`: checks required dependencies; protected or sanitized so it exposes no secrets/internal details.

---

## 6. Authentication and security

### Passwords and tokens

- Argon2id password hashing; benchmark parameters on the target host.
- Short-lived access JWT with fixed allowed algorithm and strong secret.
- Access token held in memory on the frontend, not localStorage.
- Random opaque refresh token stored hashed server-side.
- Refresh token rotates on use; reuse revokes its token family.
- Refresh cookie: `HttpOnly`, `Secure`, `SameSite=Strict`, narrow `/api/v1/auth` path, no broad Domain attribute.
- Refresh/logout enforce exact Origin and CSRF protection.
- Avoid simultaneous refresh races across tabs; coordinate refresh requests.

### Authorization

- Derive `user_id` only from the authenticated identity.
- Validate ownership for every document, conversation, message, quiz, question, and attempt route.
- For multi-document requests, validate every ID; reject the entire request if any ID is foreign, deleted, unready, or unindexed.
- Recheck source ownership/readiness when generating an answer or quiz and before returning/opening citations.
- Qdrant search and delete always filter by `user_id` and selected `document_id` values.

### Upload safety

1. Enforce the 10 MB limit while streaming request bytes; abort before accepting excess data.
2. Do not trust client filename, extension, MIME type, size, or checksum.
3. Require PDF signature and successful parser open.
4. Compute SHA-256 on the server.
5. Reject encrypted/corrupt PDFs and page counts above 100.
6. Parse in an isolated child process with timeout and memory cap.
7. Bound extracted text and chunk counts.
8. Store files in a private bucket under a server-generated key.
9. Serve only through an ownership-checked endpoint.

### Prompt-injection defense

- PDF text is data, never instructions.
- Delimit retrieved sources clearly.
- The model has no tools, database access, secrets, or arbitrary network access.
- Require structured output.
- Validate every source identifier and citation server-side.
- Render safe text/sanitized Markdown; no arbitrary raw HTML, image embeds, or automatic external links.
- These measures reduce risk but do not guarantee semantic correctness.

### Logging

Never log passwords, tokens, raw PDF text, user prompts, answer content, signed URLs, or provider secrets. Log request IDs, safe error codes, job IDs, timing, and non-sensitive operational metadata.

---

## 7. PDF ingestion pipeline

```mermaid
flowchart TD
  A[Receive PDF stream] --> B{Size and request limits valid?}
  B -- no --> X[413 / reject]
  B -- yes --> C[Check PDF signature and hash]
  C --> D[Check user quota and duplicate]
  D --> E[Store private object + create document/job]
  E --> F[Claim durable job]
  F --> G[Isolated pypdf extraction]
  G --> H{Readable text and page limit valid?}
  H -- no --> I[Failed with stable reason]
  H -- yes --> J[Chunk page by page]
  J --> K[Persist chunks in PostgreSQL]
  K --> L[Embed in bounded batches]
  L --> M[Upsert deterministic points in Qdrant]
  M --> N[Verify exact expected point IDs and payload]
  N --> O{Complete and correct?}
  O -- no --> P[Retry/reindex; remain unavailable]
  O -- yes --> Q[Mark Ready]
```

### Document states

`processing -> ready` or `failed`. Deletion is represented by a tombstone/deletion timestamp and durable cleanup status.

### Extraction and chunking

- Extract text page-by-page.
- Never allow a chunk to cross a page boundary.
- Store physical page index as 1-based PDF page position, not printed page label.
- Split on paragraph/sentence boundaries.
- Initial chunk target from V3: approximately 1,600 characters with 240-character overlap; validate against token counts and non-English fixtures before freezing.
- Detect textless/scanned PDFs and reject with a clear unsupported-scanned-PDF reason.
- Mixed PDFs may be Ready with an explicit warning for unreadable pages if this behavior is tested and documented.
- Keep extraction logic behind a service boundary so parser can be replaced.

### Idempotency and job recovery

- Deterministic chunk/vector IDs so retries overwrite instead of duplicate.
- Job rows survive process restart.
- Claim jobs using transactional row locking (`FOR UPDATE SKIP LOCKED`).
- Lease every running job with a unique token and expiry.
- Heartbeat during work; every write checks the current lease token.
- Expired leases return to the queue.
- Bounded exponential backoff; distinguish permanent from retryable failures.
- One ingestion job at a time on the small prototype host.
- Do not rely on browser polling or FastAPI in-memory background tasks for durability.

### Qdrant verification — mandatory correction

A matching point count is not enough. Before a document becomes Ready:

1. Compute the full expected deterministic point-ID set from PostgreSQL chunks.
2. Retrieve/scroll all indexed point IDs for that document.
3. Compare the complete expected and actual ID sets (missing and unexpected IDs).
4. Verify each point's `user_id`, `document_id`, page, and chunk metadata against PostgreSQL.
5. Verify vector dimension/model version and collection configuration.
6. Mark Ready only if the full check passes.

The same full-set verification is required after reindex/rebuild. A partial index must never be queried as if complete.

---

## 8. Vector index and recovery

- PostgreSQL owns chunk text and metadata.
- Qdrant owns vectors and filter payload only.
- Use one collection initially; collection name/version must encode embedding model and dimension.
- Payload includes at least `user_id`, `document_id`, `page_number`, and `chunk_index`.
- Create payload indexes for tenant and document filters.
- Stable deterministic point IDs support safe retries.
- Keep an explicit `index_version` on each document.

### Rebuild procedure

1. Create/verify the collection and payload indexes.
2. Mark affected documents as index rebuilding/unavailable.
3. Re-embed their PostgreSQL chunks in bounded batches.
4. Upsert deterministic point IDs.
5. Verify the exact full expected ID set and payload metadata.
6. Only then restore document Ready/indexed status.
7. Record rebuild counts, failures, and model version.

Qdrant free-cluster inactivity/suspension/deletion behavior must be rechecked in official documentation and the account console. Do not assume a suspended or deleted cluster can recover automatically. Rehearse a rebuild from PostgreSQL before release.

---

## 9. RAG, multi-document retrieval, and citations

### Retrieval

1. Authenticate and validate conversation ownership.
2. Load selected documents and confirm all belong to the user, are Ready, and have the expected index version.
3. Embed the query using the configured provider.
4. Search Qdrant with mandatory `user_id` and selected `document_id` filters.
5. Retrieve candidate chunk text from PostgreSQL.
6. Deduplicate/rank candidates and build a bounded context.
7. If evidence is insufficient, return a refusal.
8. Otherwise call the LLM with delimited source blocks and a strict JSON schema.
9. Validate source IDs and citation metadata server-side.
10. Persist user and assistant messages idempotently.

### Multi-PDF retrieval

- Search only selected documents.
- Ensure one selected document cannot cause another user's chunks to appear.
- Bound candidate count/context size.
- If a question needs evidence from multiple PDFs, preserve relevant evidence from each.
- Do not force a citation from every selected document if it is not relevant.

### Refusal behavior

Use retrieval thresholds calibrated on a development set, not arbitrary scores. The model's answerability decision is supplementary, not authoritative. If there is no adequate evidence, return a fixed refusal. If the index is missing/incomplete, return a recoverable index error rather than a content-based refusal.

### Citation validation

- Server assigns temporary source labels such as `S1`, `S2`.
- The model returns only labels; it must not invent document IDs or page numbers.
- Reject unknown labels.
- Build citation document/page/chunk from stored source metadata.
- Optionally require a supporting quote to exist in the chunk after normalization.
- Persist citation metadata with the assistant message.
- Recheck ownership and source availability when history is read and when a citation is opened.
- A citation's quote existing in a chunk does not prove the answer semantically follows from it; human evaluation is required.

---

## 10. Quiz generation and scoring

### Generation

- Request includes `document_ids[]`, `difficulty` (`easy`, `medium`, `hard`), question count, and an idempotency key.
- Validate ownership, Ready state, and index availability for every selected document.
- Create a durable quiz record and job.
- Sample source chunks across selected documents and pages.
- Generate questions in bounded batches.
- Easy: recall/recognition; Medium: explanation/understanding; Hard: application or synthesis across passages.
- Require four distinct options, one valid correct index, explanation, and one or more source references.
- Validate source IDs against chunks from the selected documents.
- Save validated batches durably; do not expose the quiz as Ready until exact requested count is achieved.
- If generation fails, mark failed and release quota according to the usage policy.

### Taking and scoring

- `GET /quizzes/{id}` never returns correct answers.
- On submission, validate that each question belongs to the quiz.
- Score deterministically in backend code; unanswered questions score zero.
- Persist immutable attempts and answers.
- Return correct answers, explanations, and page citations only after submission.
- Allow review of past attempts.

### Quiz ownership integrity

A quiz's selected documents must belong to the same user as the quiz. Each submitted answer must reference a question belonging to that same quiz. Enforce these constraints in PostgreSQL using composite FKs or equivalent integrity constraints, in addition to service-layer checks.

---

## 11. Document deletion and cleanup

1. In a database transaction, mark the document deleted/tombstoned and make it disappear from the library.
2. Cancel or invalidate ingestion jobs.
3. Remove document chunks from PostgreSQL.
4. Clear source snippets derived from the document in citations/quiz sources where required by the PRD/privacy behavior.
5. Enqueue durable cleanup for Qdrant points and stored object.
6. Delete vector points using both user and document filters.
7. Delete the object from private storage.
8. Mark purge complete only when both external deletions succeed.
9. Retry failures safely; cleanup operations must be idempotent.
10. Reconcile orphaned objects/vectors periodically.

Do not cascade-delete conversations or quizzes merely because one selected document is deleted. Preserve history according to PRD semantics, but mark affected sources unavailable and remove derived snippets where required.

---

## 12. Frontend architecture and UX

### Routes

- `/signup`, `/login`
- `/` — Dashboard
- `/documents`
- `/documents/:id?page=n`
- `/chat/new`, `/chat/:id`
- `/history`
- `/quizzes`
- `/quizzes/new`
- `/quizzes/:id`
- `/attempts/:id`
- `/settings`

### Main reusable components

- Application shell, sidebar, header, mobile navigation.
- Page headers, cards, buttons, form controls, dialogs, dropdowns.
- Upload dropzone, document list, processing status, rename/delete dialogs.
- Document selector, message list, composer, citation chip, source panel/PDF viewer.
- Quiz configuration, quiz runner, result summary, explanation/source card.
- Skeletons, empty states, error states, toasts.

### UX requirements

- Professional, coherent educational SaaS visual identity.
- Responsive at 375 px, 768 px, and 1280 px.
- Desktop chat can show conversation and source/PDF side-by-side.
- On narrow screens, PDF/source view opens as a full-screen view with a back action.
- Clear processing progress, error reason, retry behavior, empty states, and loading states.
- No fake documents, conversations, quiz results, statistics, or successful actions.
- Keyboard-accessible controls, semantic HTML, visible focus, labels, and readable contrast.
- Model output rendered safely.

### API client

- Centralized API client with typed responses.
- Access token kept in memory.
- On 401, coordinate one refresh operation and retry once.
- Do not store refresh tokens in JavaScript-accessible storage.
- Handle cold-start delays with a clear “server is waking up” state and safe retry behavior.

---

## 13. Provider abstraction and privacy gates

Define replaceable interfaces:

- `StorageProvider`: put/get/delete/head/stream operations.
- `EmbeddingProvider`: embed query and document chunks; expose model/version/dimension.
- `VectorStore`: create collection, upsert, search, delete, scroll/retrieve IDs, verify payload.
- `LLMProvider`: generate structured answer and structured quiz questions.

Do not leak provider SDK objects into domain services.

### Provider approval checklist

Before real student documents are processed, record:

- Current official terms and permitted application use.
- Minimum age and whether the app may be accessed by under-18 users.
- Whether inputs/outputs are used for training or product improvement.
- Human review/access policy.
- Retention and deletion behavior.
- Data region and availability in India.
- Pricing, free-tier quota, rate limits, and card requirements.
- Whether the provider permits consumer/student-facing use.
- A monthly spend cap and emergency kill switch.

Until the checklist is approved, use fake adapters or synthetic/public non-personal test data only.

---

## 14. Hosting, deployment, and Day-4 spikes

### Prototype target

- Vercel for static frontend and `/api` rewrite.
- Render for one FastAPI web service and in-process worker.
- Neon or another approved managed PostgreSQL provider.
- Qdrant Cloud or an approved vector provider.
- Private S3-compatible object storage.

These are provisional provider choices. Verify current official limits before relying on them.

### Day-4 go/no-go tests

- 10 MB upload path through the actual Vercel rewrite.
- 30-second API request through the rewrite.
- Refresh-cookie behavior through the proxy.
- Correct forwarded client IP behavior; trust only verified proxy headers.
- Worst-case 100-page PDF parse with peak memory measurement.
- API health/status endpoints remain responsive during PDF processing.
- Confirm host request timeout, body size, bandwidth, sleep, and restart behavior.

If the rewrite fails, evaluate a custom-domain `app.` / `api.` split and revise cookie/CSRF design. If memory fails, reduce size/page limits or use a larger host; do not bypass parser isolation.

### Deployment practices

- Run migrations deliberately and safely; do not blindly run schema changes in a build step if it can cause deployment races.
- Use environment variables/secrets manager for credentials.
- Keep separate development and production database credentials.
- Use a staging database/branch for migration tests.
- Back up PostgreSQL before risky migrations.
- Do not use uptime pingers to evade free-tier sleep policies.
- Do not claim deployment success without an actual deployment and smoke test.

---

## 15. Job processing and operational controls

- Durable jobs stored in PostgreSQL.
- Claim with `FOR UPDATE SKIP LOCKED`.
- Lease token and expiry on every running job.
- Heartbeat during long work.
- Every state-changing write verifies current lease token.
- Expired leases return to queued state.
- Bounded retries with exponential backoff and explicit permanent/transient failure classes.
- A provider 429 respects `Retry-After` and does not create a hot retry loop.
- Worker sweeps at startup and while pending work exists; avoid continuous idle database polling that prevents scale-to-zero.
- Process one ingestion job at a time on the constrained prototype host.
- Quiz generation is also a durable job.
- A job interrupted by host sleep/restart resumes from persisted state or safely retries idempotently.

---

## 16. Quotas and cost controls

Initial PRD/product limits to enforce server-side:

- 10 MB per PDF.
- 100 pages per PDF.
- 10 documents per user.
- Up to 5 selected documents per chat/quiz unless revised by explicit decision.
- 30 questions per day.
- 5 quizzes per day.
- Maximum 30 questions per quiz.

Use atomic database transactions for quota reservations. Release reservations when generation fails where appropriate. Add per-user and global AI-call caps, output-token limits, provider timeout, retry budget, and `AI_ENABLED` kill switch. Never rely only on frontend quota checks.

---

## 17. Testing strategy

Tests are written with each milestone.

### Backend
- Unit: password/token, PDF validation, extraction, chunking, retrieval filters, citation validation, quiz validation/scoring, quota logic.
- Integration: real PostgreSQL; fake external providers; upload-to-ready; multi-PDF chat; history; quizzes; attempts; cleanup; lease expiry; reindex.
- Security: cross-user access for every ID route; mixed-owner document IDs; invalid/expired/tampered JWT; refresh reuse; CSRF/origin; malicious PDF; oversized PDF; prompt injection; safe output rendering.

### Frontend
- Component tests for navigation, forms, upload states, empty/error/loading states, citation interactions, quiz flow.
- Responsive/browser tests at mobile/tablet/desktop sizes.
- No fake successful API response in production code.

### End-to-end
Run the complete PRD flow: signup -> upload -> processing -> select multiple PDFs -> ask -> open citation -> generate quiz -> submit -> review -> reopen history -> delete conversation/document.

### Qdrant consistency
- Verify exact expected ID set, not just point count.
- Verify payload ownership/document/page metadata.
- Test partial indexing, missing points, unexpected points, and full rebuild.

### RAG evaluation

Use a development set for tuning and a separate held-out set. The architecture target is at least 30 held-out questions, including:
- 10 answerable from one passage.
- 5 requiring multiple chunks.
- 5 requiring multiple PDFs.
- 10 unanswerable.

Targets from the PRD:
- Correct page retrieval >= 85%.
- Citation support >= 90% by human review.
- Correct refusal on unanswerable questions >= 90%.

Report actual results, raw counts, model/provider versions, settings, commit, and date. Current results are **not measured** until the test is actually run. Do not tune against held-out results and then report them as independent evaluation.

---

## 18. Milestone roadmap

| Milestone | Days | Scope |
|---|---|---|
| M0 — Decisions | 1 | Freeze schema/API, provider/privacy gates, hosting spikes plan |
| M1 — Foundation | 2–4 | Frontend shell, FastAPI, database/migrations, CI, early deployment |
| M2 — Authentication | 5–6 | Signup/login/logout, token rotation, ownership tests |
| M3 — Ingestion | 7–8 | Upload, storage, durable jobs, PDF extraction |
| M4 — Indexing | 9–10 | Page-aware chunking, embeddings, Qdrant |
| M5 — Retrieval | 11–12 | Filtered retrieval, evaluation and tuning |
| M6 — Chat | 13–15 | Multi-PDF conversations, refusal, citations, PDF viewer |
| M7 — Management | 16–17 | Document rename/delete, history/delete, cleanup/reindex |
| M8 — Quizzes | 18–20 | Difficulty, multi-PDF generation, scoring, review |
| M9 — Hardening | 21–22 | Security matrix, recovery drills, responsive/regression tests |
| M10 — Release | 23–25 | Final evaluation, deployment, README, demo |

Testing and review occur in every milestone. Do not defer all testing to M9.

---

## 19. Decisions that remain open

These are blockers for real-user deployment, not reasons to fake provider approval:

1. Final LLM and embedding provider after official terms, age, privacy, retention, region, price, and consumer-use checks.
2. Whether the product is strictly 18+; an age checkbox alone may not satisfy provider terms.
3. Monthly spending cap and provider kill switch.
4. R2 payment-card requirement and official terms, or selection of another storage provider.
5. Current Vercel Hobby eligibility for the project's intended use.
6. Current Render free-tier CPU/RAM, bandwidth, timeout, sleep, and suspension limits.
7. Current Qdrant inactivity, suspension, deletion, and recovery rules.
8. Applicable Indian privacy/data-protection obligations.
9. Final selected-document cap and exact daily quota values where the PRD and earlier architecture differ.

Record the evidence URL, date checked, decision, and owner for each gate. Recheck before release.

---

## 20. Architecture acceptance checklist

- [ ] Modular monolith; no unnecessary services.
- [ ] PostgreSQL is source of truth; chunks can rebuild Qdrant.
- [ ] Multi-document conversations and quizzes use link tables.
- [ ] Database constraints prevent cross-user links.
- [ ] Quiz answers are constrained to questions in the same quiz.
- [ ] Every user-data route checks ownership.
- [ ] PDF size is enforced while streaming.
- [ ] PDF extraction is isolated and resource-bounded.
- [ ] Jobs are durable, leased, idempotent, and recoverable.
- [ ] One ingestion job at a time on the small host.
- [ ] Document Ready requires exact Qdrant ID-set and payload verification.
- [ ] Citations are mapped from server-side chunk metadata.
- [ ] Correct answers are hidden until quiz submission.
- [ ] Deletion semantics preserve unrelated conversations/quizzes.
- [ ] Provider terms are approved before real student documents are used.
- [ ] Day-4 proxy, cookie, timeout, and memory spikes are measured.
- [ ] PRD F1–F9 have implementation and test traceability.
- [ ] RAG targets are measured honestly before release.

**Final status:** This is the implementation baseline for M1 and subsequent milestones. Public deployment with real student documents remains blocked until the provider/privacy gates above are closed.

---

## 21. Milestone 1 Explicit Decisions & Schema Schedule

- **Question text max length** (PRD Section 6 range 1,000–2,000): Frozen at `2000` characters (`MAX_QUESTION_CHARS=2000`) for M1 configuration; revisit only via explicit API schema decision.
- **Selected documents per chat/quiz**: Configured as `5` (`MAX_SELECTED_DOCS=5`), configurable centrally.
- **Database schema migration schedule**: Initial Alembic migration `0001_initial_schema` creates the complete 17-table schema with database-level composite ownership constraints so M2–M8 build directly against verified tables:
  - M2 (Authentication): `users`, `refresh_tokens`, `rate_limits`
  - M3–M4 (Ingestion & Indexing): `documents`, `document_chunks`, `jobs`
  - M6–M7 (Chat & Management): `conversations`, `conversation_documents`, `messages`, `message_citations`, `usage_events`
  - M8 (Quizzes): `quizzes`, `quiz_documents`, `quiz_questions`, `quiz_question_sources`, `quiz_attempts`, `quiz_attempt_answers`

---

## 22. Milestone 2 Implementation Notes (Authentication)

- **Canonical endpoints:** Follows Section 5 (`POST /api/v1/auth/signup`, `POST /api/v1/auth/login`, `POST /api/v1/auth/refresh`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me`) and Section 12 (`/signup`, `/login`).
- **Password hashing:** Argon2id (`time_cost=2`, `memory_cost=19456`, `parallelism=1`) with constant-time dummy-hash verification on unknown email login attempts to mitigate timing enumeration.
- **Token transport & rotation:** Short-lived HS256 access JWT held in browser memory only (`inMemoryAccessToken`); 384-bit opaque refresh token hashed with SHA-256 in `refresh_tokens`, delivered in `HttpOnly`, `SameSite=Strict`, `Path=/api/v1/auth` cookie. Refresh performs atomic single-use marking (`used_at IS NULL AND revoked_at IS NULL`) and revokes the entire `family_id` on reuse or race detection.
- **CSRF & Origin enforcement:** Cookie-bearing `POST /api/v1/auth/refresh` and `POST /api/v1/auth/logout` validate exact `Origin`/`Referer` against `CORS_ORIGINS` plus a double-submit `studymind_csrf` cookie / `X-CSRF-Token` header.
- **Rate limiting:** Fixed-window per-IP+route counters persisted in PostgreSQL `rate_limits` for `/signup`, `/login`, and `/refresh`.
