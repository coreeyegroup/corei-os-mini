-- 1.40.6 (DEC-198): bars that research needs stay in the database.
-- Why: the nightly archive moved every bar older than a plan's bars_hot_days (365) to files and deleted it — every
-- timeframe. Research (Signal truth) reads stored bars only, so H1/H4/D1 history never exceeded one year, and the
-- eight years backfilled on 13 Dec 2026 were due to be removed at the next nightly run. Only bars of this many minutes
-- or fewer are archived after bars_hot_days now (default 5: S1, M1, M5); M15 and above stay (about 10 MB per instrument
-- for eight years of M15-D1).
-- Must never: delete a bar; change the archive of ticks or quotes.

INSERT INTO cfg_policies (key, value) VALUES ('md_bars_archive_max_minutes', '5'::jsonb)
ON CONFLICT (key) DO NOTHING;
