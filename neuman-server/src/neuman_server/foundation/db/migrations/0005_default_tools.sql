-- 0005_default_tools.sql — what a new conversation starts with, per account.
--
-- A branch already carries `tool_selection`: a user's narrowing of the tools
-- the model is offered (D50). That is a choice made inside one conversation.
-- This column is the choice made before one begins — the account's default for
-- the next branch, so a person who never wants a mutating tool does not untick
-- it in every new session.
--
-- Nullable, and NULL means every granted tool, for the same reason the branch
-- column is: a stored list naming everything installed today would be
-- indistinguishable from "all" now and would silently withhold a tool the
-- appliance installs tomorrow. `[]` is a real choice — a user who wants new
-- conversations to start with no tools.
--
-- Not policy. The client stages this as a new branch's `tool_selection`, the
-- branch PATCH intersects it against the live grant, and the harness intersects
-- again, so the column can only ever narrow what policy grants. It does not
-- bump the policy generation or revoke anything.
--
-- The cost: a tool choice now lives in two places — the branch and the
-- account's default for the next branch — and the client is what keeps a new
-- conversation's staged selection in step with this one.

ALTER TABLE accounts ADD COLUMN default_tools JSONB
    CONSTRAINT accounts_default_tools_is_array
    CHECK (default_tools IS NULL OR jsonb_typeof(default_tools) = 'array');
