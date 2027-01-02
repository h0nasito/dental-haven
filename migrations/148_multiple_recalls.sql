-- Progress notes: more than one recall per visit (e.g. cleaning in 6 months and crown check in 1 month).
-- recall_date / recall_reason keep the first (earliest) one; recalls_json holds them all; recall_followup_ids the follow-ups made.
ALTER TABLE visit_notes ADD COLUMN recalls_json TEXT NOT NULL DEFAULT '';
ALTER TABLE visit_notes ADD COLUMN recall_followup_ids TEXT NOT NULL DEFAULT ''
