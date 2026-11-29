-- Backup/restore reconciliation manifest. Run as a role that bypasses RLS (superuser locally, the Neon
-- project owner on Neon); a FORCE-RLS table read by the schema owner without a workspace scope returns nothing.
WITH counts AS (
  SELECT t.table_schema || '.' || t.table_name AS name,
         (xpath('/row/c/text()',
                query_to_xml(format('SELECT count(*) AS c FROM %I.%I', t.table_schema, t.table_name), false, true, '')
         ))[1]::text::bigint AS c
  FROM information_schema.tables t
  WHERE t.table_schema IN ('public', 'adk') AND t.table_type = 'BASE TABLE'
),
journal_sums AS (
  SELECT workspace_id, journal_id, sum(debit_paise) AS d, sum(credit_paise) AS c
  FROM journal_line GROUP BY workspace_id, journal_id
),
party_bal AS (
  SELECT workspace_id, party_id, account, sum(debit_paise) - sum(credit_paise) AS net
  FROM journal_line WHERE party_id IS NOT NULL GROUP BY workspace_id, party_id, account
)
SELECT json_build_object(
  'server_version', current_setting('server_version'),
  'database', current_database(),
  'alembic_heads', (SELECT coalesce(json_agg(version_num ORDER BY version_num), '[]') FROM alembic_version),
  'row_counts', (SELECT json_object_agg(name, c ORDER BY name) FROM counts),
  'journals', (SELECT count(*) FROM journal_sums),
  'journals_unbalanced', (SELECT count(*) FROM journal_sums WHERE d <> c),
  'journal_debit_paise', (SELECT coalesce(sum(d), 0) FROM journal_sums),
  'journal_credit_paise', (SELECT coalesce(sum(c), 0) FROM journal_sums),
  'party_balances_sample', (SELECT coalesce(json_agg(json_build_object(
        'workspace_id', workspace_id, 'party_id', party_id, 'account', account, 'net_paise', net)
        ORDER BY workspace_id, party_id, account), '[]')
      FROM (SELECT * FROM party_bal ORDER BY workspace_id, party_id, account LIMIT 50) s),
  'lot_movement_qty_sums', (SELECT coalesce(json_agg(json_build_object('lot_id', lot_id, 'qty', q) ORDER BY lot_id), '[]')
      FROM (SELECT lot_id, sum(quantity)::text AS q FROM quantity_movement GROUP BY lot_id) s),
  'artifacts', (SELECT coalesce(json_agg(json_build_object(
        'id', id, 'sha256', sha256, 'size_bytes', size_bytes, 'backend', storage_backend) ORDER BY id), '[]')
      FROM artifact),
  'artifact_blob_digests', (SELECT coalesce(json_agg(json_build_object(
        'id', artifact_id, 'sha256', encode(sha256(content), 'hex')) ORDER BY artifact_id), '[]')
      FROM artifact_blob)
);
