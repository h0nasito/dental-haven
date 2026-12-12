-- Follow-up result: did the call or text end with a booked visit? (booked / callback / not_interested / unreachable / other)
ALTER TABLE follow_ups ADD COLUMN result TEXT NOT NULL DEFAULT ''
