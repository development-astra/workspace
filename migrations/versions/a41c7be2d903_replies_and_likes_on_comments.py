"""Replies and likes on comments

A comment can answer another one, and people can like it. Existing comments
answer nothing and have no likes, which is what they are today.

Revision ID: a41c7be2d903
Revises: f09998d3ee5b
Create Date: 2026-12-31 10:05:00

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a41c7be2d903'
down_revision = 'f09998d3ee5b'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('comments', sa.Column('parent_id', sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        'fk_comments_parent_id_comments',
        'comments',
        'comments',
        ['parent_id'],
        ['id'],
        ondelete='CASCADE',
    )
    op.create_index('ix_comments_parent_id', 'comments', ['parent_id'])
    op.create_table(
        'comment_likes',
        sa.Column('comment_id', sa.BigInteger(), nullable=False),
        sa.Column('user_id', sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(['comment_id'], ['comments.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('comment_id', 'user_id'),
    )


def downgrade():
    op.drop_table('comment_likes')
    op.drop_index('ix_comments_parent_id', table_name='comments')
    op.drop_constraint('fk_comments_parent_id_comments', 'comments', type_='foreignkey')
    op.drop_column('comments', 'parent_id')
