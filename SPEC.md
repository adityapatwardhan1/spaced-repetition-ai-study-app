# Personal Spaced-Repetition Study App - Specification

## 1. Goals and scope

Single-user (but multi-user-shaped) study app. Upload course material and personal notes into study sets, automatically extract the discrete concepts the material covers, then generate flashcards, quizzes, matching games, and an LLM-graded learn mode on demand. Every concept carries a 1-10 mastery score and an FSRS schedule so concepts you know well resurface less often.

Explicit non-goals: authentication, multi-tenant billing, mobile apps, OCR for scanned PDFs (deferred), collaborative study sets.

Scalability posture: no auth theater, but every table carries a `user_id` defaulting to a singleton local user, and all heavy work runs through a durable job queue rather than request handlers. Adding real auth later is a middleware change, not a schema migration.

## 2. Stack decisions

- Backend: Python 3.11+, FastAPI, SQLAlchemy 2.0 + Alembic, Pydantic v2, managed with `uv`. Chosen because PDF/DOCX/ODT parsing and the official FSRS implementation are both far stronger in Python.
- Database: PostgreSQL 17 with the `pgvector` extension, via the `pgvector/pgvector:pg17` image. One datastore for relational data, vectors, and the job queue - no Redis, no separate vector DB.
- Frontend: React 18 + TypeScript + Vite, TanStack Query for server state, React Router, Tailwind CSS v4 driven entirely by CSS custom properties so themes swap at runtime.
- AI: OpenRouter for everything, one API key. `POST /api/v1/chat/completions` for generation and grading, `POST /api/v1/embeddings` for vectors. Accessed through the `openai` Python SDK pointed at `https://openrouter.ai/api/v1`.
- Local orchestration: `docker compose` with four services (`db`, `api`, `worker`, `web`).

## 3. Architecture

```mermaid
flowchart TD
    Upload[Upload file or pasted text] --> Store[Blob store on disk + sha256 dedupe]
    Store --> Job[(jobs table)]
    Job --> Worker[Worker process]
    Worker --> Parse[Parse to normalized text]
    Parse --> Chunk[Structure-aware chunking]
    Chunk --> Embed[OpenRouter /embeddings]
    Embed --> Vec[(chunks.embedding halfvec)]
    Chunk --> Extract[Concept extraction, map-reduce]
    Extract --> Dedupe[Embedding + LLM merge]
    Dedupe --> Concepts[(concepts + concept_state)]
    Concepts --> Sched[FSRS 6 scheduler]
    Sched --> Select[Session concept selection]
    Select --> Retrieve[RAG retrieval per concept]
    Retrieve --> Gen[Item generation, strict JSON schema]
    Gen --> Bank[(items bank)]
    Bank --> Play[Flashcards / Quiz / Match / Learn]
    Play --> Grade[Deterministic or LLM judge]
    Grade --> Attempts[(attempts + review_logs)]
    Attempts --> Sched
```

## 4. Data model

All tables have `id uuid pk default gen_random_uuid()`, `created_at`, `updated_at`, and `user_id uuid not null default` the singleton user.

- `study_sets` - `name`, `description`, `archived_at`.
- `sources` - `study_set_id`, `kind` (`source` | `notes`), `original_filename`, `mime_type`, `byte_size`, `sha256` (unique per study set, for re-upload dedupe), `storage_path`, `status` (`pending` | `parsing` | `embedding` | `extracting` | `ready` | `failed`), `error_message`, `warnings`, `page_count`, `char_count`.
- `chunks` - `source_id`, `study_set_id`, `ordinal`, `text`, `token_count`, `metadata jsonb` (page number, heading path, section title), `embedding halfvec(1536)`.
- `concepts` - `study_set_id`, `name`, `normalized_name` (unique per set), `aliases text[]`, `summary`, `kind` (`term` | `technique` | `theorem` | `process` | `other`), `salience real`, `embedding halfvec(1536)` for dedupe and semantic lookup, `is_active bool`.
- `concept_evidence` - `concept_id`, `chunk_id`, `weight real`. Grounds every concept in real text.
- `concept_state` - one row per concept:
  - `concept_id` (unique), `mastery_level smallint` (1-10), `last_tested_at timestamptz`, `due_at timestamptz`
  - FSRS card fields persisted flat: `stability double precision`, `difficulty double precision`, `fsrs_state smallint`, `fsrs_step smallint`, `reps int`, `lapses int`, `last_review timestamptz`
  - Rolling stats: `total_attempts`, `correct_attempts`, `recent_accuracy real`
