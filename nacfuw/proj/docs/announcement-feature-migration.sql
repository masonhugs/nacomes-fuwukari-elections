-- Apply once to an existing database before deploying the ELCOM updates feature.
-- Fresh databases created from the updated SQLAlchemy models already include these fields.
ALTER TABLE announcement ADD COLUMN IF NOT EXISTS created_by INTEGER NULL REFERENCES admin(id);
ALTER TABLE announcement ALTER COLUMN created_at TYPE TIMESTAMP WITH TIME ZONE;
