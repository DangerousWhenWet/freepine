-- Sample data for the real-server tests and for trying SQL sources by hand.
CREATE TABLE parts (
    pn text PRIMARY KEY,
    description text NOT NULL,
    bin text,
    lot text,
    price numeric(10, 2),
    made date,
    photo bytea
);

INSERT INTO parts VALUES
    ('PN-0001', 'Hex bolt M6 x 20', 'A-01', '2026-12', 0.12, '2026-12-01', NULL),
    ('PN-0002', 'Washer M6', 'A-02', '2026-12', 0.03, '2026-12-02', NULL),
    ('PN-0003', 'Hex nut M6', 'A-03', '2027-01', 0.05, NULL, '\x89504e47'),
    ('007', 'Spring 0.5 mm', NULL, '2027-01', 1.50, '2027-01-15', NULL);