- `review_logs` - serialized FSRS `ReviewLog` (`rating`, `review_datetime`, `review_duration`), retained so `Scheduler.reschedule_card` can replay history if FSRS parameters are ever retuned.
- `items` - the generated content bank. `study_set_id`, `concept_id`, `kind` (`flashcard` | `mcq` | `fill_blank` | `conceptual` | `match_pair`), `payload jsonb`, `answer jsonb`, `difficulty smallint` (1-5), `grounding_chunk_ids uuid[]`, `content_hash` (dedupe), `embedding halfvec(1536)` (near-duplicate detection), `times_shown`, `last_shown_at`, `retired_at`.
- `sessions` - `study_set_id`, `mode` (`flashcards` | `quiz` | `match` | `learn`), `config jsonb`, `started_at`, `ended_at`, `score real`, `concept_ids uuid[]`, `item_ids uuid[]`, `cursor`.
- `attempts` - `session_id`, `item_id`, `concept_id`, `user_response jsonb`, `score real` (0.0-1.0), `is_correct bool`, `grader` (`exact` | `fuzzy` | `llm` | `self_rated` | `override`), `judge_rationale`, `judge_missing_points text[]`, `fsrs_rating smallint` (1-4), `latency_ms`, `was_overridden`.
- `jobs` - durable queue: `kind`, `payload jsonb`, `status`, `attempts`, `run_after`, `locked_at`, `last_error`, progress and token-usage counters. Workers poll with `SELECT ... FOR UPDATE SKIP LOCKED`.

Vector indexing follows current pgvector guidance - `halfvec` for half the storage with negligible recall loss, HNSW because it needs no training step and handles incremental writes:

```sql
CREATE INDEX ON chunks USING hnsw (embedding halfvec_cosine_ops)
  WITH (m = 16, ef_construction = 64);
-- session-level: SET hnsw.ef_search = 100;
-- SET hnsw.iterative_scan = 'relaxed_order';  -- keeps recall sane under WHERE filters
```

The iterative-scan setting matters here because nearly every retrieval is filtered by `study_set_id`, which is exactly the overfiltering case plain HNSW handles badly.

## 5. Ingestion

Accepted inputs: `.txt`, `.md`, `.pdf`, `.docx`, `.odt` (plus `.odp`/`.ods`), `.rtf`, `.doc`, and direct pasted text. Parser dispatch by detected MIME type:

- `.pdf` - `pypdf`, falling back to `pdfplumber` when text extraction is sparse; a page yielding almost no characters is flagged as likely-scanned and surfaced as a warning rather than silently producing an empty source.
- `.docx` - `python-docx`, preserving heading levels.
- `.odt`/`.odp`/`.ods` - `odfpy`.
- `.doc`/`.rtf` - `soffice --headless --convert-to docx` then the docx path (`.rtf` also has a pure-Python `striprtf` fallback).
- `.txt`/`.md` - direct read, markdown headings retained as structure.

Chunking is structure-aware: split on heading boundaries first, then pack into ~800-token chunks with ~15% overlap, never splitting mid-sentence. Heading path is stored in `metadata` so retrieved context can be cited back to the user.

Embeddings are batched (up to 96 inputs per request) against `openai/text-embedding-3-small` with `dimensions: 1536`. The dimension is pinned in one config constant since it must match the column type everywhere.

Notes (`kind = 'notes'`) are ingested identically but carry a weight boost during retrieval and concept salience scoring - your own notes are a stronger signal about what matters than a 400-page textbook.

## 6. Concept extraction

Map-reduce over the source:

1. Map: for each chunk, one LLM call with a strict JSON schema returning candidate concepts (`name`, `kind`, `one_line_summary`, `salience` 0-1).
2. Reduce: cluster candidates by embedding cosine similarity (threshold ~0.88) plus normalized-name match, then one LLM merge pass per cluster to pick a canonical name, fold the rest into `aliases`, and write a consolidated summary.
3. Cross-source merge: when a source is added to an existing study set, new candidates are matched against existing `concepts.embedding` before any new row is created, so "SVM" from lecture notes and "Support Vector Machine" from the textbook become one concept with shared history rather than two schedules.
4. Every surviving concept gets `concept_evidence` rows and a fresh `concept_state` row initialized as a new FSRS card with `mastery_level = 1`.

