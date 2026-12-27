-- Window over every occupied slot before selecting the jumps.
WITH neighbors AS (
    SELECT market, width, t_close, unrestricted_inclusive_flag AS during,
           lag(unrestricted_inclusive_flag) OVER slot_order AS before_jump,
           lead(unrestricted_inclusive_flag) OVER slot_order AS after_jump,
           lead(t_close) OVER slot_order AS next_time
    FROM read_parquet($slots)
    WINDOW slot_order AS (PARTITION BY market, width ORDER BY t_close)
)
SELECT before_jump, during, after_jump, count(*) AS jumps,
       count(DISTINCT j.jump_id) AS distinct_jumps,
       count(*) FILTER (WHERE n.t_close IS NULL OR before_jump IS NULL OR during IS NULL
                        OR (after_jump IS NULL) <> (next_time IS NULL)) AS invalid
FROM read_parquet($anchors) AS j LEFT JOIN neighbors AS n USING (market, width, t_close)
GROUP BY before_jump, during, after_jump
