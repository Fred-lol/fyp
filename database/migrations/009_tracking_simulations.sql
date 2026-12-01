CREATE TABLE IF NOT EXISTS tracking_simulations (
    lorry_id BIGINT PRIMARY KEY REFERENCES lorry_profiles(lorry_id),
    active BOOLEAN NOT NULL DEFAULT FALSE,
    started_at TIMESTAMPTZ,
    expires_at TIMESTAMPTZ,
    stopped_at TIMESTAMPTZ
);
