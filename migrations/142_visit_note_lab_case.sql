-- Progress note: a lab case can be sent from the note. lab_json keeps what was typed (also in a draft); lab_case_id is the
-- case made when the note was saved, and lab_for the procedure (description and teeth) it is linked to on the bill.
ALTER TABLE visit_notes ADD COLUMN lab_json TEXT NOT NULL DEFAULT '';
ALTER TABLE visit_notes ADD COLUMN lab_case_id INTEGER REFERENCES lab_cases(id)
