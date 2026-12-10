"""Create a NULL-safe uniqueness index for daily ad performance identity."""

from alembic import op

revision = "0001_daily_performance_identity"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        DO $hermes_preflight$
        DECLARE
            performance_table regclass := to_regclass('ad_performance');
        BEGIN
            IF performance_table IS NULL THEN
                RAISE EXCEPTION
                    'Cannot migrate daily performance identity: table ad_performance does not exist';
            END IF;

            IF EXISTS (
                SELECT 1
                FROM ad_performance
                GROUP BY campaign_id, COALESCE(meta_ad_id, ''), report_date
                HAVING COUNT(*) > 1
            ) THEN
                RAISE EXCEPTION
                    'Cannot create uq_ad_performance_daily_normalized: duplicate (campaign_id, normalized meta_ad_id, report_date) rows exist. Review and resolve duplicates explicitly; no rows were changed.';
            END IF;
        END;
        $hermes_preflight$
        """
    )
    op.execute(
        """
        DO $hermes_index$
        DECLARE
            performance_table regclass := to_regclass('ad_performance');
            performance_schema name;
            existing_index_oid oid;
            existing_table_oid oid;
            is_unique boolean;
            is_valid boolean;
            is_ready boolean;
            has_no_predicate boolean;
            key_count smallint;
            total_attribute_count smallint;
            access_method name;
            key_one text;
            key_two text;
            key_three text;
            key_two_normalized text;
            key_one_normalized text;
        BEGIN
            SELECT namespace.nspname
            INTO performance_schema
            FROM pg_class AS table_class
            JOIN pg_namespace AS namespace ON namespace.oid = table_class.relnamespace
            WHERE table_class.oid = performance_table;

            SELECT
                index_class.oid,
                index_data.indrelid,
                index_data.indisunique,
                index_data.indisvalid,
                index_data.indisready,
                index_data.indpred IS NULL,
                index_data.indnkeyatts,
                index_data.indnatts,
                access_method_data.amname,
                pg_get_indexdef(index_class.oid, 1, true),
                pg_get_indexdef(index_class.oid, 2, true),
                pg_get_indexdef(index_class.oid, 3, true)
            INTO
                existing_index_oid,
                existing_table_oid,
                is_unique,
                is_valid,
                is_ready,
                has_no_predicate,
                key_count,
                total_attribute_count,
                access_method,
                key_one,
                key_two,
                key_three
            FROM pg_class AS index_class
            JOIN pg_namespace AS index_namespace
                ON index_namespace.oid = index_class.relnamespace
            LEFT JOIN pg_index AS index_data ON index_data.indexrelid = index_class.oid
            LEFT JOIN pg_am AS access_method_data ON access_method_data.oid = index_class.relam
            WHERE index_namespace.nspname = performance_schema
              AND index_class.relname = 'uq_ad_performance_daily_normalized';

            IF FOUND THEN
                key_one_normalized := lower(
                    replace(regexp_replace(key_one, '[[:space:]]', '', 'g'), '"', '')
                );
                key_two_normalized := regexp_replace(
                    regexp_replace(lower(key_two), '::character varying|::varchar', '', 'g'),
                    '[[:space:]()]',
                    '',
                    'g'
                );
                IF existing_table_oid <> performance_table
                   OR is_unique IS DISTINCT FROM true
                   OR is_valid IS DISTINCT FROM true
                   OR is_ready IS DISTINCT FROM true
                   OR has_no_predicate IS DISTINCT FROM true
                   OR key_count <> 3
                   OR total_attribute_count <> 3
                   OR access_method <> 'btree'
                   OR key_one_normalized <> 'campaign_id'
                   OR key_two_normalized <> $expected$coalesce(meta_ad_id,'')$expected$
                   OR lower(key_three) <> 'report_date' THEN
                    RAISE EXCEPTION
                        'Index name uq_ad_performance_daily_normalized already exists with an incompatible or invalid definition; inspect it before retrying';
                END IF;
            ELSE
                EXECUTE format(
                    'CREATE UNIQUE INDEX %I ON %I.%I (campaign_id, (COALESCE(meta_ad_id, %L)), report_date)',
                    'uq_ad_performance_daily_normalized',
                    performance_schema,
                    'ad_performance',
                    ''
                );
            END IF;
        END;
        $hermes_index$
        """
    )
    op.execute(
        """
        DO $hermes_old_constraint$
        DECLARE
            performance_table regclass := to_regclass('ad_performance');
            performance_schema name;
            old_constraint_type "char";
            old_constraint_definition text;
            normalized_definition text;
        BEGIN
            SELECT namespace.nspname
            INTO performance_schema
            FROM pg_class AS table_class
            JOIN pg_namespace AS namespace ON namespace.oid = table_class.relnamespace
            WHERE table_class.oid = performance_table;

            SELECT constraint_data.contype, pg_get_constraintdef(constraint_data.oid)
            INTO old_constraint_type, old_constraint_definition
            FROM pg_constraint AS constraint_data
            WHERE constraint_data.conrelid = performance_table
              AND constraint_data.conname = 'uq_ad_performance_daily';

            IF FOUND THEN
                normalized_definition := lower(
                    replace(
                        regexp_replace(old_constraint_definition, '[[:space:]]', '', 'g'),
                        '"',
                        ''
                    )
                );
                IF old_constraint_type <> 'u'
                   OR normalized_definition <> 'unique(campaign_id,meta_ad_id,report_date)' THEN
                    RAISE EXCEPTION
                        'Constraint name uq_ad_performance_daily exists with an incompatible definition; it was not removed';
                END IF;

                EXECUTE format(
                    'ALTER TABLE %I.%I DROP CONSTRAINT %I',
                    performance_schema,
                    'ad_performance',
                    'uq_ad_performance_daily'
                );
            END IF;
        END;
        $hermes_old_constraint$
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DO $hermes_downgrade$
        DECLARE
            performance_table regclass := to_regclass('ad_performance');
            performance_schema name;
            index_oid oid;
            index_table_oid oid;
            is_unique boolean;
            is_valid boolean;
            is_ready boolean;
            has_no_predicate boolean;
            key_count smallint;
            total_attribute_count smallint;
            access_method name;
            key_one text;
            key_two text;
            key_three text;
            key_one_normalized text;
            key_two_normalized text;
            old_constraint_type "char";
            old_constraint_definition text;
            normalized_definition text;
        BEGIN
            IF performance_table IS NULL THEN
                RAISE EXCEPTION
                    'Cannot downgrade daily performance identity: table ad_performance does not exist';
            END IF;

            SELECT namespace.nspname
            INTO performance_schema
            FROM pg_class AS table_class
            JOIN pg_namespace AS namespace ON namespace.oid = table_class.relnamespace
            WHERE table_class.oid = performance_table;

            SELECT index_class.oid, index_data.indrelid, index_data.indisunique,
                   index_data.indisvalid, index_data.indisready,
                   index_data.indpred IS NULL, index_data.indnkeyatts,
                   index_data.indnatts, access_method_data.amname,
                   pg_get_indexdef(index_class.oid, 1, true),
                   pg_get_indexdef(index_class.oid, 2, true),
                   pg_get_indexdef(index_class.oid, 3, true)
            INTO index_oid, index_table_oid, is_unique, is_valid, is_ready,
                 has_no_predicate, key_count, total_attribute_count,
                 access_method, key_one, key_two, key_three
            FROM pg_class AS index_class
            JOIN pg_namespace AS index_namespace
                ON index_namespace.oid = index_class.relnamespace
            JOIN pg_index AS index_data ON index_data.indexrelid = index_class.oid
            JOIN pg_am AS access_method_data ON access_method_data.oid = index_class.relam
            WHERE index_namespace.nspname = performance_schema
              AND index_class.relname = 'uq_ad_performance_daily_normalized';

            IF NOT FOUND THEN
                RAISE EXCEPTION
                    'Cannot downgrade: expected index uq_ad_performance_daily_normalized was not found';
            END IF;

            key_one_normalized := lower(
                replace(regexp_replace(key_one, '[[:space:]]', '', 'g'), '"', '')
            );
            key_two_normalized := regexp_replace(
                regexp_replace(lower(key_two), '::character varying|::varchar', '', 'g'),
                '[[:space:]()]',
                '',
                'g'
            );
            IF index_table_oid <> performance_table
               OR is_unique IS DISTINCT FROM true
               OR is_valid IS DISTINCT FROM true
               OR is_ready IS DISTINCT FROM true
               OR has_no_predicate IS DISTINCT FROM true
               OR key_count <> 3
               OR total_attribute_count <> 3
               OR access_method <> 'btree'
               OR key_one_normalized <> 'campaign_id'
               OR key_two_normalized <> $expected$coalesce(meta_ad_id,'')$expected$
               OR lower(key_three) <> 'report_date' THEN
                RAISE EXCEPTION
                    'Cannot downgrade: index uq_ad_performance_daily_normalized has an incompatible definition';
            END IF;

            SELECT constraint_data.contype, pg_get_constraintdef(constraint_data.oid)
            INTO old_constraint_type, old_constraint_definition
            FROM pg_constraint AS constraint_data
            WHERE constraint_data.conrelid = performance_table
              AND constraint_data.conname = 'uq_ad_performance_daily';

            IF FOUND THEN
                normalized_definition := lower(
                    replace(
                        regexp_replace(old_constraint_definition, '[[:space:]]', '', 'g'),
                        '"',
                        ''
                    )
                );
                IF old_constraint_type <> 'u'
                   OR normalized_definition <> 'unique(campaign_id,meta_ad_id,report_date)' THEN
                    RAISE EXCEPTION
                        'Cannot downgrade: constraint uq_ad_performance_daily has an incompatible definition';
                END IF;
            ELSE
                EXECUTE format(
                    'ALTER TABLE %I.%I ADD CONSTRAINT %I UNIQUE (campaign_id, meta_ad_id, report_date)',
                    performance_schema,
                    'ad_performance',
                    'uq_ad_performance_daily'
                );
            END IF;

            EXECUTE format(
                'DROP INDEX %I.%I',
                performance_schema,
                'uq_ad_performance_daily_normalized'
            );
        END;
        $hermes_downgrade$
        """
    )
