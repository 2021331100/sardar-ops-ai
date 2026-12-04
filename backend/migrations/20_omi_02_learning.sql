-- Owner: Omi. A correction may carry a rule that later attributions apply (R14).
ALTER TABLE corrections ADD COLUMN rule_json TEXT;
ALTER TABLE calibration_runs ADD COLUMN label TEXT
