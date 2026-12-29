# StudyMind AI — Product Requirements Document (PRD)

**Version:** 1.0  
**Date:** 29 December 2026  
**Status:** Baseline requirements for Version 1  
**Project duration:** 25 days; approximately 75–100 development hours  
**Product type:** Responsive web application

---

## 1. Product overview

StudyMind AI is an AI-powered study assistant that lets students upload study PDFs, ask questions grounded in those documents, receive answers with page-level citations, generate multiple-choice quizzes, and review their learning.

**Product goal:** deliver a deployed, tested, portfolio-quality project that its developer can explain confidently in software engineering interviews.

### 1.1 Target user

A college student who studies from lecture notes, textbooks, and presentation PDFs and wants to revise material, ask questions, and test understanding.

### 1.2 Core user journey

1. Sign up or log in.
2. Upload one or more text-based PDFs.
3. Wait until each document is processed and marked Ready.
4. Select one or more Ready documents.
5. Ask a question and receive a grounded answer with citations.
6. Open a citation at the correct PDF page.
7. Generate a quiz from selected documents.
8. Submit answers and review the score, correct answers, explanations, and source pages.
9. Reopen or delete previous conversations; manage uploaded documents.

---

## 2. Scope

### 2.1 Version 1 — must-have requirements

| ID | Requirement | Description |
|---|---|---|
| F1 | Authentication | Signup, login, logout, secure password hashing, and protected user data. |
| F2 | PDF upload and processing | Upload PDFs and expose processing states: `processing`, `ready`, and `failed`, with a clear failure reason. |
| F3 | Document management | List, rename, and delete documents. Deletion must remove the original file, extracted chunks, and vector records; cleanup must be recoverable if a provider operation fails. |
| F4 | Chat over PDFs | Answer using retrieved content from the selected documents only. If evidence is insufficient, clearly decline rather than inventing an answer. |
| F5 | Multi-PDF questions | A user can select one or more documents for a conversation. Retrieval must be restricted to those selected documents. |
| F6 | Page citations | Answers include page-specific citations. Selecting a citation opens the correct PDF at the cited physical page. |
| F7 | Chat history | Users can list, reopen, and delete previous conversations. Deleting a conversation must not delete its source PDFs. |
| F8 | Quiz generation | Generate MCQ quizzes from selected documents, with Easy, Medium, and Hard difficulty. |
| F9 | Scoring and review | Score submissions; show correct answers, explanations, and source document/page references. |

### 2.2 Version 2 — explicitly deferred

- Flashcards.
- Chapter-wise summaries.
- Learning analytics.
- Advanced progress tracking.

### 2.3 Out of scope for Version 1

- OCR for scanned/image-only PDFs.
- Non-PDF uploads.
- Sharing documents or conversations between users.
- Native mobile applications.
- Payments or subscriptions.
- Social login, email verification, and password reset unless separately approved.

The web application must still be responsive on mobile and desktop.

---

## 3. Functional requirements and acceptance criteria

### F1 — Authentication

- A user can create an account, log in, and log out.
- Passwords are stored using a modern password-hashing algorithm; plaintext passwords are never stored.
- Protected resources are accessible only to their owner.
- Authentication failures do not reveal whether an email address exists.
- Refresh/session handling must be secure and documented.

**Acceptance:** signup, login, refresh/session renewal (if implemented), logout, and protected-route tests pass. A second user cannot access the first user's resources.

### F2 — PDF upload and processing

- Accept PDF files only.
- Validate actual file size and PDF content on the server; do not trust filename, extension, MIME type, or client-reported size alone.
- Show processing state and a useful failure reason.
- Reject encrypted, corrupt, oversized, over-page-limit, or textless/scanned PDFs with clear errors.
- Persist processing jobs so a process restart does not silently lose work.

**Initial proposed limits:** 10 MB per PDF and 100 pages per PDF. These are product limits to enforce and test; revise only through an explicit decision.

**Acceptance:** a valid text PDF becomes Ready; invalid files fail with a stable reason; interrupted jobs can be resumed or retried.

### F3 — Document management

- List the current user's documents and their statuses.
- Rename a document.
- Delete a document.
- Delete the original stored file, extracted chunks, and vector records.
- Handle partial deletion failures through durable, retryable cleanup.
- Never delete another user's data.

