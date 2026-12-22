-- 0009_task_chat.sql — a conversation anchored to a task (D167).
--
-- A task chat is an ordinary session that happens to be about one task: it keeps
-- its own transcript, branches, title and retention, so everything the chat
-- window already knows how to do keeps working. `task_id` is the anchor the
-- task view and the turn's prompt read.
--
-- A foreign key with ON DELETE SET NULL rather than the text reference
-- `task_run_id` uses: an agent step's session cannot outlive its run (D99), but
-- a person's conversation about a task is still a conversation after the task
-- is gone. It becomes an ordinary chat row rather than a row naming a task that
-- does not exist.
--
-- The index is partial because only task chats carry the anchor and only
-- visible conversations are searched for one.

ALTER TABLE agent_sessions
    ADD COLUMN task_id TEXT REFERENCES tasks (id) ON DELETE SET NULL;

CREATE INDEX agent_sessions_by_task ON agent_sessions (task_id, account_id)
    WHERE task_id IS NOT NULL AND removed_at IS NULL AND task_run_id IS NULL;