Concepts are editable: rename, merge two concepts (histories combine, FSRS state takes the weaker of the two), or deactivate ones you do not care about.

## 7. Content generation

All generation uses OpenRouter structured outputs - `response_format: { type: "json_schema", json_schema: { name, strict: true, schema } }` with `provider: { require_parameters: true }` so requests only route to providers that actually enforce the schema rather than silently degrading to loose JSON mode.

Generation is grounded: for a target concept, retrieve top-k chunks (k~6) by hybrid search - vector similarity against the concept embedding, unioned with `concept_evidence` chunks, notes weighted up - and require the model to write items answerable purely from that context. `grounding_chunk_ids` is stored on every item so any question can be traced to its source text.

Items are cached in the bank and reused. Before insert, a candidate is dropped if its `content_hash` matches or its embedding cosine-similarity against existing items for that concept exceeds 0.93. When a concept's unseen-item pool runs low, more are generated in the background.

Per mode:

- Flashcards - front/back pairs, plus an optional cloze variant. Self-rated Again/Hard/Good/Easy, mapped straight onto FSRS ratings.
- Quiz - exactly 20 questions by default, mixed: 8 multiple choice (4 options, exactly one correct, distractors must be plausible and drawn from sibling concepts), 6 fill-in-the-blank (single blank, short canonical answer plus an `accepted_answers` list), 6 conceptual short answer (with a rubric of 2-4 key points). Composition is configurable. Questions spread across 8-12 concepts, capped at 3 per concept.
- Matching game - 6-10 term/definition pairs per round, definitions shortened to one line, distractor pairs pulled from related concepts in the same set to make it non-trivial.
- Learn mode - adaptive loop over one concept at a time: prompt for a definition or fill a blank, grade with the LLM judge, and either advance, re-ask with a hint, or show the answer and requeue. A concept exits the loop after two consecutive scores above 0.8.

## 8. Grading

- MCQ - exact option match, no LLM.
- Fill-in-blank - normalize (lowercase, strip punctuation and articles), then exact match against `accepted_answers`, then fuzzy match at ratio >= 0.9. Only if both fail does it escalate to the LLM judge, so the common case costs nothing.
- Conceptual and learn mode - LLM-as-a-judge with a strict JSON schema returning `score` (0.0-1.0), `verdict`, `rationale`, `missing_points[]`, and `factually_incorrect_claims[]`. The judge receives the question, the rubric key points, the grounding text, and the user's answer - and is instructed to grade against the rubric and grounding only, never its own world knowledge, so it cannot penalize a correct answer for disagreeing with the model's priors.
- The judge runs on a separate configurable model from generation, defaulting to a stronger one, since grading quality drives the entire scheduling signal.
- Every judged answer shows its rationale and missing points in the UI, and offers an "I think this grade is wrong" override that records a correction and applies the user's rating instead.

## 9. Mastery and scheduling

FSRS 6 via the `fsrs` package (v6.3.x): `Scheduler`, `Card`, `Rating`, `ReviewLog`. Cards are stored as flat columns and rehydrated per review; `Scheduler.get_card_retrievability(card)` gives current recall probability. Scheduler config lives in one place (`desired_retention = 0.9`, `maximum_interval = 365` for study purposes rather than the 36500 default, fuzzing on).

Score to FSRS rating mapping:

- `score < 0.5` -> `Rating.Again` (1)
- `0.5 <= score < 0.75` -> `Rating.Hard` (2)
- `0.75 <= score < 0.95` -> `Rating.Good` (3)
- `score >= 0.95` and answered quickly -> `Rating.Easy` (4)

`mastery_level` (1-10) is derived and stored after every review, giving a readable number on top of FSRS's internal state:

```
stability_component = min(1.0, log1p(stability_days) / log1p(180))
raw = 0.7 * stability_component + 0.3 * recent_accuracy   # last 5 attempts
mastery = clamp(1, 10, round(1 + 9 * raw))
# concepts still in Learning/Relearning are capped at 4
```

Session concept selection, in priority order: concepts with `due_at <= now` sorted by ascending retrievability (most-forgotten first), then never-tested concepts by descending salience, then lowest mastery. This is what makes well-known concepts appear increasingly rarely - FSRS stretches their intervals, so they simply stop being due.

## 10. API surface