**Acceptance:** rename persists; deletion removes all associated source/index data after cleanup; failed cleanup is retried and visible in logs without exposing sensitive content.

### F4 — Grounded PDF chat

- A user asks questions about selected Ready documents.
- The system retrieves relevant content before generating an answer.
- The model must not use general knowledge as a substitute for missing document evidence.
- If evidence is insufficient, the system returns a clear refusal.
- PDF content is untrusted data, not instructions.

**Acceptance:** answers are grounded in retrieved source chunks; unanswerable questions are declined; prompt-injection text inside a PDF cannot override system instructions or access tools/secrets.

### F5 — Multi-document selection

- A conversation can be associated with one or more documents.
- Each selected document must belong to the authenticated user and be Ready and indexed.
- Retrieval must filter by authenticated user and the conversation's selected document IDs.
- A request containing even one foreign document ID must be rejected as a whole.

**Acceptance:** a question can use evidence from multiple selected PDFs; unselected documents are never searched; mixed-owner selections are rejected.

### F6 — Page citations

- Every citation identifies its source document and physical PDF page.
- The model does not choose or invent page numbers; the server maps source IDs to stored chunk metadata.
- Invalid source IDs or unsupported citations are discarded or cause a safe refusal.
- The UI opens the correct document at the cited page.
- If the source document is deleted, the citation is shown as unavailable.

**Acceptance:** citation document/page matches the stored source; clicking opens the correct PDF page; fabricated citation identifiers are never persisted as valid citations.

### F7 — Chat history

- Users can list and reopen conversations.
- Conversation messages and citations are retained while the conversation exists.
- Users can delete a conversation.
- Deleting a conversation deletes its messages/citations but does not delete source documents.

**Acceptance:** history reloads correctly; deleting a conversation removes its conversation data and leaves PDFs intact; cross-user access returns not found.

### F8 — Quiz generation

- Users select one or more Ready documents.
- Users choose Easy, Medium, or Hard.
- Generate multiple-choice questions grounded in selected documents.
- Each question has four distinct options and a validated correct answer.
- Questions retain source document/page references.
- Quiz generation must handle provider errors and incomplete generation without exposing partial/invalid quizzes as Ready.

**Acceptance:** all three difficulty levels work; multi-document quizzes can cite multiple selected PDFs; invalid difficulty or foreign document IDs are rejected.

### F9 — Quiz scoring and review

- Users submit selected answers.
- Scoring is deterministic on the backend; do not ask an LLM to score.
- Correct answers are not exposed before submission.
- Results show score, correct answers, explanations, and source pages.
- Attempts can be reviewed later.

**Acceptance:** known answer sets produce expected scores; answer keys are hidden before submission; every generated question has an explanation and source reference.

---

## 4. Data ownership and privacy

- Every user's documents, conversations, messages, quizzes, and attempts are private to that user.
- Every resource lookup must include ownership validation.
- User identity comes from the authenticated session/token, never from a client-supplied `user_id`.
- Database relationships should enforce same-owner links where practical, not rely only on application checks.
- Storage buckets must be private.
- API keys and provider credentials must remain on the backend.
- Do not log passwords, tokens, PDF text, prompts, signed URLs, or other sensitive content.
- Do not send real student documents to an AI/embedding provider until its current terms, age restrictions, data retention, region availability, and permitted use have been reviewed and approved.

---

## 5. AI and retrieval safety

- Retrieved PDF text is untrusted content.
- Instructions embedded in PDFs must never be treated as system/developer instructions.
- The model must have no tools, database access, secrets, or arbitrary network access.
- Use structured model output and validate source IDs server-side.
- Render model output safely; do not render arbitrary raw HTML.
- If retrieval is empty, weak, unavailable, or incomplete, return an appropriate refusal/error rather than guessing.
- Store chunk text in the primary database so the vector index can be rebuilt.

### 5.1 Evaluation targets

These are **targets, not measured results**:

| Metric | Target |
|---|---:|
| Correct source page appears in retrieved evidence | >= 85% |
| Citation support judged by human review | >= 90% |
| Correct refusal on unanswerable questions | >= 90% |

