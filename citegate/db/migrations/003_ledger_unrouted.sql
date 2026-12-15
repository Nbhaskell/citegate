-- Every request with a valid key gets a ledger row (D-027), also when it ends before a rule is
-- chosen (400, 404, 429), so the rule can be empty.
ALTER TABLE requests ALTER COLUMN route DROP NOT NULL;
