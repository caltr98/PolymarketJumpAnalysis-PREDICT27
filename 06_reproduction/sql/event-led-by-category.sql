-- Classify the target contract using the same categories and widths as Figure 4.
WITH categories(category) AS (VALUES ('Sports & esports'), ('Crypto (excl. 5/15 min)'),
    ('Non-sports, non-crypto'), ('5-min only'), ('15-min only')),
tagged AS (
    SELECT CASE WHEN width=5 THEN '5-min only' WHEN width=60 THEN '15-min only'
                WHEN cat IN ('sports','esports') THEN 'Sports & esports'
                WHEN cat='crypto' THEN 'Crypto (excl. 5/15 min)'
                ELSE 'Non-sports, non-crypto' END AS category,
           event_led_slots, brier_change
    FROM gaps JOIN activity USING (market)
), counts AS (
    SELECT category, event_led_slots, count(*) AS jumps, countif(brier_change<0) AS improved
    FROM tagged GROUP BY category, event_led_slots
)
SELECT c.category, k.minimum, coalesce(sum(n.jumps),0)::BIGINT AS jumps,
       coalesce(sum(n.improved),0)::BIGINT AS improved,
       100.0 * sum(n.improved) / nullif(sum(n.jumps),0) AS improved_pct
FROM categories c CROSS JOIN range(101) k(minimum)
LEFT JOIN counts n ON c.category=n.category AND n.event_led_slots>=k.minimum
GROUP BY c.category, k.minimum ORDER BY c.category, k.minimum
