# Hotel Reservation System REST API

Base URL for a local demo is `http://127.0.0.1:5000/api/v1`. Request bodies are JSON objects. Responses are JSON. Use one cookie jar per signed-in user. Get a CSRF token from `GET /session` and pass it in `X-CSRF-Token` on POST, PATCH and DELETE. Login and logout issue a fresh token and session cookie.

| Method and path | Access | Inputs and result |
|---|---|---|
| `GET /session` | Public | 200 with `user` (null if signed out) and `csrf_token`. |
| `POST /guests` | Public + CSRF | `name`, `email`, `password`. Returns the new guest with 201. |
| `POST /session` | Public + CSRF | `email`, `password`. Returns the user and current CSRF token with 200. |
| `DELETE /session` | Public + CSRF | Clears the session and returns `user: null` with a fresh token. |
| `GET /rooms` | Public | Query `check_in`, `check_out`, `guests`, optional `room_type`. Returns `stay` and available `rooms` with quotes. |
| `GET /reservations` | Guest or receptionist | Guest sees their own reservations. Receptionist sees all. |
| `POST /reservations` | Guest + CSRF | `room_id`, `check_in`, `check_out`, `guests`. Returns 201, confirmation and a `Location` header. |
| `GET /reservations/{reference}` | Owning guest or receptionist | Returns the confirmation. |
| `POST /reservations/{reference}/cancel` | Owning guest + CSRF | Cancels a confirmed booking before check-in day. Repeating a completed cancellation returns the cancelled status. |
| `POST /staff/reservations/{reference}/check-in` | Receptionist + CSRF | Checks in a confirmed stay in progress if the room is ready and vacant. |
| `POST /staff/reservations/{reference}/check-out` | Receptionist + CSRF | Checks out an occupied reservation and changes the room to cleaning. |
| `GET /staff/rooms` | Receptionist | Lists physical rooms and operational status. |
| `PATCH /staff/rooms/{room_id}` | Receptionist + CSRF | `status` is `ready`, `cleaning` or `maintenance`. An occupied room cannot change status. |

Dates are `YYYY-MM-DD`, check-in is today or later, stays last 1–30 nights, and guest counts are 1–4 subject to room capacity. For each quote and reservation, financial fields ending in `_paise` are INR minor units. All reservations have payment status `pay_at_hotel`. There are no third-party payment calls.

## Example booking

After registering and signing in, send this body to `POST /api/v1/reservations`. Replace the dates with a current or future stay and use the room ID from the search result.

```json
{
  "room_id": 2,
  "check_in": "2030-06-02",
  "check_out": "2030-06-04",
  "guests": 2
}
```

The confirmation includes a unique `reference`, room and guest details, the dates and night count, `status`, `payment_status`, and rate, subtotal, tax and total. For the seeded Deluxe room, the example returns `total_paise: 440000` for two nights.

Errors contain an `error` property. Common status codes are 400 for invalid input, 401 for invalid credentials or missing sign-in, 403 for missing/invalid CSRF or insufficient role, 404 for an unknown or inaccessible record, 409 for unavailable rooms or invalid transitions, and 503 for a busy database.
