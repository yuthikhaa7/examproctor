"""week6_features

Revision ID: 006_week6_features
Revises: 005_week5_integrity_grading_governance
Create Date: 2026-12-16 00:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '006_week6_features'
down_revision: Union[str, None] = '005_week5_integrity_grading_governance'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == "postgresql"

    # 1. question_bank: review_status & source_metadata
    op.add_column('question_bank', sa.Column('review_status', sa.String(length=30), nullable=False, server_default='approved'))
    op.add_column('question_bank', sa.Column('source_metadata', sa.JSON(), nullable=True))
    op.create_index(op.f('ix_question_bank_review_status'), 'question_bank', ['review_status'], unique=False)

    # 2. exams: max_attempts, reattempt_scoring_policy, blueprint_rules
    op.add_column('exams', sa.Column('max_attempts', sa.Integer(), nullable=False, server_default='1'))
    op.add_column('exams', sa.Column('reattempt_scoring_policy', sa.String(length=40), nullable=False, server_default='latest_reattempt_replaces'))
    op.add_column('exams', sa.Column('blueprint_rules', sa.JSON(), nullable=True))

    # 3. exam_sessions: attempt_number, grace_adjustments_used, proctor_notice, proctor_notice_at & constraint update
    op.add_column('exam_sessions', sa.Column('attempt_number', sa.Integer(), nullable=False, server_default='1'))
    op.add_column('exam_sessions', sa.Column('grace_adjustments_used', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('exam_sessions', sa.Column('proctor_notice', sa.Text(), nullable=True))
    op.add_column('exam_sessions', sa.Column('proctor_notice_at', sa.DateTime(timezone=True), nullable=True))

    if is_postgres:
        op.execute(sa.text("ALTER TABLE exam_sessions DROP CONSTRAINT IF EXISTS uq_exam_student_session"))
        op.create_unique_constraint('uq_exam_student_attempt', 'exam_sessions', ['exam_id', 'student_id', 'attempt_number'])
    else:
        with op.batch_alter_table('exam_sessions') as batch_op:
            try:
                batch_op.drop_constraint('uq_exam_student_session', type_='unique')
            except Exception:
                pass
            batch_op.create_unique_constraint('uq_exam_student_attempt', ['exam_id', 'student_id', 'attempt_number'])

    # 4. reattempt_requests
    op.create_table(
        'reattempt_requests',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('exam_id', sa.Integer(), nullable=False),
        sa.Column('session_id', sa.Integer(), nullable=False),
        sa.Column('student_id', sa.Integer(), nullable=False),
        sa.Column('reason_code', sa.String(length=64), nullable=False),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('status', sa.String(length=30), nullable=False, server_default='pending'),
        sa.Column('decision_notes', sa.Text(), nullable=True),
        sa.Column('custom_window_start', sa.DateTime(timezone=True), nullable=True),
        sa.Column('custom_window_end', sa.DateTime(timezone=True), nullable=True),
        sa.Column('force_fresh_randomization', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('reset_warning_counter', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('decided_by', sa.Integer(), nullable=True),
        sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('consumed_session_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['exam_id'], ['exams.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['session_id'], ['exam_sessions.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['student_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['decided_by'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['consumed_session_id'], ['exam_sessions.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_reattempt_requests_id'), 'reattempt_requests', ['id'], unique=False)
    op.create_index(op.f('ix_reattempt_requests_exam_id'), 'reattempt_requests', ['exam_id'], unique=False)
    op.create_index(op.f('ix_reattempt_requests_session_id'), 'reattempt_requests', ['session_id'], unique=False)
    op.create_index(op.f('ix_reattempt_requests_student_id'), 'reattempt_requests', ['student_id'], unique=False)
    op.create_index(op.f('ix_reattempt_requests_status'), 'reattempt_requests', ['status'], unique=False)
    op.create_index(op.f('ix_reattempt_requests_created_at'), 'reattempt_requests', ['created_at'], unique=False)

    # 5. platform_audit_logs
    op.create_table(
        'platform_audit_logs',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('actor_id', sa.Integer(), nullable=True),
        sa.Column('actor_role', sa.String(length=30), nullable=True),
        sa.Column('action', sa.String(length=80), nullable=False),
        sa.Column('target_type', sa.String(length=50), nullable=False),
        sa.Column('target_id', sa.Integer(), nullable=True),
        sa.Column('details', sa.JSON(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['actor_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_platform_audit_logs_id'), 'platform_audit_logs', ['id'], unique=False)
    op.create_index(op.f('ix_platform_audit_logs_actor_id'), 'platform_audit_logs', ['actor_id'], unique=False)
    op.create_index(op.f('ix_platform_audit_logs_action'), 'platform_audit_logs', ['action'], unique=False)
    op.create_index(op.f('ix_platform_audit_logs_target_type'), 'platform_audit_logs', ['target_type'], unique=False)
    op.create_index(op.f('ix_platform_audit_logs_target_id'), 'platform_audit_logs', ['target_id'], unique=False)
    op.create_index(op.f('ix_platform_audit_logs_created_at'), 'platform_audit_logs', ['created_at'], unique=False)

    # 6. system_policies
    op.create_table(
        'system_policies',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('policy_key', sa.String(length=100), nullable=False),
        sa.Column('policy_value', sa.JSON(), nullable=False),
        sa.Column('updated_by', sa.Integer(), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('policy_key'),
    )
    op.create_index(op.f('ix_system_policies_id'), 'system_policies', ['id'], unique=False)
    op.create_index(op.f('ix_system_policies_policy_key'), 'system_policies', ['policy_key'], unique=True)


def downgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == "postgresql"

    op.drop_index(op.f('ix_system_policies_policy_key'), table_name='system_policies')
    op.drop_index(op.f('ix_system_policies_id'), table_name='system_policies')
    op.drop_table('system_policies')

    op.drop_index(op.f('ix_platform_audit_logs_created_at'), table_name='platform_audit_logs')
    op.drop_index(op.f('ix_platform_audit_logs_target_id'), table_name='platform_audit_logs')
    op.drop_index(op.f('ix_platform_audit_logs_target_type'), table_name='platform_audit_logs')
    op.drop_index(op.f('ix_platform_audit_logs_action'), table_name='platform_audit_logs')
    op.drop_index(op.f('ix_platform_audit_logs_actor_id'), table_name='platform_audit_logs')
    op.drop_index(op.f('ix_platform_audit_logs_id'), table_name='platform_audit_logs')
    op.drop_table('platform_audit_logs')

    op.drop_index(op.f('ix_reattempt_requests_created_at'), table_name='reattempt_requests')
    op.drop_index(op.f('ix_reattempt_requests_status'), table_name='reattempt_requests')
    op.drop_index(op.f('ix_reattempt_requests_student_id'), table_name='reattempt_requests')
    op.drop_index(op.f('ix_reattempt_requests_session_id'), table_name='reattempt_requests')
    op.drop_index(op.f('ix_reattempt_requests_exam_id'), table_name='reattempt_requests')
    op.drop_index(op.f('ix_reattempt_requests_id'), table_name='reattempt_requests')
    op.drop_table('reattempt_requests')

    if is_postgres:
        op.drop_constraint('uq_exam_student_attempt', 'exam_sessions', type_='unique')
        op.create_unique_constraint('uq_exam_student_session', 'exam_sessions', ['exam_id', 'student_id'])
    else:
        with op.batch_alter_table('exam_sessions') as batch_op:
            batch_op.drop_constraint('uq_exam_student_attempt', type_='unique')
            batch_op.create_unique_constraint('uq_exam_student_session', ['exam_id', 'student_id'])

    op.drop_column('exam_sessions', 'proctor_notice_at')
    op.drop_column('exam_sessions', 'proctor_notice')
    op.drop_column('exam_sessions', 'grace_adjustments_used')
    op.drop_column('exam_sessions', 'attempt_number')

    op.drop_column('exams', 'blueprint_rules')
    op.drop_column('exams', 'reattempt_scoring_policy')
    op.drop_column('exams', 'max_attempts')

    op.drop_index(op.f('ix_question_bank_review_status'), table_name='question_bank')
    op.drop_column('question_bank', 'source_metadata')
    op.drop_column('question_bank', 'review_status')
