CREATE VIEW coverage AS
SELECT c.*,r.* EXCLUDE(market,catalog_early,catalog_late),
       r.raw_rows=c.raw_legs_through_archive AND r.raw_later_rows=c.raw_legs_after_archive
       AND r.catalog_early=c.raw_legs_through_archive AND r.catalog_late=c.raw_legs_after_archive
       AND r.canonical_early_keys+r.canonical_late_keys=r.canonical_keys AS recovery_catalog_agrees
FROM catalog c LEFT JOIN recovery_audit r USING (market);
