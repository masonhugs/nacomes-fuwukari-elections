-- Applied automatically at startup on PostgreSQL by backend/app/integrity.py (this copy is for manual use). Database-level append-only protection.
-- Keep ownership with a restricted migration role; application role must not own these tables.
CREATE OR REPLACE FUNCTION deny_ballot_mutation() RETURNS trigger AS $$
BEGIN RAISE EXCEPTION 'Accepted ballots and selections are immutable'; END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER ballots_no_update BEFORE UPDATE OR DELETE ON ballot
FOR EACH ROW EXECUTE FUNCTION deny_ballot_mutation();
CREATE TRIGGER ballot_selections_no_update BEFORE UPDATE OR DELETE ON ballot_selection
FOR EACH ROW EXECUTE FUNCTION deny_ballot_mutation();
CREATE OR REPLACE FUNCTION deny_audit_mutation() RETURNS trigger AS $$
BEGIN RAISE EXCEPTION 'Audit log is append-only'; END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER audit_log_no_update BEFORE UPDATE OR DELETE ON audit_log
FOR EACH ROW EXECUTE FUNCTION deny_audit_mutation();
