PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('guest', 'receptionist'))
);

CREATE TABLE IF NOT EXISTS room_types (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL,
    capacity INTEGER NOT NULL CHECK (capacity > 0),
    nightly_rate_paise INTEGER NOT NULL CHECK (nightly_rate_paise > 0)
);

CREATE TABLE IF NOT EXISTS rooms (
    id INTEGER PRIMARY KEY,
    number TEXT NOT NULL UNIQUE,
    room_type_id INTEGER NOT NULL REFERENCES room_types(id),
    floor INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'ready' CHECK (status IN ('ready', 'cleaning', 'maintenance'))
);

CREATE TABLE IF NOT EXISTS reservations (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    guest_id INTEGER NOT NULL REFERENCES users(id),
    room_id INTEGER NOT NULL REFERENCES rooms(id),
    check_in TEXT NOT NULL,
    check_out TEXT NOT NULL CHECK (check_out > check_in),
    guests INTEGER NOT NULL CHECK (guests > 0),
    nights INTEGER NOT NULL CHECK (nights > 0),
    nightly_rate_paise INTEGER NOT NULL CHECK (nightly_rate_paise > 0),
    subtotal_paise INTEGER NOT NULL CHECK (subtotal_paise = nights * nightly_rate_paise),
    tax_paise INTEGER NOT NULL CHECK (tax_paise >= 0),
    total_paise INTEGER NOT NULL CHECK (total_paise = subtotal_paise + tax_paise),
    status TEXT NOT NULL DEFAULT 'confirmed' CHECK (status IN ('confirmed', 'cancelled', 'checked_in', 'checked_out')),
    payment_status TEXT NOT NULL DEFAULT 'pay_at_hotel' CHECK (payment_status = 'pay_at_hotel'),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS reservation_guest ON reservations(guest_id, id);
CREATE INDEX IF NOT EXISTS reservation_dates ON reservations(room_id, status, check_in, check_out);
CREATE UNIQUE INDEX IF NOT EXISTS one_checked_in_reservation ON reservations(room_id)
WHERE status = 'checked_in';

CREATE TABLE IF NOT EXISTS room_status_history (
    id INTEGER PRIMARY KEY,
    room_id INTEGER NOT NULL REFERENCES rooms(id),
    status TEXT NOT NULL CHECK (status IN ('ready', 'cleaning', 'maintenance')),
    updated_by INTEGER NOT NULL REFERENCES users(id),
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

INSERT OR IGNORE INTO room_types VALUES
    (1, 'Standard', 'Queen bed, Wi-Fi and a work desk', 2, 150000),
    (2, 'Deluxe', 'King bed, Wi-Fi and a sitting area', 2, 200000),
    (3, 'Family', 'Two double beds and a sitting area', 4, 300000);
INSERT OR IGNORE INTO rooms (id, number, room_type_id, floor) VALUES
    (1, '101', 1, 1), (2, '201', 2, 2), (3, '202', 2, 2), (4, '301', 3, 3);
