"""Database-level protection: accepted ballots and the audit log can never be edited or deleted.
Applied automatically on PostgreSQL at startup. Safe to run repeatedly and from several workers at once."""
STATEMENTS = [
"""CREATE OR REPLACE FUNCTION deny_ballot_mutation() RETURNS trigger AS $$
BEGIN RAISE EXCEPTION 'Accepted ballots and selections are immutable'; END;
$$ LANGUAGE plpgsql""",
"""CREATE OR REPLACE FUNCTION deny_audit_mutation() RETURNS trigger AS $$
BEGIN RAISE EXCEPTION 'Audit log is append-only'; END;
$$ LANGUAGE plpgsql""",
"DROP TRIGGER IF EXISTS ballots_no_update ON ballot",
"CREATE TRIGGER ballots_no_update BEFORE UPDATE OR DELETE ON ballot FOR EACH ROW EXECUTE FUNCTION deny_ballot_mutation()",
"DROP TRIGGER IF EXISTS ballot_selections_no_update ON ballot_selection",
"CREATE TRIGGER ballot_selections_no_update BEFORE UPDATE OR DELETE ON ballot_selection FOR EACH ROW EXECUTE FUNCTION deny_ballot_mutation()",
"DROP TRIGGER IF EXISTS audit_log_no_update ON audit_log",
"CREATE TRIGGER audit_log_no_update BEFORE UPDATE OR DELETE ON audit_log FOR EACH ROW EXECUTE FUNCTION deny_audit_mutation()",
]

def apply_to_engine(engine, logger=None):
    """Apply to any SQLAlchemy engine. Returns True if applied, False if skipped (not PostgreSQL) or failed (logged)."""
    if engine.dialect.name != 'postgresql': return False
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("SELECT pg_advisory_xact_lock(727401)")   # one worker at a time
            for sql in STATEMENTS: conn.exec_driver_sql(sql)
        if logger: logger.info('Ballot integrity triggers applied')
        return True
    except Exception as ex:
        if logger: logger.error('Could not apply ballot integrity triggers: %s', ex)
        return False

def apply_integrity(db, logger=None):
    return apply_to_engine(db.engine, logger)
