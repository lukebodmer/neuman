-- 0011_task_run_acknowledged.sql — a failed run can be marked looked-at.
--
-- "Needs a look" is derived from the latest run of a task being failed, budget
-- or missed. Without a record of the owner having looked at it, that state can
-- only clear when another run succeeds; a failed run the person has already
-- dealt with keeps the badge on the rail. `acknowledged_at` records that the
-- owner has addressed that specific run. A newer run starts NULL, so the task
-- asks for attention again when something new fails.

ALTER TABLE task_runs
    ADD COLUMN acknowledged_at TIMESTAMPTZ;
