-- Fire NOC (December 2026): the property a NOC belongs to, the deadline for fixing safety measures found missing at an
-- inspection, and the fee as an exact amount like every other module's money.
--
-- create_all() makes these columns on a new database; apply this script by hand to an existing PostgreSQL database
-- (staging or production) before deploying this backend. The service logs any column still missing at start-up.
-- Safe to run more than once.

ALTER TABLE fnc_applications ADD COLUMN IF NOT EXISTS property_upin VARCHAR(40);
CREATE INDEX IF NOT EXISTS ix_fnc_applications_property_upin ON fnc_applications (property_upin);
ALTER TABLE fnc_applications ADD COLUMN IF NOT EXISTS deficiency_due_at TIMESTAMP WITHOUT TIME ZONE;
ALTER TABLE fnc_applications ALTER COLUMN fee TYPE NUMERIC(14, 2) USING round(fee::numeric, 2);
