"""clean_anki_fsrs_baseline

Revision ID: 0001_clean_anki_fsrs
Revises:
Create Date: 2026-11-29 08:20:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0001_clean_anki_fsrs"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Cria o schema limpo consolidado (Google OAuth + Flashcards FSRS + Árvore RPG)."""
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("google_sub", sa.String(length=100), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("avatar_url", sa.String(length=1024), nullable=True),
        sa.Column("created_at", sa.Date(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email"),
        sa.UniqueConstraint("google_sub"),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.create_index("ix_users_google_sub", "users", ["google_sub"], unique=True)

    op.create_table(
        "decks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("new_cards_per_day", sa.Integer(), nullable=False, server_default="20"),
        sa.Column("max_reviews_per_day", sa.Integer(), nullable=False, server_default="200"),
        sa.Column("desired_retention", sa.Float(), nullable=False, server_default="0.9"),
        sa.Column("learning_steps", sa.String(length=50), nullable=False, server_default="1,10"),
        sa.Column("relearning_steps", sa.String(length=50), nullable=False, server_default="10"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["parent_id"], ["decks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner_id", "parent_id", "name", name="uq_deck_owner_parent_name"),
    )
    op.create_index("ix_decks_owner_id", "decks", ["owner_id"])
    op.create_index("ix_decks_parent_id", "decks", ["parent_id"])
    op.create_index("ix_decks_owner_parent", "decks", ["owner_id", "parent_id"])

    op.create_table(
        "flashcards",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("deck_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("front_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("back_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("front_media", sa.JSON(), nullable=False),
        sa.Column("back_media", sa.JSON(), nullable=False),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("autoplay_audio", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("is_suspended", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("state", sa.String(length=20), nullable=False, server_default="NEW"),
        sa.Column("stability", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("difficulty", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reps", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lapses", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("step_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["deck_id"], ["decks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_flashcards_deck_id", "flashcards", ["deck_id"])
    op.create_index("ix_flashcards_owner_id", "flashcards", ["owner_id"])
    op.create_index("ix_flashcards_state", "flashcards", ["state"])
    op.create_index("ix_flashcards_due_at", "flashcards", ["due_at"])
    op.create_index(
        "ix_flashcards_study_queue",
        "flashcards",
        ["owner_id", "deck_id", "is_suspended", "state", "due_at"],
    )

    op.create_table(
        "study_maps",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_public", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("parent_node_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_study_maps_owner_id", "study_maps", ["owner_id"])
    op.create_index("ix_study_maps_owner_public", "study_maps", ["owner_id", "is_public"])
    op.create_index("ix_study_maps_parent_node", "study_maps", ["parent_node_id"])

    op.create_table(
        "study_nodes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("map_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=150), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("theory_content", sa.Text(), nullable=False, server_default=""),
        sa.Column("pos_x", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("pos_y", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("icon", sa.String(length=50), nullable=False, server_default="brain"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["map_id"], ["study_maps.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_study_nodes_map", "study_nodes", ["map_id"])
    op.create_index("ix_study_nodes_map_id", "study_nodes", ["map_id"])
    if op.get_bind().dialect.name != "sqlite":
        op.create_foreign_key(
            "fk_study_maps_parent_node",
            "study_maps",
            "study_nodes",
            ["parent_node_id"],
            ["id"],
            ondelete="SET NULL",
        )

    op.create_table(
        "study_edges",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("map_id", sa.Uuid(), nullable=False),
        sa.Column("source_node_id", sa.Uuid(), nullable=False),
        sa.Column("target_node_id", sa.Uuid(), nullable=False),
        sa.Column("required_level", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["map_id"], ["study_maps.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_node_id"], ["study_nodes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["target_node_id"], ["study_nodes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("map_id", "source_node_id", "target_node_id", name="uq_study_edge"),
    )
    op.create_index("ix_study_edges_map", "study_edges", ["map_id"])
    op.create_index("ix_study_edges_source", "study_edges", ["source_node_id"])
    op.create_index("ix_study_edges_target", "study_edges", ["target_node_id"])

    op.create_table(
        "knowledge_sources",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("node_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("content_type", sa.String(length=50), nullable=False, server_default="TEXT"),
        sa.Column("char_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("raw_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.Date(), nullable=False),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["node_id"], ["study_nodes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_knowledge_sources_owner_id", "knowledge_sources", ["owner_id"])
    op.create_index("ix_knowledge_sources_node_id", "knowledge_sources", ["node_id"])
    op.create_index(
        "ix_knowledge_sources_node_created", "knowledge_sources", ["node_id", "created_at"]
    )

    op.create_table(
        "questions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("node_id", sa.Uuid(), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("expected_answer", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Date(), nullable=False),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["node_id"], ["study_nodes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_questions_owner_id", "questions", ["owner_id"])
    op.create_index("ix_questions_node_id", "questions", ["node_id"])
    op.create_index("ix_questions_node_created", "questions", ["node_id", "created_at"])

    op.create_table(
        "user_question_progress",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("question_id", sa.Uuid(), nullable=False),
        sa.Column("state", sa.String(length=20), nullable=False, server_default="NEW"),
        sa.Column("stability", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("difficulty", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reps", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lapses", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("step_index", sa.Integer(), nullable=False, server_default="0"),
        sa.ForeignKeyConstraint(["question_id"], ["questions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "question_id", name="uq_user_question_progress"),
    )
    op.create_index("ix_user_question_progress_user_id", "user_question_progress", ["user_id"])
    op.create_index(
        "ix_user_question_progress_question_id", "user_question_progress", ["question_id"]
    )
    op.create_index("ix_user_question_progress_due_at", "user_question_progress", ["due_at"])
    op.create_index("ix_user_question_due", "user_question_progress", ["user_id", "due_at"])

    op.create_table(
        "review_audit_logs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("item_type", sa.String(length=20), nullable=False),
        sa.Column("flashcard_id", sa.Uuid(), nullable=True),
        sa.Column("question_id", sa.Uuid(), nullable=True),
        sa.Column("deck_id", sa.Uuid(), nullable=True),
        sa.Column("map_id", sa.Uuid(), nullable=True),
        sa.Column("node_id", sa.Uuid(), nullable=True),
        sa.Column("historical_collection_name", sa.String(length=200), nullable=False),
        sa.Column("historical_topic_name", sa.String(length=200), nullable=False),
        sa.Column("review_date", sa.Date(), nullable=False),
        sa.Column("rating", sa.Integer(), nullable=False),
        sa.Column("state_before", sa.String(length=20), nullable=False),
        sa.Column("state_after", sa.String(length=20), nullable=False),
        sa.Column("stability_before", sa.Float(), nullable=False),
        sa.Column("stability_after", sa.Float(), nullable=False),
        sa.Column("difficulty_before", sa.Float(), nullable=False),
        sa.Column("difficulty_after", sa.Float(), nullable=False),
        sa.Column("due_before", sa.DateTime(timezone=True), nullable=False),
        sa.Column("due_after", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reps_before", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lapses_before", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("step_before", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("level_before", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("level_after", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "evaluation_mode", sa.String(length=50), nullable=False, server_default="ANKI_FSRS"
        ),
        sa.Column("student_answer", sa.Text(), nullable=True),
        sa.Column("is_undone", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("logged_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["deck_id"], ["decks.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["flashcard_id"], ["flashcards.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["map_id"], ["study_maps.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["node_id"], ["study_nodes.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["question_id"], ["questions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_review_audit_logs_user_id", "review_audit_logs", ["user_id"])
    op.create_index("ix_review_audit_logs_flashcard_id", "review_audit_logs", ["flashcard_id"])
    op.create_index("ix_review_audit_logs_question_id", "review_audit_logs", ["question_id"])
    op.create_index("ix_review_audit_logs_deck_id", "review_audit_logs", ["deck_id"])
    op.create_index("ix_review_audit_logs_map_id", "review_audit_logs", ["map_id"])
    op.create_index("ix_review_audit_logs_node_id", "review_audit_logs", ["node_id"])
    op.create_index("ix_review_audit_logs_review_date", "review_audit_logs", ["review_date"])
    op.create_index(
        "ix_review_audit_logs_user_date", "review_audit_logs", ["user_id", "review_date"]
    )
    op.create_index("ix_review_audit_logs_user_deck", "review_audit_logs", ["user_id", "deck_id"])
    op.create_index("ix_review_audit_logs_user_map", "review_audit_logs", ["user_id", "map_id"])
    op.create_index(
        "ix_review_audit_logs_pagination",
        "review_audit_logs",
        ["user_id", "is_undone", "review_date", "logged_at", "id"],
    )


def downgrade() -> None:
    """Remove todas as tabelas do schema limpo."""
    op.drop_table("review_audit_logs")
    op.drop_table("user_question_progress")
    op.drop_table("questions")
    op.drop_table("knowledge_sources")
    op.drop_table("study_edges")
    op.drop_table("study_nodes")
    op.drop_table("study_maps")
    op.drop_table("flashcards")
    op.drop_table("decks")
    op.drop_table("users")