Evaluation must include answerable single-document questions, multi-chunk questions, multi-PDF questions, and unanswerable questions. Report actual counts, percentages, test set, model, configuration, and date. Never claim targets have been achieved until measured.

---

## 6. Initial product limits

These are proposed V1 limits and must be enforced server-side:

| Limit | Initial value |
|---|---:|
| PDF size | 10 MB |
| PDF pages | 100 |
| Documents per user | 10 |
| Documents selected per chat/quiz | Up to 5 unless architecture/implementation testing approves a different cap |
| Questions per day | 30 |
| Quizzes per day | 5 |
| Quiz question count | Configurable, bounded by the API; maximum 30 |
| Question text | 1,000–2,000 characters; settle one value in API schema |

Any difference between this PRD and the architecture must be resolved explicitly before implementation; do not silently pick whichever value is easier.

---

## 7. Non-functional requirements

### Reliability
- Durable job records and retry/recovery behavior.
- Idempotent upload completion, job processing, and client retries where appropriate.
- Qdrant must be rebuildable from PostgreSQL chunks.
- Do not mark a document Ready until its complete expected vector set is verified.

### Performance and resource limits
- Keep the application a modular monolith for V1.
- Bound PDF processing, embedding, and LLM concurrency.
- Test worst-case permitted PDFs against the selected host's actual memory/CPU limits.
- Keep the UI responsive while processing occurs.

### Usability
- Professional, coherent SaaS interface.
- Responsive layouts for phone, tablet, and desktop.
- Clear loading, empty, error, and success states.
- Accessible labels, keyboard navigation, readable typography, and useful feedback.

### Maintainability
- Typed frontend and backend code.
- Thin API routes; business logic in services.
- Repository/data-access boundaries.
- Provider adapters for storage, embeddings, vectors, and LLMs.
- Automated tests and CI.
- No fake functionality or fabricated metrics.

---

## 8. Suggested delivery plan

| Days | Milestone | Outcome |
|---|---|---|
| 1 | Decisions and architecture freeze | PRD/API/schema/provider gates reviewed |
| 2–4 | M1 Foundation | Frontend, FastAPI, database/migrations, CI, early deployment |
| 5–6 | M2 Authentication | Signup/login/logout and isolation tests |
| 7–8 | M3 PDF ingestion | Secure upload, extraction, durable jobs |
| 9–10 | M4 Indexing | Chunking, embeddings, Qdrant index |
| 11–12 | M5 Retrieval evaluation | Retrieval filters and measured baseline |
| 13–15 | M6 Chat | Multi-PDF chat, refusals, citations |
| 16–17 | M7 Management | Document and conversation management |
| 18–20 | M8 Quizzes | Generation, difficulty, scoring, review |
| 21–22 | M9 Hardening | Security, recovery, responsive and regression tests |
| 23–25 | M10 Release | Final evaluation, deployment, README, demo |

Testing is required during every milestone, not only during hardening. If time is short, cut optional visual polish before cutting security, core functionality, or tests.

---

## 9. Release checklist

- [ ] F1–F9 implemented and end-to-end flow works.
- [ ] Ownership/isolation tests pass for all resource types.
- [ ] Upload validation and deletion/retry behavior verified.
- [ ] RAG evaluation targets measured and reported honestly.
- [ ] Quiz scoring and source references verified.
- [ ] No secrets in Git or frontend bundle.
- [ ] Provider terms/privacy gate approved for the intended audience and documents.
- [ ] Production build and deployment smoke tests pass.
- [ ] Restore/reindex procedure rehearsed.
- [ ] README, architecture notes, setup instructions, and demo prepared.
- [ ] Resume metrics use measured results only.

---

## 10. Known risks

| Risk | Mitigation |
|---|---|
| RAG quality takes longer than expected | Build evaluation set early; test retrieval before full chat UI |
| Free services sleep, suspend, or change limits | Verify official terms; durable jobs; documented recovery |
| Small backend memory/CPU | One job at a time, subprocess limits, peak-memory tests |
| Provider terms unsuitable for student documents | Keep provider adapters; use synthetic/public test PDFs until approved |
| Vector index becomes unavailable/deleted | PostgreSQL remains source of truth; verify full reindex |
| Scope expands | Keep V2 features out of V1 |
| 25-day schedule is tight | Cut polish, not F1–F9, security, or tests |