- `POST /api/study-sets`, `GET /api/study-sets`, `GET|PATCH|DELETE /api/study-sets/{id}`
- `POST /api/study-sets/{id}/sources` (multipart, `kind`), `POST /api/study-sets/{id}/sources/text`
- `GET /api/sources/{id}`, `DELETE /api/sources/{id}`
- `GET /api/study-sets/{id}/concepts` - returns concept, mastery level, last tested, due date, retrievability
- `PATCH /api/concepts/{id}`, `POST /api/concepts/merge`
- `POST /api/study-sets/{id}/sessions` - `{ mode, size, concept_ids?, include_notes }`
- `GET /api/sessions/{id}/next`, `POST /api/sessions/{id}/attempts`, `POST /api/sessions/{id}/finish`
- `GET /api/study-sets/{id}/stats` - mastery histogram, due-forecast calendar, weakest concepts
- `GET /api/jobs/{id}` - ingestion progress for the upload UI
- `GET /api/themes`

## 11. Frontend and theming

Screens: study set list, study set detail (sources, concept table with mastery/last-tested/due columns, stats), upload with live job progress, and one player screen per mode with a results summary.

Theming is pure CSS custom properties on `:root`, swapped by a `data-theme` attribute - no rebuild, no flash. A shared token contract every theme must fill: `--bg`, `--bg-elevated`, `--bg-inset`, `--fg`, `--fg-muted`, `--fg-subtle`, `--border`, `--accent`, `--accent-fg`, `--success`, `--warning`, `--danger`, `--info`, plus syntax-ish accents for code in answers.

IDE-inspired schemes, tagged by mood so you can pick by feel (`calm`, `focus`, `high-contrast`, `vivid`, `soft`):

- Dark: Tokyo Night, One Dark Pro, Dracula, Nord, Catppuccin Mocha, GitHub Dark, Night Owl, Synthwave '84
- Light: GitHub Light, Catppuccin Latte, One Light, Rose Pine Dawn, Tokyo Night Light

Deliberately excluded for brown/amber text: Gruvbox, both Solarized variants, Zenburn, and classic Monokai. Beyond excluding them by hand, a unit test enforces the rule across the whole registry - each theme's text tokens are converted to OKLCH and rejected if hue falls in the amber-brown band (roughly 50-95 degrees) with chroma above 0.04 and lightness below 0.75. Pale gold accents pass; brown body text cannot get merged. The same test asserts WCAG AA contrast (>= 4.5:1) for every foreground/background pair.

Theme preference persists to `localStorage`, defaults to the OS `prefers-color-scheme`, and offers an optional "surprise me daily" rotation within your chosen mood tag.

## 12. Configuration

`.env` (with `.env.example` committed):

- `OPENROUTER_API_KEY`
- `OPENROUTER_MODEL_GENERATION`, `OPENROUTER_MODEL_JUDGE`, `OPENROUTER_MODEL_EXTRACTION` - all overridable; the app validates at startup that the configured models appear in `GET /api/v1/models?supported_parameters=structured_outputs` and warns loudly if not
- `OPENROUTER_MODEL_EMBEDDING=openai/text-embedding-3-small`, `EMBEDDING_DIMENSIONS=1536`
- `DATABASE_URL`, `STORAGE_DIR`, `MAX_UPLOAD_MB`
- `FSRS_DESIRED_RETENTION=0.9`, `FSRS_MAXIMUM_INTERVAL=365`

Cost control: token usage per job is recorded, generation is cached in the item bank rather than regenerated per session, and deterministic grading short-circuits the judge wherever possible.

## 13. Repo layout

```
docker-compose.yml
SPEC.md
README.md
backend/
  pyproject.toml            # uv
  alembic/
  app/
    main.py  config.py  db.py  models/  schemas/  api/
    ingest/     # parsers, chunker, embedder
    concepts/   # extraction, dedupe, merge
    generate/   # per-mode item generation + json schemas
    grading/    # exact, fuzzy, llm judge
    scheduling/ # fsrs wrapper, mastery, selection
    llm/        # openrouter client, retries, usage accounting
    jobs/       # queue + worker entrypoint
  tests/
frontend/
  src/{routes,components,modes,themes,lib}/
```

## 14. Testing

`pytest` for the backend with golden-file tests per parser format, unit tests for chunking boundaries and concept dedupe, and FSRS mapping tests asserting that interval growth is monotonic in mastery. LLM calls are mocked in unit tests; a small held-out set of graded answers acts as a regression check on judge accuracy. Frontend gets Vitest for the theme-contract and contrast tests plus a smoke test per mode.
