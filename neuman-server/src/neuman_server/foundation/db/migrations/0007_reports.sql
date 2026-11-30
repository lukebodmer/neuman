-- 0007_reports.sql — a person's report to the appliance's administrators.
--
-- A report is a support record, not a governance decision and not a
-- conversation. It carries what only the *window* knows — the words, the
-- screenshot and the state of the page — and points at the session and branch
-- with text ids rather than foreign keys, because retention may purge a
-- transcript while "someone asked for help about this" remains true. The task
-- run record keeps session ids as text for the same reason.
--
-- The account is a foreign key: a report belongs to the person who filed it and
-- goes with them if the account is removed. The screenshot is a table beside
-- the row, the shape `session_images` uses (docs/database.md), so a list query
-- never reads a picture it is not going to show.
--
-- `read_at` and `closed_at` are nullable timestamps rather than a status
-- string, the rule 0001_initial.sql states: a state is when it happened, never
-- a boolean.

CREATE TABLE reports (
    id                TEXT        PRIMARY KEY,
    account_id        TEXT        NOT NULL REFERENCES accounts (id) ON DELETE CASCADE,
    -- A place in the record, not an owner: `session_events` may be purged while
    -- the report still says which transcript it was about.
    session_id        TEXT,
    branch_id         TEXT,
    seq               BIGINT,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    description       TEXT        NOT NULL
        CONSTRAINT reports_description_bounded
        CHECK (char_length(description) BETWEEN 1 AND 10000),
    -- The window's own account of itself, opaque to SQL. The client stamps
    -- `format`; the server stores the object and the admin page displays it.
    snapshot          JSONB       NOT NULL
        CONSTRAINT reports_snapshot_is_object
        CHECK (jsonb_typeof(snapshot) = 'object'),
    read_at           TIMESTAMPTZ,
    closed_at         TIMESTAMPTZ,
    handled_by        TEXT,
    note              TEXT,
    screenshot_sha256 TEXT,
    screenshot_media  TEXT,
    screenshot_bytes  BIGINT
);

-- The inbox: newest first, with a partial index for the only count the
-- overview asks on every poll.
CREATE INDEX reports_by_status ON reports (closed_at, created_at DESC);
CREATE INDEX reports_by_account ON reports (account_id, created_at DESC);
CREATE INDEX reports_new ON reports (created_at DESC) WHERE read_at IS NULL;

CREATE TABLE report_screenshots (
    report_id  TEXT PRIMARY KEY REFERENCES reports (id) ON DELETE CASCADE,
    media_type TEXT  NOT NULL,
    data       BYTEA NOT NULL
);
