-- Every finding with the bytes that acting on it would free.
CREATE OR REPLACE VIEW findings AS
SELECT
    u.fqn, 'UNUSED' AS rule, 'high' AS severity, u.total_bytes AS saving_bytes,
    'No direct or downstream reads in the last ' || s.days || ' days; last read: '
        || coalesce(strftime(u.last_read_ever, '%Y-%m-%d'), 'never') AS detail
FROM table_usage AS u, settings AS s
WHERE u.direct_reads = 0 AND u.downstream_reads = 0

UNION ALL
SELECT
    u.fqn, 'STALE_DEV_COPY', 'medium', u.total_bytes,
    'Development or test schema, not changed since ' || strftime(u.last_altered, '%Y-%m-%d')
FROM table_usage AS u, settings AS s
WHERE upper(u.schema_name) IN ('DEV', 'TEST', 'SANDBOX', 'TMP', 'SCRATCH')
  AND u.table_type = 'BASE TABLE'
  AND u.last_altered < s.as_of - to_days(s.days)

UNION ALL
SELECT
    u.fqn, 'HIGH_RETENTION', 'medium', u.retention_bytes,
    CAST(round(100.0 * u.retention_bytes / u.total_bytes) AS INTEGER) || '% of the storage is time travel or '
        || 'fail-safe; lower the retention period'
FROM table_usage AS u, settings AS s
WHERE u.total_bytes > s.min_bytes
  AND u.retention_bytes > s.retention_share * u.total_bytes

UNION ALL
SELECT
    u.fqn, 'EMPTY_TABLE', 'low', u.total_bytes, 'The table has no rows'
FROM table_usage AS u
WHERE u.table_type = 'BASE TABLE' AND u.row_count = 0;
