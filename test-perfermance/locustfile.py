from locust import HttpUser, task, between
import random
import string


# ==========================
#   Helpers
# ==========================

def rand_slug(k: int = 8) -> str:
    return "".join(random.choices(string.ascii_lowercase, k=k))


def rand_email(prefix: str = "user") -> str:
    return f"{prefix}_{rand_slug(6)}@example.com"


# ID d'une clinique EXISTANTE dans ta base
# 👉 remplace par un vrai ObjectId de ta collection clinics
CLINIC_ID = "6911ce95646b11d2b78523bd"
DOCTOR_ID = "6911cf02646b11d2b78523c1"     
PATIENT_ID = "6915c3cf4d34d4fe2a20c5fe"    


class MedFlowUser(HttpUser):
    """
    Scénario :
      - login superadmin
      - tester le login
      - créer des cliniques
      - créer docteur / réceptionniste / patient via UserAccount
    """
    host = "http://127.0.0.1:8000"
    wait_time = between(1, 2)

    # ==========================
    #   SETUP : LOGIN
    # ==========================

    def on_start(self):
        """Login SUPERADMIN pour récupérer le token JWT."""
        res = self.client.post(
            "/api/auth/super-login/",
            json={
                "email": "superadmin@example.com", 
                "password": "string",             
            },
        )

        if res.status_code == 200:
            token = res.json().get("access")
            self.headers = {"Authorization": f"Bearer {token}"}
            print("LOGIN OK")
        else:
            self.headers = {}
            print("LOGIN FAIL:", res.status_code, res.text)

    # ==========================
    #   1) LOGIN
    # ==========================

    @task(2)
    def test_login(self):
        """Test simple du login superadmin (charge sur l’auth)."""
        self.client.post(
            "/api/auth/super-login/",
            json={
                "email": "superadmin@example.com",
                "password": "string",
            },
        )

    # ==========================
    #   2) CRÉATION CLINIC
    # ==========================

    @task(1)
    def create_clinic(self):
        """Créer une clinique – nécessite SUPERADMIN (IsSuperAdmin)."""
        slug = rand_slug()

        payload = {
            "slug": slug,
            "name": f"Clinique {slug}",
            "address": "Centre Urbain Nord",
            "country": "Tunisie",
            "city": "Tunis",
            "phone": "71234567",
            "email": rand_email("clinic"),
        }

        res = self.client.post(
            "/api/clinics/",
            json=payload,
            headers=self.headers,
        )

        if res.status_code >= 400:
            print("CREATE CLINIC ERROR:", res.status_code, res.text)
    # ==========================
    #   3) CRÉATION DOCTOR
    # ==========================

    @task(1)
    def create_doctor(self):
        """
        Création d’un docteur via DoctorCreateUpdateSerializer.
        On envoie uniquement les champs acceptés + clinic_id.
        """
        email = rand_email("doctor")

        res_doc = self.client.post(
            "/api/doctors/",
            json={
                "email": email,
                "full_name": "Dr Perf " + rand_slug(4),
                "phone": "55443322",
                "specialite": "Cardiologie",
                "bio": "Test charge perf",
                "numero_salle": "A12",
                "duree_consultation": 20,
                "tarif_consultation": 40000,
                "clinic_id": CLINIC_ID,   # ✅ important : vient du mixin ClinicIdRequiredMixin
            },
            headers=self.headers,
        )

        if res_doc.status_code != 201:
            print("CREATE DOCTOR ERROR:", res_doc.status_code, res_doc.text)

    # ==============================
    #   4) CRÉATION RECEPTIONNISTE
    # ==============================
    @task(1)
    def create_receptionist(self):
        """
        Création d’un réceptionniste via ReceptionistCreateUpdateSerializer.
        → POST //api/receptionists/
        """
        email = rand_email("recep")

        payload = {
            "email": email,
            "full_name": "Recep Perf " + rand_slug(4),
            "phone": "22334455",
            "clinic_id": CLINIC_ID
            # pas de photo ici → test JSON simple
        }

        res = self.client.post(
            "/api/receptionists/",
            json=payload,
            headers=self.headers,
        )

        if res.status_code != 201:
            print("CREATE RECEPTIONIST ERROR:", res.status_code, res.text)
    # ==========================
    #   5) CRÉATION PATIENT
    # ==========================
    @task(1)
    def create_patient(self):
        """
        Création d’un patient via PatientCreateUpdateSerializer.
        → POST //api/patients/
        """
        email = rand_email("patient")

        payload = {
            "email": email,
            "full_name": "Patient Perf " + rand_slug(4),
            "phone": "22113344",
            "clinic_id": CLINIC_ID,  # ⭐ obligatoire via ClinicIdRequiredMixin

            # --- Champs Patient obligatoires ---
            "date_naissance": "1998-07-15",  # format ISO YYYY-MM-DD

            # --- Champs facultatifs ---
            "adresse": "Ariana",
            "genre": "FEMME",
            "blood_type": "A+",
            "allergies": ["pollen"],
            "chronic_diseases": ["diabete"],
            "height_cm": 165,
            "weight_kg": 60
        }

        res = self.client.post(
            "/api/patients/",
            json=payload,
            headers=self.headers,
        )

        if res.status_code != 201:
            print("CREATE PATIENT ERROR:", res.status_code, res.text)
    # ==============================
    #   6) CRÉATION CONSULTATION
    # ==============================
    @task(2)
    def create_consultation(self):
        """
        Création d’une consultation via ConsultationCreateUpdateSerializer.
        → POST //api/consultations/
        """
        payload = {
            "date": "2025-01-15",
            "heure_debut": "10:00",
            # heure_fin optionnelle → sera calculée automatiquement
            "diagnostique": "Test charge perf",
            "ordonnance": "Repos 2 jours",

            # IDs EXISTANTS dans ta base
            "doctor": DOCTOR_ID,
            "patient": PATIENT_ID
        }

        res = self.client.post(
            "/api/consultations/",
            json=payload,
            headers=self.headers,
        )

        if res.status_code != 201:
            print("CREATE CONSULTATION ERROR:", res.status_code, res.text)
    # ==========================
    #   7) CRÉATION SCHEDULE
    # ==========================
    @task(1)
    def create_doctor_schedule(self):
        """
        Test création d’un DoctorSchedule.
        → POST //api/doctor-schedules/
        """
        payload = {
            "doctor": DOCTOR_ID,
            "weekday": random.randint(0, 6),   # jour aléatoire
            "slots": [
                {"start": "08:00", "end": "12:00"},
                {"start": "13:00", "end": "17:00"}
            ]
        }

        res = self.client.post(
            "/api/doctor-schedules/",
            json=payload,
            headers=self.headers,
        )

        if res.status_code not in (200, 201):
            print("CREATE SCHEDULE ERROR:", res.status_code, res.text)
