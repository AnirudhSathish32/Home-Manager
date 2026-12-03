-- investment_valuations.price_text: a holding's price as the statement printed it when that has more decimals than the currency's
-- minor unit (23.4567 against 23.46), beside price_minor, which is the rounded value (specs/pdf-table-engine-investments, FR-188, OD-4).
-- NULL on every existing row and whenever the printed price is a whole number of minor units. Nothing else changes.
ALTER TABLE investment_valuations ADD COLUMN price_text TEXT;

PRAGMA user_version=85;
