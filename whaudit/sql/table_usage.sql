-- One row per table or view with its size and how much it is read, directly and downstream.
-- A table counts as "used" when anything built on top of it (at any depth) is read:
-- a raw table that only feeds a dashboard view is still needed.
CREATE OR REPLACE VIEW table_usage AS
WITH RECURSIVE downstream(source, obj) AS (
    SELECT referenced_object, referencing_object
    FROM dependencies
    UNION
    SELECT d.source, x.referencing_object
    FROM downstream AS d
    JOIN dependencies AS x ON x.referenced_object = d.obj
),
recent_reads AS (
    SELECT a.object_name, count(*) AS reads, max(a.query_start_time) AS last_read
    FROM access_history AS a, settings AS s
    WHERE a.query_start_time > s.as_of - to_days(s.days)
      AND a.query_start_time <= s.as_of
    GROUP BY a.object_name
),
all_reads AS (
    SELECT object_name, max(query_start_time) AS last_read
    FROM access_history
    GROUP BY object_name
),
objects AS (
    SELECT
        database_name || '.' || schema_name || '.' || table_name AS fqn,
        *,
        active_bytes + time_travel_bytes + failsafe_bytes AS total_bytes,
        time_travel_bytes + failsafe_bytes AS retention_bytes
    FROM tables
)
SELECT
    o.fqn,
    o.schema_name,
    o.table_type,
    o.row_count,
    o.total_bytes,
    o.retention_bytes,
    o.created,
    o.last_altered,
    coalesce(r.reads, 0) AS direct_reads,
    coalesce((
        SELECT sum(rr.reads)
        FROM downstream AS d
        JOIN recent_reads AS rr ON rr.object_name = d.obj
        WHERE d.source = o.fqn
    ), 0) AS downstream_reads,
    greatest(
        ar.last_read,
        (SELECT max(a2.last_read) FROM downstream AS d JOIN all_reads AS a2 ON a2.object_name = d.obj
         WHERE d.source = o.fqn)
    ) AS last_read_ever
FROM objects AS o
LEFT JOIN recent_reads AS r ON r.object_name = o.fqn
LEFT JOIN all_reads AS ar ON ar.object_name = o.fqn;
