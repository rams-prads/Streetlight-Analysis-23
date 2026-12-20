-- Two text columns were shorter than values the code writes into them. SQLite ignores text lengths, so this only showed on
-- PostgreSQL, where the property tax and trade licence demo data failed to load and these two actions failed:
--   ptx_footprints.verification_status: "SENT_FOR_VERIFICATION" is 21 characters (Property tax: send a footprint for checking)
--   trl_vend_disputes.case_ref: court case references such as "Writ petition 18421 of 2026" run past 30 characters
--
-- create_all() makes the wider columns on a new database; apply this script by hand to an existing PostgreSQL database
-- before deploying this backend. Widening a VARCHAR keeps every row. Safe to run more than once.

ALTER TABLE ptx_footprints ALTER COLUMN verification_status TYPE VARCHAR(30);
ALTER TABLE trl_vend_disputes ALTER COLUMN case_ref TYPE VARCHAR(80);
