-- 0010_workspace_chat.sql — a conversation anchored to a client workspace (D168).
--
-- A workspace chat is an ordinary session that happens to be about one
-- extension-contributed workspace: it keeps its own transcript, branches, title
-- and retention, so everything the chat window already knows how to do keeps
-- working. `workspace` names the anchor the workspace view and the turn's prompt
-- read.
--
-- `workspace_machine` is part of the anchor, not a copy of the branch's machine
-- for its own sake: an extension workspace's data lives in that computer's
-- extension data directory (the Security reports), and a branch's tools run on
-- the branch's machine. A chat about one computer's reports must not be
-- reopened on another computer and quietly run its scans there, so get-or-create
-- keys on (account, workspace, machine). Both columns are set together or not at
-- all.
--
-- The index is partial because only workspace chats carry the anchor and only
-- visible conversations are searched for one.

ALTER TABLE agent_sessions
    ADD COLUMN workspace TEXT,
    ADD COLUMN workspace_machine TEXT,
    ADD CONSTRAINT agent_sessions_workspace_machine_check
        CHECK ((workspace IS NULL) = (workspace_machine IS NULL));

CREATE INDEX agent_sessions_by_workspace
    ON agent_sessions (workspace, workspace_machine, account_id)
    WHERE workspace IS NOT NULL AND removed_at IS NULL AND task_run_id IS NULL;
