import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from threading import Barrier

from hotel import create_app


API = "/api/v1"
GUEST = {"name": "Demo Guest", "email": "guest@example.test", "password": "A-local-demo-password"}
STAFF = {"email": "desk@example.test", "password": "A-local-staff-password"}


class HotelTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.today = date(2030, 6, 1)
        self.app = create_app({
            "TESTING": True,
            "DATABASE": str(Path(temporary.name) / "test.sqlite3"),
            "TODAY": lambda: self.today,
        })
        self.client = self.app.test_client()
        self.runner = self.app.test_cli_runner()
        self.assertEqual(self.runner.invoke(args=["init-db"]).exit_code, 0)

    def mutate(self, path, body=None, *, method="POST", client=None):
        client = client or self.client
        token = client.get(API + "/session").json["csrf_token"]
        return client.open(API + path, method=method, json=body, headers={"X-CSRF-Token": token})

    def guest(self, client=None, **details):
        credentials = dict(GUEST, **details)
        self.assertEqual(self.mutate("/guests", credentials, client=client).status_code, 201)
        self.assertEqual(self.mutate("/session", credentials, client=client).status_code, 200)

    def staff(self):
        result = self.runner.invoke(args=[
            "create-staff", "--email", STAFF["email"], "--name", "Demo Desk",
            "--password", STAFF["password"],
        ])
        self.assertEqual(result.exit_code, 0, result.output)
        client = self.app.test_client()
        self.assertEqual(self.mutate("/session", STAFF, client=client).status_code, 200)
        return client

    def book(self, *, client=None, **details):
        data = dict(room_id=2, check_in="2030-06-02", check_out="2030-06-04", guests=2)
        data.update(details)
        return self.mutate("/reservations", data, client=client)

    def search(self, **details):
        query = dict(check_in="2030-06-02", check_out="2030-06-04", guests=2)
        return self.client.get(API + "/rooms", query_string=dict(query, **details))

    def test_home_and_seeded_search(self):
        self.assertIn(b"Find a room", self.client.get("/").data)
        rooms = self.search(room_type="deluxe").json["rooms"]
        self.assertEqual([room["number"] for room in rooms], ["201", "202"])
        self.assertEqual(rooms[0]["quote"]["total_paise"], 440_000)

    def test_invalid_search(self):
        for details in (
            {"check_out": "2030-06-02"}, {"check_in": "2030-05-31"},
            {"check_in": "02/06/2030"}, {"guests": 5}, {"check_out": "2030-08-01"},
        ):
            with self.subTest(details=details):
                self.assertEqual(self.search(**details).status_code, 400)
        self.assertEqual(self.search(room_type="Standard", guests=4).json["rooms"], [])

    def test_authentication_and_csrf(self):
        self.assertEqual(self.client.post(API + "/guests", json=GUEST).status_code, 403)
        self.assertEqual(self.client.get(API + "/reservations").status_code, 401)
        self.guest()
        self.assertEqual(self.mutate("/guests", GUEST).status_code, 409)
        self.assertEqual(self.mutate("/session", dict(GUEST, password="wrong")).status_code, 401)
        self.assertEqual(self.mutate("/session", method="DELETE").status_code, 200)
        self.assertEqual(self.client.get(API + "/reservations").status_code, 401)

    def test_registration_cannot_create_staff(self):
        response = self.mutate("/guests", dict(GUEST, role="receptionist"))
        self.assertEqual(response.json["role"], "guest")
        self.mutate("/session", GUEST)
        self.assertEqual(self.client.get(API + "/staff/rooms").status_code, 403)

    def test_booking_price_confirmation_and_capacity(self):
        self.guest()
        self.assertEqual(self.book(guests=4).status_code, 409)
        self.assertEqual(self.book(guests=True).status_code, 400)
        response = self.book(total_paise=1)
        self.assertEqual(response.status_code, 201)
        record = response.json
        self.assertEqual((record["subtotal_paise"], record["tax_paise"], record["total_paise"]),
                         (400_000, 40_000, 440_000))
        self.assertEqual(record["payment_status"], "pay_at_hotel")
        self.assertEqual(self.client.get(response.headers["Location"]).json, record)
        self.assertNotIn(2, [room["id"] for room in self.search().json["rooms"]])

    def test_overlap_and_back_to_back_bookings(self):
        self.guest()
        self.assertEqual(self.book().status_code, 201)
        self.assertEqual(self.book(check_in="2030-06-03", check_out="2030-06-05").status_code, 409)
        self.assertEqual(self.book(check_in="2030-06-04", check_out="2030-06-05").status_code, 201)

    def test_simultaneous_booking_requests(self):
        self.guest()
        second = self.app.test_client()
        self.guest(client=second, email="other@example.test")
        barrier = Barrier(2)

        def reserve(client):
            barrier.wait(timeout=10)
            return self.book(client=client).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(reserve, (self.client, second)))
        self.assertEqual(sorted(statuses), [201, 409])

    def test_ownership_and_cancellation_reopens_room(self):
        self.guest()
        reference = self.book().json["reference"]
        other = self.app.test_client()
        self.guest(client=other, email="other@example.test")
        path = "/reservations/" + reference
        self.assertEqual(other.get(API + path).status_code, 404)
        self.assertEqual(other.get(API + "/reservations").json, {"reservations": []})
        self.assertEqual(self.mutate(path + "/cancel", client=other).status_code, 404)
        for _ in range(2):
            self.assertEqual(self.mutate(path + "/cancel").json["status"], "cancelled")
        self.assertEqual(self.book().status_code, 201)

    def test_cancellation_cutoff(self):
        self.guest()
        reference = self.book().json["reference"]
        self.today = date(2030, 6, 2)
        self.assertEqual(self.mutate(f"/reservations/{reference}/cancel").status_code, 409)

    def test_front_desk_workflow(self):
        self.guest()
        reference = self.book().json["reference"]
        staff = self.staff()
        path = f"/staff/reservations/{reference}"
        self.assertEqual(self.mutate(path + "/check-in").status_code, 403)
        self.assertEqual(self.mutate(path + "/check-in", client=staff).status_code, 409)
        self.today = date(2030, 6, 2)
        self.assertEqual(self.mutate(path + "/check-in", client=staff).json["status"], "checked_in")
        self.assertEqual(self.mutate("/staff/rooms/2", {"status": "maintenance"},
                                     method="PATCH", client=staff).status_code, 409)
        self.assertEqual(self.mutate(path + "/check-out", client=staff).json["status"], "checked_out")
        self.assertEqual(self.mutate(path + "/check-out", client=staff).status_code, 409)
        rooms = staff.get(API + "/staff/rooms").json["rooms"]
        self.assertEqual(rooms[1]["status"], "cleaning")
        self.assertNotIn(2, [room["id"] for room in self.search().json["rooms"]])
        self.assertEqual(self.mutate("/staff/rooms/2", {"status": "ready"},
                                     method="PATCH", client=staff).status_code, 200)
        self.assertIn(2, [room["id"] for room in self.search().json["rooms"]])

    def test_bad_json_has_a_json_error(self):
        response = self.mutate("/guests", ["unexpected", "array"])
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.json)

    def test_database_setup_preserves_existing_booking(self):
        self.guest()
        reference = self.book().json["reference"]
        self.assertEqual(self.runner.invoke(args=["init-db"]).exit_code, 0)
        self.assertEqual(self.client.get(API + "/reservations").json["reservations"][0]["reference"],
                         reference)


if __name__ == "__main__":
    unittest.main()
