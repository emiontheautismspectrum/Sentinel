-- Presumed cause of a loss polygon: fire | logging | degradation, with a confidence and the evidence behind it.
ALTER TABLE loss_polygon
  ADD COLUMN cause_confidence TEXT CHECK (cause_confidence IN ('high','medium','low')),
  ADD COLUMN cause_evidence   TEXT;
