from uuid import uuid4
from locust import HttpUser, task, between

class MedConnectUser(HttpUser):
    wait_time = between(0.2, 0.8)
    headers = {"Accept": "application/vnd.med.v1+json"}

    @task(3)
    def browse_doctors_and_slots(self):
        self.client.get("/doctors", headers=self.headers, name="GET /doctors")
        self.client.get("/slots/", headers=self.headers, name="GET /slots")

    @task(2)
    def test_login_rate_limiting(self):
        # Intentional load for /auth/login endpoint: after 5 successful waiting for 429
        with self.client.post(
            "/auth/login",
            headers=self.headers,
            json={"email": "paci1@medconnect.local", "password": "Patient123!"},
            catch_response=True,
            name="POST /auth/login (rate-limited)",
        ) as response:
            if response.status_code in (200, 429):
                response.success()
            else:
                response.failure(f"Unexpected status code: {response.status_code}")

    @task(1)
    def create_and_book_slot(self):
        doctor_id = str(uuid4())
        patient_id = str(uuid4())
        batch_res = self.client.post(
            "/slots/batch",
            headers=self.headers,
            json={
                "slots": [
                    {
                        "doctor_id": doctor_id,
                        "start_time": "2026-12-20T09:00:00Z",
                        "end_time": "2026-12-20T09:30:00Z",
                    }
                ]
            },
            name="POST /slots/batch",
        )
        if batch_res.status_code == 201:
            slot_id = batch_res.json()[0]["id"]
            with self.client.put(
                f"/slots/{slot_id}/booking",
                headers=self.headers,
                json={"patient_id": patient_id},
                catch_response=True,
                name="PUT /slots/{id}/booking (rate-limited)",
            ) as book_res:
                if book_res.status_code in (200, 429):
                    book_res.success()
                else:
                    book_res.failure(f"Booking failed: {book_res.status_code}")