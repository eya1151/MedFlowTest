# 🏥 MedFlow+ Backend API

MedFlow+ est une plateforme de gestion pour les cliniques, combinant **gestion opérationnelle** (comptes, agenda, files d’attente, dossiers patients) et **orientation santé** (triage simple avec estimation de pathologies et recommandation de médecins).  
Ce dépôt contient la partie **Backend** développée avec **Django REST Framework** et **MongoDB (MongoEngine)**.

---

## 🚀 Technologies Utilisées

| Technologie | Rôle |
|------------|------|
| **Python 3.12+** | Langage principal |
| **Django 4** | Framework backend |
| **Django REST Framework (DRF)** | APIs REST |
| **MongoDB Atlas + MongoEngine** | Base de données NoSQL |
| **JWT Authentication** | Authentification sécurisée |
| **drf-spectacular** | Documentation OpenAPI / Swagger |

---

## 🏗️ Architecture du Projet
MedFlowBackend/
│
├── api/                           # Application principale (API)
│   ├── models.py                  # Modèles MongoEngine (Clinic, User, Doctor, Patient ...)
│   ├── serializers.py             # Serializers pour convertir Models ↔ JSON
│   ├── views.py                   # ViewSets CRUD (Clinics, Doctors, Patients, Receptionists, Admins)
│   ├── views_auth.py              # Authentification (Login, Refresh Token, Me)
│   ├── auth.py                    # Classe d'authentification JWT (Bearer)
│   ├── jwt_utils.py               # Fonctions de création / validation de tokens JWT
│   └── urls.py                    # Routes liées à l’API
│
├── MedFlowBackend/
│   ├── settings.py                # Configuration Django + MongoDB Atlas
│   └── urls.py                    # Routage principal du projet
│
├── requirements.txt               # Liste des dépendances Python
└── README.md                      # Documentation du projet


---

## 🎯 Vision Fonctionnelle

### 1) Gestion des comptes & rôles
- ✅ **CRUD Clinics**
- ✅ **Users** (admin/doctor/receptionist/patient) : création + lecture
- ✅ **Profils** : `AdminClinic`, `Doctor`, `Receptionist`, `Patient`
- ✅ **Auth JWT** : `/auth/login`, `/auth/refresh`, `/auth/me`
- 🔜 **Permissions par rôle (RBAC)** : sécurisation fine des endpoints

### 2) Patients & Dossier médical (EMR basique)
- ✅ Fiche patient : profil, allergies, antécédents, taille/poids, groupe sanguin
- 🔜 **Consultations** : motif, diagnostic, notes, vitaux (TA, FC, T°, etc.)
- 🔜 **Prescriptions** : traitements (médicament, posologie, durée), export PDF
- 🔜 **Documents** : attachements (analyses, radios) + stockage sécurisé
- 🔜 **Historique** : chronologie de soins / consultations

### 3) Médecins & Agenda
- ✅ Profil médecin : spécialité, bio, salle, durée de consultation
- 🔜 **Disponibilités** / calendrier récurrent
- 🔜 **Rendez-vous** : création, annulation, replanification, statut
- 🔜 **File d’attente** : gestion des patients en salle d’attente
- 🔜 **Rappels** : notifications SMS/Email (rendez-vous demain, no-show)

### 4) Orientation Santé (Triage simple)
- 🔜 **Sélection guidée des symptômes**
- 🔜 **Estimation de 3–5 pathologies probables** (règles simples/ML léger)
- 🔜 **Niveau d’urgence indicatif** (éducatif, non médical)
- 🔜 **Recommandation de médecins** par spécialité (filtre par clinique)

### 5) Administration & Analytics
- 🔜 **Dashboard** : nombre de RDV / service, taux de no-show, durée moyenne
- 🔜 **Exports** : CSV/PDF (patients, RDV, stats)
- 🔜 **Paramétrage clinique** : horaires, jours fériés, templates d’emails

---

## 🔐 Authentification

L'API utilise des tokens **JWT** (Bearer):

- `POST /api/auth/login/` → Obtenir access + refresh token
- `POST /api/auth/refresh/` → Récupérer un nouveau token d’accès
- `GET /api/auth/me/` → Voir le profil connecté


---

## 📦 Installation & Exécution

```bash
git clone https://github.com/DorraBenMimoun/MedFlowBackend.git
cd MedFlowBackend
python -m venv my_env
source my_env/bin/activate  # Windows: my_env\Scripts\activate
pip install -r requirements.txt
python manage.py runserver




