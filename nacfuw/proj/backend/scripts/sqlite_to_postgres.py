"""Manual version of the automatic SQLite -> PostgreSQL copy (normally you do not need this: it runs at startup).

    python scripts/sqlite_to_postgres.py --source instance/election-dev.db --target "postgresql://user:pass@host:5432/dbname" [--force]
--force EMPTIES the target tables first.
"""
import argparse, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sqlalchemy import create_engine
from app.migrate_sqlite import migrate_sqlite_to_postgres, pg_url
from app.integrity import apply_to_engine

ap=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--source',required=True); ap.add_argument('--target',required=True); ap.add_argument('--force',action='store_true')
a=ap.parse_args(); dst=create_engine(pg_url(a.target))
r=migrate_sqlite_to_postgres(a.source,dst,force=a.force)
if r['status']=='copied':
    apply_to_engine(dst); print('Copied rows:'); [print(f'  {k:<18}{v}') for k,v in r['rows'].items()]; print('Verification OK.')
else: sys.exit({'skipped_not_empty':'Target database already has data. Use --force to empty it first.','skipped_no_source':'Source file not found.','skipped_not_postgres':'Target must be PostgreSQL.'}[r['status']])
