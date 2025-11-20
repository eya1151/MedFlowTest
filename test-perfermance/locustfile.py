from locust import HttpUser, task, between

class MedFlowUser(HttpUser):
    wait_time = between(1, 3)

    def on_start(self):
        """Login pour obtenir le token"""
        response = self.client.post("/api/auth/login/", json={
            "email": "recep@example.com",
            "password": "string"
        })

        if response.status_code == 200:
            self.token = response.json().get("access")
            self.headers = {
                "Authorization": f"Bearer {self.token}"
            }
        else:
            self.headers = {}

    # ==========================
    #       SPRINT 1
    # ==========================

    @task(2)
    def login_user(self):
        self.client.post("/api/auth/login/", json={
            "email": "recep@example.com",
            "password": "string"
        })

    @task(1)
    def create_clinic(self):
        self.client.post("/api/clinics/", json={
            "name": "Clinique Performance Test",
            "address": "Tunis",
            "phone": "71234567"
        }, headers=self.headers)

    @task(1)
    def create_doctor(self):
        self.client.post("/api/doctors/", json={
            "fullname": "Docteur Stress Load",
            "email": "stress.doctor@example.com",
            "password": "string",
            "speciality": "Cardiologie"
        }, headers=self.headers)

    @task(1)
    def create_receptionist(self):
        self.client.post("/api/receptionists/", json={
            "fullname": "Reception Stress",
            "email": "stress.recep@example.com",
            "password": "string"
        }, headers=self.headers)

    @task(1)
    def doctor_schedule(self):
        self.client.post("/api/doctor-schedules/", json={
            "doctor": "6911cf02646b11d2b78523c1",
            "day": "monday",
            "start_time": "08:00",
            "end_time": "16:00"
        }, headers=self.headers)

    # ==========================
    #       SPRINT 2
    # ==========================

    @task(1)
    def create_patient(self):
        self.client.post("/api/patients/", json={
            "fullname": "Patient Test Perf",
            "email": "pat_perf@example.com",
            "password": "string"
        }, headers=self.headers)

    @task(2)
    def create_consultation(self):
        self.client.post("/api/consultations/", json={
            "patient": "6915c3cf4d34d4fe2a20c5fe",
            "doctor": "6911cf02646b11d2b78523c1",
            "date": "2025-01-15",
            "time": "10:00",
            "reason": "Performance Test Load"
        }, headers=self.headers)

    @task(1)
    def update_consultation(self):
        self.client.patch("/api/consultations/6913aeb00a0247da5aadaef0/", json={
            "time": "14:00"
        }, headers=self.headers)

    @task(1)
    def delete_consultation(self):
        self.client.delete("/api/consultations/6913aeb00a0247da5aadaef0/", headers=self.headers)
