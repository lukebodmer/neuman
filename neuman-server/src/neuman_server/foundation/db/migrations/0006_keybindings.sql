-- 0006_keybindings.sql — the keyboard shortcuts an account chose for the chat
-- window.
--
-- A map of action id to chord, holding only the actions this account changed.
-- NULL and `{}` both mean "every default": the defaults live in the client, so
-- an account that never opened the editor keeps tracking them as they change,
-- and a stored copy of the whole map would freeze today's defaults forever.
--
-- Shape-checked here and in the route, not enumerated. The server does not know
-- which actions the window has — a client with a newer registry must be able to
-- store an action this server has never heard of, and a client with an older one
-- ignores ids it does not know (D126). The constraint is the backstop under the
-- route's 400, the same division `accounts_default_tools_is_array` uses.
--
-- Not policy and not audited: a shortcut activates a control that is already on
-- screen, so it grants no reach. The map follows the person rather than the
-- browser for the reason the palette does (D53): it is muscle memory, and a
-- future `customize-neuman` tool has to be able to write it. The cost is that a
-- conflict with one machine's browser follows the person to the next machine —
-- the editor is where that is undone.

ALTER TABLE accounts ADD COLUMN keybindings JSONB
    CONSTRAINT accounts_keybindings_is_object
    CHECK (keybindings IS NULL OR jsonb_typeof(keybindings) = 'object');
