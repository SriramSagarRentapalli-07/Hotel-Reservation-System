import hmac
import os
import re
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import date
from functools import wraps
from pathlib import Path

import click
from flask import Flask, g, jsonify, render_template, request, session
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash


API = "/api/v1"
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
ROOMS = """
    SELECT r.id, r.number, r.floor, r.status, t.name AS room_type, t.description,
           t.capacity, t.nightly_rate_paise
    FROM rooms r JOIN room_types t ON t.id = r.room_type_id
"""
AVAILABLE = """
    r.status = 'ready' AND t.capacity >= :guests AND NOT EXISTS (
        SELECT 1 FROM reservations b
        WHERE b.room_id = r.id AND b.status IN ('confirmed', 'checked_in')
          AND b.check_in < :check_out AND b.check_out > :check_in
    )
"""
BOOKINGS = """
    SELECT b.reference, b.room_id, r.number AS room_number, t.name AS room_type,
           b.check_in, b.check_out, b.guests, b.nights, b.nightly_rate_paise,
           b.subtotal_paise, b.tax_paise, b.total_paise, b.status, b.payment_status,
           b.created_at, u.name AS guest_name
    FROM reservations b
    JOIN rooms r ON r.id = b.room_id
    JOIN room_types t ON t.id = r.room_type_id
    JOIN users u ON u.id = b.guest_id
"""


def db():
    if "db" not in g:
        g.db = sqlite3.connect(g.app.config["DATABASE"], timeout=5, isolation_level=None)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@contextmanager
def write_transaction():
    connection = db()
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield connection
        connection.commit()
    except BaseException:
        connection.rollback()
        raise


def payload():
    value = request.get_json(silent=True)
    if not isinstance(value, dict):
        raise ValueError("Send a JSON object with Content-Type application/json.")
    return value


def text_field(data, key, max_length):
    value = data.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        raise ValueError(f"{key} must be text with 1 to {max_length} characters.")
    return value.strip()


def identity(email, password):
    if not EMAIL.fullmatch(email) or len(email) > 254:
        raise ValueError("Enter a valid email address.")
    if not isinstance(password, str) or not 10 <= len(password) <= 128:
        raise ValueError("Use a password of 10 to 128 characters.")
    return email.lower()


def stay(data, *, from_query=False):
    check_in = text_field(data, "check_in", 10)
    check_out = text_field(data, "check_out", 10)
    try:
        start, end = date.fromisoformat(check_in), date.fromisoformat(check_out)
    except ValueError:
        raise ValueError("Use dates in YYYY-MM-DD format.") from None
    if (start.isoformat(), end.isoformat()) != (check_in, check_out):
        raise ValueError("Use dates in YYYY-MM-DD format.")
    nights = (end - start).days
    if start < g.app.config["TODAY"]() or not 1 <= nights <= 30:
        raise ValueError("Choose a check-in from today onward and a stay of 1 to 30 nights.")
    guests = data.get("guests")
    if from_query and isinstance(guests, str) and re.fullmatch(r"[1-9]", guests):
        guests = int(guests)
    if type(guests) is not int or not 1 <= guests <= 4:
        raise ValueError("Choose between 1 and 4 guests.")
    return dict(check_in=check_in, check_out=check_out, guests=guests, nights=nights)


def pricing(rate, nights):
    subtotal = rate * nights
    tax = (subtotal + 5) // 10
    return dict(nightly_rate_paise=rate, subtotal_paise=subtotal, tax_paise=tax,
                total_paise=subtotal + tax, currency="INR")


def error(message, status):
    return jsonify(error=message), status


def booking_record(row):
    return dict(row, currency="INR")


def require_role(*roles):
    def decorator(view):
        @wraps(view)
        def guarded(*args, **kwargs):
            if g.user is None:
                return error("Sign in to continue.", 401)
            if g.user["role"] not in roles:
                return error("This account cannot perform that action.", 403)
            return view(*args, **kwargs)
        return guarded
    return decorator


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def public_user(user):
    return {key: user[key] for key in ("id", "name", "email", "role")} if user else None


