-- Sample data for the real-server tests and for trying SQL sources by hand.
-- The same rows as postgres-init.sql.
CREATE TABLE parts (
    pn VARCHAR(20) PRIMARY KEY,
    description VARCHAR(100) NOT NULL,
    bin VARCHAR(10),
    lot VARCHAR(10),
    price DECIMAL(10, 2),
    made DATE,
    photo BLOB
) CHARACTER SET utf8mb4;

INSERT INTO parts VALUES
    ('PN-0001', 'Hex bolt M6 x 20', 'A-01', '2026-12', 0.12, '2026-12-01', NULL),
    ('PN-0002', 'Washer M6', 'A-02', '2026-12', 0.03, '2026-12-02', NULL),
    ('PN-0003', 'Hex nut M6', 'A-03', '2027-01', 0.05, NULL, X'89504E47'),
    ('007', 'Spring 0.5 mm', NULL, '2027-01', 1.50, '2027-01-15', NULL);
