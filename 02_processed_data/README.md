# Scored jump records and selection data

Extract `jump_records.zip` at the repository root. The archive includes the `02_processed_data` directory. This is the compact entry point for reproducing the forecast, timing and buyer summaries without reading the full execution history.

* `records/jumps_frozen.parquet` contains 2,720,052 rows. Use `jump_id` to join flags, buyer sums and participation records. The pair `market,t_close` also identifies a jump within the selected specification.
* `records/activity.parquet` includes verified markets with zero trades. Filter to positive trade counts to reproduce the 3,144,890 traded markets. Activity groups use the category cutoffs in the accompanying CSV.
* `records/end_dates.parquet` contains scheduled ends. Compare each closing time with this field. `event_gaps.parquet` supplies activity on other outcomes of an event.
* `records/three_endpoint_flags.parquet` distinguishes the exact and 1% rules for the previous, jump and following occupied slots. `jump_flags.parquet` contains the inclusive jump flag and the unclassified status.
* `records/sums_archive.parquet` and `records/sums_extension.parquet` contain cash and shares in millionths. Combine them by jump before computing the per-share gain.
* `records/november_matched_entries.parquet` contains purchases after the three positive minimum delays. It omits jumps without a matching purchase. The next-slot and zero-delay comparisons are separate analyses.
* `records/positive_takers_oct_nov.parquet` and the participation counts cover the 5 October through 27 November 2026 execution sample.
* `jump_detection/` contains the 920 calibration pairs, selected rules, scored jumps and summaries. The general calibration uses all markets. The final general rule applies only outside the two short crypto groups.

Prices are dollars per share. Timestamps are Unix seconds in UTC unless stored as dates. A negative `brier_change` indicates an improvement. The analysis treats wallet addresses as addresses, without attributing them to individual owners.