def create_app(config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("HOTEL_SECRET_KEY") or secrets.token_hex(32),
        DATABASE=str(Path(app.instance_path) / "hotel.sqlite3"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=16_384,
        TODAY=date.today,
    )
    if config:
        app.config.update(config)

    @app.teardown_appcontext
    def close_db(_error):
        connection = g.pop("db", None)
        if connection is not None:
            connection.close()

    @app.before_request
    def load_request():
        g.app = app
        g.user = None
        if request.path.startswith(API + "/"):
            if request.method in {"POST", "PATCH", "DELETE"}:
                supplied = request.headers.get("X-CSRF-Token", "").encode()
                expected = session.get("csrf", "").encode()
                if not expected or not hmac.compare_digest(expected, supplied):
                    return error("Refresh your session and try again.", 403)
            user_id = session.get("user_id")
            if user_id is not None:
                g.user = db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()

    @app.after_request
    def response_headers(response):
        if request.path.startswith(API + "/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(ValueError)
    def invalid_input(exc):
        return error(str(exc), 400)

    @app.errorhandler(HTTPException)
    def http_error(exc):
        if request.path.startswith(API + "/"):
            return error(exc.description, exc.code)
        return exc

    @app.errorhandler(sqlite3.OperationalError)
    def database_error(exc):
        if getattr(exc, "sqlite_errorcode", None) in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}:
            return error("Database busy. Try again.", 503)
        app.logger.error("Database operation failed: %s", exc)
        return error("Database unavailable. Run flask --app hotel init-db if setup is incomplete.", 500)

    @app.cli.command("init-db")
    def init_db():
        """Create the database and load sample rooms without deleting bookings."""
        g.app = app
        Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
        db().executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
        click.echo("Database ready. Four sample rooms are available on a fresh database.")

    @app.cli.command("create-staff")
    @click.option("--email", prompt=True)
    @click.option("--name", prompt=True)
    @click.password_option()
    def create_staff(email, name, password):
        """Create a local receptionist account."""
        g.app = app
        try:
            email = identity(email.strip(), password)
            name = text_field({"name": name}, "name", 80)
            db().execute(
                "INSERT INTO users (name, email, password_hash, role) VALUES (?, ?, ?, 'receptionist')",
                (name, email, generate_password_hash(password)),
            )
        except ValueError as exc:
            raise click.ClickException(str(exc)) from exc
        except sqlite3.IntegrityError as exc:
            raise click.ClickException("That email is already registered.") from exc
        click.echo("Receptionist account created.")

    @app.get("/")
    def home():
        return render_template("index.html", today=app.config["TODAY"]().isoformat())

    @app.get(API + "/session")
    def session_info():
        return jsonify(user=public_user(g.user), csrf_token=csrf_token())

    @app.post(API + "/guests")
    def register():
        data = payload()
        name = text_field(data, "name", 80)
        email = identity(text_field(data, "email", 254), data.get("password"))
        try:
            cursor = db().execute(
                "INSERT INTO users (name, email, password_hash, role) VALUES (?, ?, ?, 'guest')",
                (name, email, generate_password_hash(data["password"])),
            )
        except sqlite3.IntegrityError:
            return error("That email is already registered.", 409)
        return jsonify(id=cursor.lastrowid, name=name, email=email, role="guest"), 201

    @app.post(API + "/session")
    def login():
        data = payload()
        email = text_field(data, "email", 254).lower()
        password = data.get("password")
        if not isinstance(password, str) or not 1 <= len(password) <= 128:
            return error("Email or password is incorrect.", 401)
        user = db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if user is None or not check_password_hash(user["password_hash"], password):
            return error("Email or password is incorrect.", 401)
        session.clear()
        session["user_id"] = user["id"]
        return jsonify(user=public_user(user), csrf_token=csrf_token())

    @app.delete(API + "/session")
    def logout():
        session.clear()
        return jsonify(user=None, csrf_token=csrf_token())

    @app.get(API + "/rooms")
    def available_rooms():
        dates = stay(request.args, from_query=True)
        room_type = request.args.get("room_type", "")
        rows = db().execute(
            ROOMS + " WHERE " + AVAILABLE + """
              AND (:room_type = '' OR t.name = :room_type COLLATE NOCASE)
              ORDER BY t.nightly_rate_paise, r.number
            """,
            dict(dates, room_type=room_type),
        ).fetchall()
        rooms = [dict(row, quote=pricing(row["nightly_rate_paise"], dates["nights"])) for row in rows]
        return jsonify(stay=dates, rooms=rooms)

    @app.get(API + "/reservations")
    @require_role("guest", "receptionist")
    def reservations():
        query, args = BOOKING_SCOPE[g.user["role"]]
        rows = db().execute(BOOKINGS + query + " ORDER BY b.id DESC", args(g.user)).fetchall()
        return jsonify(reservations=[booking_record(row) for row in rows])

    @app.get(API + "/reservations/<reference>")
    @require_role("guest", "receptionist")
    def confirmation(reference):
        query, args = BOOKING_SCOPE[g.user["role"]]
        joiner = " AND " if query else " WHERE "
        row = db().execute(BOOKINGS + query + joiner + "b.reference = ?",
                           (*args(g.user), reference)).fetchone()
        return jsonify(booking_record(row)) if row else error("Reservation not found.", 404)

    @app.post(API + "/reservations")
    @require_role("guest")
    def reserve():
        data = payload()
        dates = stay(data)
        room_id = data.get("room_id")
        if type(room_id) is not int or not 1 <= room_id <= 2**63 - 1:
            raise ValueError("room_id must be a positive integer.")
        with write_transaction() as connection:
            room = connection.execute(ROOMS + " WHERE r.id = :room_id AND " + AVAILABLE,
                                      dict(dates, room_id=room_id)).fetchone()
            if room is None:
                return error("That room is unavailable for this stay or guest count.", 409)
            quote = pricing(room["nightly_rate_paise"], dates["nights"])
            reference = "HRS-" + secrets.token_hex(10).upper()
            connection.execute("""
                INSERT INTO reservations (
                    reference, guest_id, room_id, check_in, check_out, guests, nights,
                    nightly_rate_paise, subtotal_paise, tax_paise, total_paise
                ) VALUES (
                    :reference, :guest_id, :room_id, :check_in, :check_out, :guests, :nights,
                    :nightly_rate_paise, :subtotal_paise, :tax_paise, :total_paise
                )
                """, dict(dates, **quote, reference=reference, guest_id=g.user["id"], room_id=room_id))
            row = connection.execute(BOOKINGS + " WHERE b.reference = ?", (reference,)).fetchone()
        return jsonify(booking_record(row)), 201, {"Location": f"{API}/reservations/{reference}"}

    @app.post(API + "/reservations/<reference>/cancel")
    @require_role("guest")
    def cancel(reference):
        with write_transaction() as connection:
            row = connection.execute(
                "SELECT * FROM reservations WHERE reference = ? AND guest_id = ?",
                (reference, g.user["id"]),
            ).fetchone()
            if row is None:
                return error("Reservation not found.", 404)
            if row["status"] == "cancelled":
                return jsonify(reference=reference, status="cancelled")
            if row["status"] != "confirmed" or row["check_in"] <= app.config["TODAY"]().isoformat():
                return error("Only confirmed bookings before check-in day can be cancelled.", 409)
            connection.execute("UPDATE reservations SET status = 'cancelled' WHERE id = ?", (row["id"],))
        return jsonify(reference=reference, status="cancelled")

    @app.post(API + "/staff/reservations/<reference>/<action>")
    @require_role("receptionist")
    def staff_transition(reference, action):
        if action not in {"check-in", "check-out"}:
            return error("Unknown reservation action.", 404)
        with write_transaction() as connection:
            row = connection.execute(
                """SELECT b.*, r.status AS room_status FROM reservations b
                   JOIN rooms r ON r.id = b.room_id WHERE b.reference = ?""",
                (reference,),
            ).fetchone()
            if row is None:
                return error("Reservation not found.", 404)

            if action == "check-in":
                today = app.config["TODAY"]().isoformat()
                occupied = connection.execute(
                    "SELECT 1 FROM reservations WHERE room_id = ? AND status = 'checked_in'",
                    (row["room_id"],),
                ).fetchone()
                if (row["status"] != "confirmed" or row["room_status"] != "ready"
                        or not row["check_in"] <= today < row["check_out"] or occupied):
                    return error("Check-in requires a confirmed stay in progress and a ready, vacant room.", 409)
                status = "checked_in"
            else:
                if row["status"] != "checked_in":
                    return error("Only a checked-in reservation can be checked out.", 409)
                status = "checked_out"
                set_room_status(connection, row["room_id"], "cleaning")

            connection.execute("UPDATE reservations SET status = ? WHERE id = ?", (status, row["id"]))
        return jsonify(reference=reference, status=status)

    @app.get(API + "/staff/rooms")
    @require_role("receptionist")
    def staff_rooms():
        rooms = db().execute(ROOMS + " ORDER BY r.number").fetchall()
        return jsonify(rooms=[dict(room) for room in rooms])

    @app.patch(API + "/staff/rooms/<int:room_id>")
    @require_role("receptionist")
    def update_room(room_id):
        status = payload().get("status")
        if status not in ("ready", "cleaning", "maintenance"):
            raise ValueError("Room status must be ready, cleaning or maintenance.")
        if room_id > 2**63 - 1:
            return error("Room not found.", 404)
        with write_transaction() as connection:
            room = connection.execute("SELECT status FROM rooms WHERE id = ?", (room_id,)).fetchone()
            if room is None:
                return error("Room not found.", 404)
            if room["status"] == status:
                return jsonify(id=room_id, status=status)
            occupied = connection.execute(
                "SELECT 1 FROM reservations WHERE room_id = ? AND status = 'checked_in'", (room_id,),
            ).fetchone()
            if occupied:
                return error("Check out the guest before changing the room status.", 409)
            set_room_status(connection, room_id, status)
        return jsonify(id=room_id, status=status)

    return app


BOOKING_SCOPE = {
    "guest": (" WHERE b.guest_id = ?", lambda user: (user["id"],)),
    "receptionist": ("", lambda _user: ()),
}


def set_room_status(connection, room_id, status):
    connection.execute("UPDATE rooms SET status = ? WHERE id = ?", (status, room_id))
    connection.execute(
        "INSERT INTO room_status_history (room_id, status, updated_by) VALUES (?, ?, ?)",
        (room_id, status, g.user["id"]),
    )
