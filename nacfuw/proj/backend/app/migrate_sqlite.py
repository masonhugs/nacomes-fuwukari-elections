"""Copies an existing SQLite election database into PostgreSQL. Used by scripts/sqlite_to_postgres.py (manual)
and automatically at startup (see create_app)."""
import os
from sqlalchemy import create_engine, inspect, select, text, func

def pg_url(u):
    if u.startswith('postgres://'): u='postgresql://'+u[len('postgres://'):]
    if u.startswith('postgresql://'): u='postgresql+psycopg://'+u[len('postgresql://'):]
    return u

def migrate_sqlite_to_postgres(source, dst, force=False, logger=None):
    """Copy every row from the SQLite file `source` into the PostgreSQL engine `dst`.
    Returns {'status': 'copied'|'skipped_not_empty'|'skipped_no_source'|'skipped_not_postgres', 'rows': {...}}.
    Never overwrites existing data unless force=True. Safe if several workers call it at the same moment."""
    from . import db
    from . import models  # noqa: F401
    if dst.dialect.name!='postgresql': return {'status':'skipped_not_postgres','rows':{}}
    if not source or not os.path.exists(source): return {'status':'skipped_no_source','rows':{}}
    tables=db.metadata.sorted_tables
    with dst.connect() as lock:                                   # one worker at a time
        lock.exec_driver_sql("SELECT pg_advisory_lock(727402)")
        try:
            db.metadata.create_all(dst)
            with dst.connect() as c:
                filled=[t.name for t in tables if c.execute(select(func.count()).select_from(t)).scalar()]
            if filled and not force: return {'status':'skipped_not_empty','rows':{}}
            src=create_engine('sqlite:///'+os.path.abspath(source)); sinsp=inspect(src); have=set(sinsp.get_table_names()); copied={}
            with src.connect() as s, dst.begin() as d:
                d.execute(text("SET LOCAL TIME ZONE 'UTC'"))      # source timestamps are stored as UTC
                if filled: d.execute(text('TRUNCATE '+', '.join(f'"{t.name}"' for t in tables)+' RESTART IDENTITY CASCADE'))
                for t in tables:
                    if t.name not in have: copied[t.name]=0; continue
                    cols=[t.c[n] for n in [c['name'] for c in sinsp.get_columns(t.name)] if n in t.c]
                    rows=[dict(r._mapping) for r in s.execute(select(*cols))]
                    for i in range(0,len(rows),1000): d.execute(t.insert(),rows[i:i+1000])
                    copied[t.name]=len(rows)
                for t in tables:
                    if 'id' in t.c: d.execute(text(f"SELECT setval(pg_get_serial_sequence('\"{t.name}\"','id'), COALESCE(MAX(id),1), MAX(id) IS NOT NULL) FROM \"{t.name}\""))
            with dst.connect() as c:
                bad=[t.name for t in tables if c.execute(select(func.count()).select_from(t)).scalar()!=copied[t.name]]
            if bad: raise RuntimeError('Row counts differ after copy for: '+', '.join(bad))
            if logger: logger.info('SQLite data copied to PostgreSQL: %s',copied)
            return {'status':'copied','rows':copied}
        finally:
            lock.exec_driver_sql("SELECT pg_advisory_unlock(727402)")
