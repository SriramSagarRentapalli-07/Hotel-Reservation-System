# Hotel Reservation System

A Software Engineering PBL prototype for a single hotel. Guests can search four sample rooms, get a stay quote, book, view their confirmation and cancel before check-in day. Receptionists can review reservations, check guests in and out, and manage room readiness.

## Project files

- [Requirements report](docs/Hotel-Reservation-System-SRS.pdf) — 12-page shareable excerpt of the submitted report. The original three opening pages contain student identifiers. The unchanged original is delivered separately for authorized use.
- [Project presentation](docs/Hotel-Reservation-System.pptx) — requirements, design, prototype workflow and testing.
- [Flask application](hotel/__init__.py) and [browser interface](hotel/templates/index.html).
- [SQLite schema and sample rooms](hotel/schema.sql).
- [REST API reference](docs/API.md) and [automated tests](tests/test_hotel.py).

## Run locally

From this folder with Python 3.10 or later:

```sh
python -m venv .venv
```

Activate it with ` .\.venv\Scripts\Activate.ps1 ` in Windows PowerShell or `source .venv/bin/activate` on macOS/Linux. On Windows you can also skip activation and run commands below with `.\.venv\Scripts\python.exe` in place of `python`.

```sh
python -m pip install -r requirements.txt
python -m flask --app hotel init-db
python -m flask --app hotel run
```

Open <http://127.0.0.1:5000/>. For the front desk, create an account locally with `python -m flask --app hotel create-staff`. The command prompts for a name, email and password. Use a made-up email and a local-only password for the demo. Guest accounts can be created in the browser. Starting a new app process signs out active sessions by default. Set `HOTEL_SECRET_KEY` in your local environment to keep the signing key across restarts.

## Five-minute demonstration

1. Search for a two-night Deluxe stay starting tomorrow for two guests. The quote is ₹2,000 per night plus a 10% demo tax, totalling ₹4,400.
2. Create a guest account and reserve room 201. Find its reference and price breakdown under **My reservations**.
3. Run the same search to see room 201 disappear. Cancel the reservation before check-in day and search again to see the room return.
4. For the staff demonstration, create a separate guest reservation starting today. Sign in as the receptionist, check the guest in, and then check out. Verify that the room changes to **cleaning**. Change it to **ready** and search again.

## Run the tests

```sh
python -m unittest discover -s tests -v
```

Each case creates its own temporary database. Coverage includes authorization, CSRF, availability, server-calculated pricing, cancel and room-status transitions, and two clients competing for the same room.

## Implementation decisions and limits

- SQLite keeps the demo self-contained. The report proposes MySQL for deployment. The implementation uses one room per reservation, a single users table with two roles, and snapshots the quoted rate and total on the reservation.
- A stay uses a half-open range. Checkout and the next check-in may share a date. Booking checks and writes run in a single SQLite write transaction. Cleaning and maintenance make a room unbookable until a receptionist marks it ready.
- The price includes an illustrative 10% tax. Discounts, extra charges, real tax rules, deposits and refunds are outside the prototype. All reservations use the pay-at-hotel marker. The app has no payment gateway, card fields or payment credentials.
- The app shows confirmation in the browser. Email receipts, booking edits, manager reports, separate housekeeping and administrator accounts, and external travel integrations are out of scope.
- The front desk uses the server's local date. Check-in is allowed during the booked stay, checkout releases the room to cleaning, and the receptionist handles exceptions such as late departures. Database writes go through the application. SQLite is used for local demonstrations.
- The Flask server is for local development. A live deployment would need production hosting, HTTPS, security and privacy review, monitoring, backups, and acceptance testing. GitHub hosts the source and documents.

## Public submission

Upload the extracted files at the root of your existing public repository. Keep the separate unchanged report private unless you have permission to publish the student names and roll numbers. The report excerpt bundled here starts at the SRS index. Share the public `github.com/<owner>/<repository>` link with your instructor using the provided form.
