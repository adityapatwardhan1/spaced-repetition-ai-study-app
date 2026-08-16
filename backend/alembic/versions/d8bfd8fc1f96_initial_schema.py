"""initial schema

Revision ID: d8bfd8fc1f96
Revises: 
Create Date: 2026-07-28 03:25:24.770086+00:00
"""
from collections.abc import Sequence

import pgvector.sqlalchemy
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'd8bfd8fc1f96'
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # halfvec columns below depend on this; pgcrypto backs gen_random_uuid() on
    # older servers (Postgres 13+ has it built in, but this keeps the migration portable).
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")

    op.create_table('jobs',
    sa.Column('kind', sa.String(length=32), nullable=False),
    sa.Column('payload', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('max_attempts', sa.Integer(), nullable=False),
    sa.Column('run_after', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('locked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_error', sa.Text(), nullable=True),
    sa.Column('progress', sa.Integer(), nullable=False),
    sa.Column('progress_total', sa.Integer(), nullable=False),
    sa.Column('progress_message', sa.String(length=300), nullable=True),
    sa.Column('prompt_tokens', sa.Integer(), nullable=False),
    sa.Column('completion_tokens', sa.Integer(), nullable=False),
    sa.Column('cost_usd', sa.Float(), nullable=False),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('user_id', sa.UUID(), server_default=sa.text("'00000000-0000-0000-0000-000000000001'::uuid"), nullable=False),
    sa.CheckConstraint("status IN ('pending','running','succeeded','failed')", name='ck_jobs_status'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_jobs_claim', 'jobs', ['status', 'run_after'], unique=False)
    op.create_index(op.f('ix_jobs_kind'), 'jobs', ['kind'], unique=False)
    op.create_index(op.f('ix_jobs_status'), 'jobs', ['status'], unique=False)
    op.create_index(op.f('ix_jobs_user_id'), 'jobs', ['user_id'], unique=False)
    op.create_table('study_sets',
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('archived_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('user_id', sa.UUID(), server_default=sa.text("'00000000-0000-0000-0000-000000000001'::uuid"), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_study_sets_user_id'), 'study_sets', ['user_id'], unique=False)
    op.create_table('concepts',
    sa.Column('study_set_id', sa.UUID(), nullable=False),
    sa.Column('name', sa.String(length=300), nullable=False),
    sa.Column('normalized_name', sa.String(length=300), nullable=False),
    sa.Column('aliases', postgresql.ARRAY(sa.Text()), server_default='{}', nullable=False),
    sa.Column('summary', sa.Text(), nullable=True),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('salience', sa.Float(), nullable=False),
    sa.Column('embedding', pgvector.sqlalchemy.halfvec.HALFVEC(dim=1536), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('user_id', sa.UUID(), server_default=sa.text("'00000000-0000-0000-0000-000000000001'::uuid"), nullable=False),
    sa.CheckConstraint("kind IN ('term','technique','theorem','process','other')", name='ck_concepts_kind'),
    sa.ForeignKeyConstraint(['study_set_id'], ['study_sets.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('study_set_id', 'normalized_name', name='uq_concepts_set_name')
    )
    op.create_index('ix_concepts_embedding_hnsw', 'concepts', ['embedding'], unique=False, postgresql_using='hnsw', postgresql_with={'m': 16, 'ef_construction': 64}, postgresql_ops={'embedding': 'halfvec_cosine_ops'})
    op.create_index(op.f('ix_concepts_is_active'), 'concepts', ['is_active'], unique=False)
    op.create_index(op.f('ix_concepts_normalized_name'), 'concepts', ['normalized_name'], unique=False)
    op.create_index(op.f('ix_concepts_study_set_id'), 'concepts', ['study_set_id'], unique=False)
    op.create_index(op.f('ix_concepts_user_id'), 'concepts', ['user_id'], unique=False)
    op.create_table('sessions',
    sa.Column('study_set_id', sa.UUID(), nullable=False),
    sa.Column('mode', sa.String(length=16), nullable=False),
    sa.Column('config', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('ended_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('score', sa.Float(), nullable=True),
    sa.Column('concept_ids', postgresql.ARRAY(sa.UUID()), server_default='{}', nullable=False),
    sa.Column('item_ids', postgresql.ARRAY(sa.UUID()), server_default='{}', nullable=False),
    sa.Column('cursor', sa.Integer(), nullable=False),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('user_id', sa.UUID(), server_default=sa.text("'00000000-0000-0000-0000-000000000001'::uuid"), nullable=False),
    sa.CheckConstraint("mode IN ('flashcards','quiz','match','learn')", name='ck_sessions_mode'),
    sa.ForeignKeyConstraint(['study_set_id'], ['study_sets.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_sessions_study_set_id'), 'sessions', ['study_set_id'], unique=False)
    op.create_index(op.f('ix_sessions_user_id'), 'sessions', ['user_id'], unique=False)
    op.create_table('sources',
    sa.Column('study_set_id', sa.UUID(), nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('original_filename', sa.String(length=512), nullable=False),
    sa.Column('mime_type', sa.String(length=128), nullable=False),
    sa.Column('byte_size', sa.BigInteger(), nullable=False),
    sa.Column('sha256', sa.String(length=64), nullable=False),
    sa.Column('storage_path', sa.String(length=1024), nullable=True),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('error_message', sa.Text(), nullable=True),
    sa.Column('warnings', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('page_count', sa.Integer(), nullable=True),
    sa.Column('char_count', sa.Integer(), nullable=False),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('user_id', sa.UUID(), server_default=sa.text("'00000000-0000-0000-0000-000000000001'::uuid"), nullable=False),
    sa.CheckConstraint("kind IN ('source','notes')", name='ck_sources_kind'),
    sa.CheckConstraint("status IN ('pending','parsing','embedding','extracting','ready','failed')", name='ck_sources_status'),
    sa.ForeignKeyConstraint(['study_set_id'], ['study_sets.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('study_set_id', 'sha256', name='uq_sources_set_sha256')
    )
    op.create_index(op.f('ix_sources_sha256'), 'sources', ['sha256'], unique=False)
    op.create_index(op.f('ix_sources_status'), 'sources', ['status'], unique=False)
    op.create_index(op.f('ix_sources_study_set_id'), 'sources', ['study_set_id'], unique=False)
    op.create_index(op.f('ix_sources_user_id'), 'sources', ['user_id'], unique=False)
    op.create_table('chunks',
    sa.Column('source_id', sa.UUID(), nullable=False),
    sa.Column('study_set_id', sa.UUID(), nullable=False),
    sa.Column('ordinal', sa.Integer(), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('token_count', sa.Integer(), nullable=False),
    sa.Column('metadata', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('embedding', pgvector.sqlalchemy.halfvec.HALFVEC(dim=1536), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('user_id', sa.UUID(), server_default=sa.text("'00000000-0000-0000-0000-000000000001'::uuid"), nullable=False),
    sa.ForeignKeyConstraint(['source_id'], ['sources.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['study_set_id'], ['study_sets.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('source_id', 'ordinal', name='uq_chunks_source_ordinal')
    )
    op.create_index('ix_chunks_embedding_hnsw', 'chunks', ['embedding'], unique=False, postgresql_using='hnsw', postgresql_with={'m': 16, 'ef_construction': 64}, postgresql_ops={'embedding': 'halfvec_cosine_ops'})
    op.create_index('ix_chunks_set_source', 'chunks', ['study_set_id', 'source_id'], unique=False)
    op.create_index(op.f('ix_chunks_source_id'), 'chunks', ['source_id'], unique=False)
    op.create_index(op.f('ix_chunks_study_set_id'), 'chunks', ['study_set_id'], unique=False)
    op.create_index(op.f('ix_chunks_user_id'), 'chunks', ['user_id'], unique=False)
    op.create_table('concept_state',
    sa.Column('concept_id', sa.UUID(), nullable=False),
    sa.Column('study_set_id', sa.UUID(), nullable=False),
    sa.Column('mastery_level', sa.SmallInteger(), nullable=False),
    sa.Column('last_tested_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('due_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('stability', sa.Float(), nullable=True),
    sa.Column('difficulty', sa.Float(), nullable=True),
    sa.Column('fsrs_state', sa.SmallInteger(), nullable=False),
    sa.Column('fsrs_step', sa.SmallInteger(), nullable=True),
    sa.Column('reps', sa.Integer(), nullable=False),
    sa.Column('lapses', sa.Integer(), nullable=False),
    sa.Column('last_review', sa.DateTime(timezone=True), nullable=True),
    sa.Column('total_attempts', sa.Integer(), nullable=False),
    sa.Column('correct_attempts', sa.Integer(), nullable=False),
    sa.Column('recent_accuracy', sa.Float(), nullable=False),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('user_id', sa.UUID(), server_default=sa.text("'00000000-0000-0000-0000-000000000001'::uuid"), nullable=False),
    sa.CheckConstraint('fsrs_state IN (1,2,3)', name='ck_state_fsrs_state'),
    sa.CheckConstraint('mastery_level BETWEEN 1 AND 10', name='ck_state_mastery_range'),
    sa.ForeignKeyConstraint(['concept_id'], ['concepts.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['study_set_id'], ['study_sets.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('concept_id', name='uq_concept_state_concept')
    )
    op.create_index(op.f('ix_concept_state_concept_id'), 'concept_state', ['concept_id'], unique=False)
    op.create_index('ix_concept_state_due', 'concept_state', ['study_set_id', 'due_at'], unique=False)
    op.create_index(op.f('ix_concept_state_due_at'), 'concept_state', ['due_at'], unique=False)
    op.create_index(op.f('ix_concept_state_mastery_level'), 'concept_state', ['mastery_level'], unique=False)
    op.create_index(op.f('ix_concept_state_study_set_id'), 'concept_state', ['study_set_id'], unique=False)
    op.create_index(op.f('ix_concept_state_user_id'), 'concept_state', ['user_id'], unique=False)
    op.create_table('items',
    sa.Column('study_set_id', sa.UUID(), nullable=False),
    sa.Column('concept_id', sa.UUID(), nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('payload', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('answer', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('difficulty', sa.SmallInteger(), nullable=False),
    sa.Column('grounding_chunk_ids', postgresql.ARRAY(sa.UUID()), server_default='{}', nullable=False),
    sa.Column('content_hash', sa.String(length=64), nullable=False),
    sa.Column('embedding', pgvector.sqlalchemy.halfvec.HALFVEC(dim=1536), nullable=True),
    sa.Column('times_shown', sa.Integer(), nullable=False),
    sa.Column('last_shown_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('retired_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('user_id', sa.UUID(), server_default=sa.text("'00000000-0000-0000-0000-000000000001'::uuid"), nullable=False),
    sa.CheckConstraint("kind IN ('flashcard','mcq','fill_blank','conceptual','match_pair')", name='ck_items_kind'),
    sa.CheckConstraint('difficulty BETWEEN 1 AND 5', name='ck_items_difficulty'),
    sa.ForeignKeyConstraint(['concept_id'], ['concepts.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['study_set_id'], ['study_sets.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('study_set_id', 'content_hash', name='uq_items_set_hash')
    )
    op.create_index(op.f('ix_items_concept_id'), 'items', ['concept_id'], unique=False)
    op.create_index('ix_items_concept_kind', 'items', ['concept_id', 'kind'], unique=False)
    op.create_index(op.f('ix_items_content_hash'), 'items', ['content_hash'], unique=False)
    op.create_index('ix_items_embedding_hnsw', 'items', ['embedding'], unique=False, postgresql_using='hnsw', postgresql_with={'m': 16, 'ef_construction': 64}, postgresql_ops={'embedding': 'halfvec_cosine_ops'})
    op.create_index(op.f('ix_items_study_set_id'), 'items', ['study_set_id'], unique=False)
    op.create_index(op.f('ix_items_user_id'), 'items', ['user_id'], unique=False)
    op.create_table('review_logs',
    sa.Column('concept_id', sa.UUID(), nullable=False),
    sa.Column('rating', sa.SmallInteger(), nullable=False),
    sa.Column('review_datetime', sa.DateTime(timezone=True), nullable=False),
    sa.Column('review_duration', sa.Integer(), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('user_id', sa.UUID(), server_default=sa.text("'00000000-0000-0000-0000-000000000001'::uuid"), nullable=False),
    sa.CheckConstraint('rating BETWEEN 1 AND 4', name='ck_review_logs_rating'),
    sa.ForeignKeyConstraint(['concept_id'], ['concepts.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_review_logs_concept_id'), 'review_logs', ['concept_id'], unique=False)
    op.create_index('ix_review_logs_concept_time', 'review_logs', ['concept_id', 'review_datetime'], unique=False)
    op.create_index(op.f('ix_review_logs_user_id'), 'review_logs', ['user_id'], unique=False)
    op.create_table('attempts',
    sa.Column('session_id', sa.UUID(), nullable=False),
    sa.Column('item_id', sa.UUID(), nullable=True),
    sa.Column('concept_id', sa.UUID(), nullable=False),
    sa.Column('user_response', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('score', sa.Float(), nullable=False),
    sa.Column('is_correct', sa.Boolean(), nullable=False),
    sa.Column('grader', sa.String(length=16), nullable=False),
    sa.Column('judge_rationale', sa.Text(), nullable=True),
    sa.Column('judge_missing_points', postgresql.ARRAY(sa.Text()), server_default='{}', nullable=False),
    sa.Column('fsrs_rating', sa.SmallInteger(), nullable=False),
    sa.Column('latency_ms', sa.Integer(), nullable=True),
    sa.Column('was_overridden', sa.Boolean(), nullable=False),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('user_id', sa.UUID(), server_default=sa.text("'00000000-0000-0000-0000-000000000001'::uuid"), nullable=False),
    sa.CheckConstraint("grader IN ('exact','fuzzy','llm','self_rated','override')", name='ck_attempts_grader'),
    sa.CheckConstraint('fsrs_rating BETWEEN 1 AND 4', name='ck_attempts_rating'),
    sa.CheckConstraint('score >= 0 AND score <= 1', name='ck_attempts_score'),
    sa.ForeignKeyConstraint(['concept_id'], ['concepts.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['item_id'], ['items.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['session_id'], ['sessions.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_attempts_concept_id'), 'attempts', ['concept_id'], unique=False)
    op.create_index('ix_attempts_concept_time', 'attempts', ['concept_id', 'created_at'], unique=False)
    op.create_index(op.f('ix_attempts_item_id'), 'attempts', ['item_id'], unique=False)
    op.create_index(op.f('ix_attempts_session_id'), 'attempts', ['session_id'], unique=False)
    op.create_index(op.f('ix_attempts_user_id'), 'attempts', ['user_id'], unique=False)
    op.create_table('concept_evidence',
    sa.Column('concept_id', sa.UUID(), nullable=False),
    sa.Column('chunk_id', sa.UUID(), nullable=False),
    sa.Column('weight', sa.Float(), nullable=False),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('user_id', sa.UUID(), server_default=sa.text("'00000000-0000-0000-0000-000000000001'::uuid"), nullable=False),
    sa.ForeignKeyConstraint(['chunk_id'], ['chunks.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['concept_id'], ['concepts.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('concept_id', 'chunk_id', name='uq_evidence_concept_chunk')
    )
    op.create_index(op.f('ix_concept_evidence_chunk_id'), 'concept_evidence', ['chunk_id'], unique=False)
    op.create_index(op.f('ix_concept_evidence_concept_id'), 'concept_evidence', ['concept_id'], unique=False)
    op.create_index(op.f('ix_concept_evidence_user_id'), 'concept_evidence', ['user_id'], unique=False)
    # ### end Alembic commands ###


def downgrade() -> None:
    # ### commands auto generated by Alembic - please adjust! ###
    op.drop_index(op.f('ix_concept_evidence_user_id'), table_name='concept_evidence')
    op.drop_index(op.f('ix_concept_evidence_concept_id'), table_name='concept_evidence')
    op.drop_index(op.f('ix_concept_evidence_chunk_id'), table_name='concept_evidence')
    op.drop_table('concept_evidence')
    op.drop_index(op.f('ix_attempts_user_id'), table_name='attempts')
    op.drop_index(op.f('ix_attempts_session_id'), table_name='attempts')
    op.drop_index(op.f('ix_attempts_item_id'), table_name='attempts')
    op.drop_index('ix_attempts_concept_time', table_name='attempts')
    op.drop_index(op.f('ix_attempts_concept_id'), table_name='attempts')
    op.drop_table('attempts')
    op.drop_index(op.f('ix_review_logs_user_id'), table_name='review_logs')
    op.drop_index('ix_review_logs_concept_time', table_name='review_logs')
    op.drop_index(op.f('ix_review_logs_concept_id'), table_name='review_logs')
    op.drop_table('review_logs')
    op.drop_index(op.f('ix_items_user_id'), table_name='items')
    op.drop_index(op.f('ix_items_study_set_id'), table_name='items')
    op.drop_index('ix_items_embedding_hnsw', table_name='items', postgresql_using='hnsw', postgresql_with={'m': 16, 'ef_construction': 64}, postgresql_ops={'embedding': 'halfvec_cosine_ops'})
    op.drop_index(op.f('ix_items_content_hash'), table_name='items')
    op.drop_index('ix_items_concept_kind', table_name='items')
    op.drop_index(op.f('ix_items_concept_id'), table_name='items')
    op.drop_table('items')
    op.drop_index(op.f('ix_concept_state_user_id'), table_name='concept_state')
    op.drop_index(op.f('ix_concept_state_study_set_id'), table_name='concept_state')
    op.drop_index(op.f('ix_concept_state_mastery_level'), table_name='concept_state')
    op.drop_index(op.f('ix_concept_state_due_at'), table_name='concept_state')
    op.drop_index('ix_concept_state_due', table_name='concept_state')
    op.drop_index(op.f('ix_concept_state_concept_id'), table_name='concept_state')
    op.drop_table('concept_state')
    op.drop_index(op.f('ix_chunks_user_id'), table_name='chunks')
    op.drop_index(op.f('ix_chunks_study_set_id'), table_name='chunks')
    op.drop_index(op.f('ix_chunks_source_id'), table_name='chunks')
    op.drop_index('ix_chunks_set_source', table_name='chunks')
    op.drop_index('ix_chunks_embedding_hnsw', table_name='chunks', postgresql_using='hnsw', postgresql_with={'m': 16, 'ef_construction': 64}, postgresql_ops={'embedding': 'halfvec_cosine_ops'})
    op.drop_table('chunks')
    op.drop_index(op.f('ix_sources_user_id'), table_name='sources')
    op.drop_index(op.f('ix_sources_study_set_id'), table_name='sources')
    op.drop_index(op.f('ix_sources_status'), table_name='sources')
    op.drop_index(op.f('ix_sources_sha256'), table_name='sources')
    op.drop_table('sources')
    op.drop_index(op.f('ix_sessions_user_id'), table_name='sessions')
    op.drop_index(op.f('ix_sessions_study_set_id'), table_name='sessions')
    op.drop_table('sessions')
    op.drop_index(op.f('ix_concepts_user_id'), table_name='concepts')
    op.drop_index(op.f('ix_concepts_study_set_id'), table_name='concepts')
    op.drop_index(op.f('ix_concepts_normalized_name'), table_name='concepts')
    op.drop_index(op.f('ix_concepts_is_active'), table_name='concepts')
    op.drop_index('ix_concepts_embedding_hnsw', table_name='concepts', postgresql_using='hnsw', postgresql_with={'m': 16, 'ef_construction': 64}, postgresql_ops={'embedding': 'halfvec_cosine_ops'})
    op.drop_table('concepts')
    op.drop_index(op.f('ix_study_sets_user_id'), table_name='study_sets')
    op.drop_table('study_sets')
    op.drop_index(op.f('ix_jobs_user_id'), table_name='jobs')
    op.drop_index(op.f('ix_jobs_status'), table_name='jobs')
    op.drop_index(op.f('ix_jobs_kind'), table_name='jobs')
    op.drop_index('ix_jobs_claim', table_name='jobs')
    op.drop_table('jobs')
    # ### end Alembic commands ###
