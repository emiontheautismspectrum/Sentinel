-- The ML pipeline reports non-fatal warnings (different seasons, old forest mask,
-- dropped local files, ...). Keep them next to the result and expose them via the API.
ALTER TABLE analysis_result ADD COLUMN warnings JSONB NOT NULL DEFAULT '[]'::jsonb;
