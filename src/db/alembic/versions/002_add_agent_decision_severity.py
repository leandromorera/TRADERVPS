"""Add severity column to agent_decisions table (FR-005)

Revision ID: 002
Revises: 001
Create Date: 2026-06-09 10:00:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import VARCHAR

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add severity column to agent_decisions table."""
    op.add_column(
        "agent_decisions",
        sa.Column(
            "severity",
            sa.String(10),
            sa.CheckConstraint("severity IN ('info', 'warning', 'critical')"),
            server_default="info",
            nullable=False,
        ),
    )
    # Create index on severity for filtering
    op.create_index(
        "ix_agent_decisions_severity",
        "agent_decisions",
        ["severity"],
    )


def downgrade() -> None:
    """Remove severity column from agent_decisions table."""
    op.drop_index("ix_agent_decisions_severity", table_name="agent_decisions")
    op.drop_column("agent_decisions", "severity")
