-- 0012_user_message_index.sql — the active rail's order reads the newest user message.
--
-- The working set is ordered by the last thing the person said or opened, not
-- by every tool step and response that follows it (D63, amended by D175).
-- Finding that message with only `(session_id, ts DESC)` walks back through the
-- whole latest turn when the turn was long; this partial index makes the lookup
-- one index probe and stays small because it covers only user messages, not the
-- rest of the event log.

CREATE INDEX session_events_user_messages
    ON session_events (session_id, ts DESC)
    WHERE kind = 'user_message';
