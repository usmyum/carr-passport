"""uuid primary keys

Every integer primary key becomes a UUID, and every foreign key follows.
Done in place, so existing data survives:

1. Give each row a UUID in a temporary map table (old id -> new id).
   The UUIDs are v7, built from the row's own `created_at`, so sorting by
   id still means "oldest first" for old rows as well as new ones.
2. Drop the foreign keys (they can't span an int and a uuid column).
3. Convert every id and foreign-key column through the map.
4. Put the foreign keys back exactly as they were.

The downgrade is the mirror image: ids are renumbered 1..n in UUID order,
and the sequences are recreated.

Revision ID: c3a1f0e2b7d4
Revises: d7fd146f0d2c
Create Date: 2026-12-15 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c3a1f0e2b7d4'
down_revision: Union[str, Sequence[str], None] = 'd7fd146f0d2c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Table -> the timestamp its UUIDv7 is built from.
TABLES = {
    'users': 'created_at',
    'one_time_tokens': 'expires_at',
    'subscriptions': 'created_at',
    'makes': 'created_at',
    'models': 'created_at',
    'garages': 'created_at',
    'vehicles': 'created_at',
    'vehicle_ownerships': 'started_at',
    'ownership_transfers': 'created_at',
    'service_records': 'created_at',
    'receipts': 'created_at',
    'receipt_scans': 'created_at',
    'mileage_logs': 'created_at',
    'vehicle_documents': 'created_at',
    'reminders': 'created_at',
    'vehicle_shares': 'created_at',
}


def _foreign_keys() -> list[tuple[str, dict]]:
    """Every foreign key pointing at one of TABLES, as the DB has it now."""

    inspector = sa.inspect(op.get_bind())

    return [
        (table, fk)
        for table in inspector.get_table_names()
        for fk in inspector.get_foreign_keys(table)
        if fk['referred_table'] in TABLES
    ]


def _drop_foreign_keys(fks) -> None:
    for table, fk in fks:
        op.drop_constraint(fk['name'], table, type_='foreignkey')


def _create_foreign_keys(fks) -> None:
    for table, fk in fks:
        op.create_foreign_key(
            fk['name'],
            table,
            fk['referred_table'],
            fk['constrained_columns'],
            fk['referred_columns'],
            ondelete=fk['options'].get('ondelete'),
        )


def upgrade() -> None:
    """Upgrade schema."""

    # UUIDv7 for a given moment: 48-bit Unix ms timestamp, then random bits
    # from gen_random_uuid() with the version nibble flipped from 4 to 7.
    op.execute("""
        CREATE FUNCTION _uuid7_at(ts timestamptz) RETURNS uuid AS $$
            SELECT encode(
                set_bit(set_bit(
                    overlay(
                        uuid_send(gen_random_uuid())
                        PLACING substring(
                            int8send(floor(extract(epoch FROM ts) * 1000)::bigint)
                            FROM 3
                        )
                        FROM 1 FOR 6
                    ),
                52, 1), 53, 1),
                'hex'
            )::uuid
        $$ LANGUAGE sql VOLATILE
    """)

    op.execute("""
        CREATE TABLE _id_map (
            tbl text NOT NULL,
            old bigint NOT NULL,
            new uuid NOT NULL,
            PRIMARY KEY (tbl, old)
        )
    """)

    for table, ts in TABLES.items():
        op.execute(f"""
            INSERT INTO _id_map (tbl, old, new)
            SELECT '{table}', id, _uuid7_at(coalesce({ts}, now())) FROM {table}
        """)

    # A function, because ALTER ... USING can't hold a subquery.
    op.execute("""
        CREATE FUNCTION _new_id(t text, o bigint) RETURNS uuid AS $$
            SELECT new FROM _id_map WHERE tbl = t AND old = o
        $$ LANGUAGE sql STABLE
    """)

    # The receipt-scan draft is JSON, so its garage_id isn't a real FK.
    op.execute("""
        UPDATE receipt_scans
        SET draft = jsonb_set(
            draft,
            '{garage_id}',
            coalesce(to_jsonb(_new_id('garages', (draft->>'garage_id')::bigint)::text), 'null')
        )
        WHERE draft->>'garage_id' IS NOT NULL
    """)

    fks = _foreign_keys()
    _drop_foreign_keys(fks)

    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ALTER COLUMN id DROP DEFAULT")
        op.execute(
            f"ALTER TABLE {table} ALTER COLUMN id TYPE uuid "
            f"USING _new_id('{table}', id)"
        )
        op.execute(f"DROP SEQUENCE IF EXISTS {table}_id_seq")

    for table, fk in fks:
        column = fk['constrained_columns'][0]
        op.execute(
            f"ALTER TABLE {table} ALTER COLUMN {column} TYPE uuid "
            f"USING _new_id('{fk['referred_table']}', {column})"
        )

    _create_foreign_keys(fks)

    op.execute("DROP FUNCTION _new_id(text, bigint)")
    op.execute("DROP TABLE _id_map")
    op.execute("DROP FUNCTION _uuid7_at(timestamptz)")


def downgrade() -> None:
    """Downgrade schema."""

    # UUIDv7 sorts by time, so numbering in id order keeps "oldest first".
    op.execute("""
        CREATE TABLE _id_map (
            tbl text NOT NULL,
            old uuid NOT NULL,
            new bigint NOT NULL,
            PRIMARY KEY (tbl, old)
        )
    """)

    for table in TABLES:
        op.execute(f"""
            INSERT INTO _id_map (tbl, old, new)
            SELECT '{table}', id, row_number() OVER (ORDER BY id) FROM {table}
        """)

    op.execute("""
        CREATE FUNCTION _old_id(t text, o uuid) RETURNS bigint AS $$
            SELECT new FROM _id_map WHERE tbl = t AND old = o
        $$ LANGUAGE sql STABLE
    """)

    op.execute("""
        UPDATE receipt_scans
        SET draft = jsonb_set(
            draft,
            '{garage_id}',
            coalesce(to_jsonb(_old_id('garages', (draft->>'garage_id')::uuid)), 'null')
        )
        WHERE draft->>'garage_id' IS NOT NULL
    """)

    fks = _foreign_keys()
    _drop_foreign_keys(fks)

    for table in TABLES:
        op.execute(
            f"ALTER TABLE {table} ALTER COLUMN id TYPE integer "
            f"USING _old_id('{table}', id)"
        )
        op.execute(f"CREATE SEQUENCE {table}_id_seq OWNED BY {table}.id")
        op.execute(
            f"ALTER TABLE {table} ALTER COLUMN id "
            f"SET DEFAULT nextval('{table}_id_seq')"
        )
        op.execute(
            f"SELECT setval('{table}_id_seq', coalesce(max(id), 0) + 1, false) "
            f"FROM {table}"
        )

    for table, fk in fks:
        column = fk['constrained_columns'][0]
        op.execute(
            f"ALTER TABLE {table} ALTER COLUMN {column} TYPE integer "
            f"USING _old_id('{fk['referred_table']}', {column})"
        )

    _create_foreign_keys(fks)

    op.execute("DROP FUNCTION _old_id(text, uuid)")
    op.execute("DROP TABLE _id_map")
