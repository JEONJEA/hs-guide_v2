ALTER TABLE documents ADD COLUMN processing_attempt BIGINT NOT NULL DEFAULT 1;
ALTER TABLE documents ADD COLUMN processing_started_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP;
ALTER TABLE documents ADD CONSTRAINT documents_processing_attempt_positive CHECK (processing_attempt > 0);
