-- 0008_toolkits.sql — rename the baseline's `packages` key to `toolkits` (D149).
--
-- The naming changed before the extension format made "package" mean a
-- distributable artifact: a package is software (Nix, Ubuntu, Python), while
-- the group of tools an operator enables is a toolkit. The stored baseline is
-- the one place the old name outlived the code, so it is rewritten here and
-- its document version bumps from 2 to 3.
--
-- A baseline that named no packages still bumps: `schema_version` is the
-- shape of the document, not a feature flag. A baseline restored from before
-- this migration is upgraded by the migration runner like any other; the old
-- shape is not accepted by the new schema.

UPDATE settings
   SET value = (
           CASE
               WHEN value ? 'packages'
                   THEN (value - 'packages')
                        || jsonb_build_object('toolkits', value -> 'packages')
               ELSE value
           END
       ) || jsonb_build_object('schema_version', 3),
       updated_at = now()
 WHERE key = 'baseline'
   AND jsonb_typeof(value) = 'object';
