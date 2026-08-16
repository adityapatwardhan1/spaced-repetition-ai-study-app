# Spaced-Repetition Study App

A personal study app that turns uploaded course material and notes into flashcards, quizzes,
matching games, and an LLM-graded learn mode - then schedules what you review with
[FSRS 6](https://github.com/open-spaced-repetition/py-fsrs) on a per-concept basis.

See [SPEC.md](SPEC.md) for the full design.

## What it does

1. You upload sources (`.pdf`, `.docx`, `.odt`, `.txt`, `.md`, `.rtf`, `.doc`) or paste text into a
   **study set**, marking each as either reference material or your own notes.
2. Ingestion parses, chunks, and embeds everything into Postgres with `pgvector`.
3. An extraction pass pulls out the discrete **concepts** the material covers ("SVM",
   "decision tree", ...), deduplicating across sources so the same idea from your notes and
   the textbook is one concept with one schedule.
4. Study modes generate questions on demand, grounded in retrieved source text.
5. Every answer feeds FSRS, which updates a 1-10 mastery score and a due date per concept.
   Concepts you know well come back less and less often.

## Quick start

```bash
cp .env.example .env
export OPENROUTER_API_KEY='sk-or-...'   # required; one key covers chat and embeddings
# Or put OPENROUTER_API_KEY=... in .env instead of exporting it.

docker compose up --build
```

Then open http://localhost:5173. The API is at http://localhost:8000 with interactive docs at
http://localhost:8000/docs.

## Running without Docker

The database is the only piece that really wants a container. Export the API key in every shell
that runs the API or worker (or put it in `.env`):

```bash
export OPENROUTER_API_KEY='sk-or-...'

docker compose up -d db

cd backend
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload          # API on :8000
uv run python -m app.jobs.worker              # worker, in a second shell

cd ../frontend
npm install
npm run dev                                   # UI on :5173
```

## Configuration

See [.env.example](.env.example) for the annotated list. The only required value is
`OPENROUTER_API_KEY`, which you can set with `export OPENROUTER_API_KEY=...` in your shell or
in `.env`.

Models are configurable and validated on startup against OpenRouter's list of models that
support strict structured outputs. If a configured model is not on that list the API logs a
loud warning rather than failing at generation time.

`EMBEDDING_DIMENSIONS` must match the `halfvec(N)` column type in the schema. Changing it
means writing a migration.

## Tests

```bash
cd backend && uv run pytest
cd frontend && npm test
```

The frontend suite includes a theme-contract test that fails the build if any theme omits a
token, drops below WCAG AA contrast, or introduces brown body text.

## Notes on the stack

- Postgres does triple duty: relational store, vector index, and job queue. No Redis.
- Vectors are `halfvec` with HNSW indexes; retrieval sets `hnsw.iterative_scan = 'relaxed_order'`
  because nearly every query filters by study set, which plain HNSW handles poorly.
- Node 20.18 is supported; Vite is pinned to 6.x since Vite 7 requires Node 20.19+.
