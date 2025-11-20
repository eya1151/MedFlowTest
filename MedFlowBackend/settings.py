from pathlib import Path
import os, certifi
from dotenv import load_dotenv
import datetime

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent
# === Chargement .env ===
load_dotenv(BASE_DIR / ".env") 

SECRET_KEY = os.getenv("SECRET_KEY")

JWT_ACCESS_TTL = datetime.timedelta(days=30)
JWT_REFRESH_TTL = datetime.timedelta(days=365)

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

#Limites & types (utile pour la validation)
MAX_UPLOAD_SIZE = 10 * 1024 * 1024  # 10 MB
ALLOWED_IMAGE_EXTENSIONS = ['.jpeg', '.png', '.gif','.webp', '.jpg']
ALLOWED_PDF_EXTENSIONS = ['.pdf']

# Quick-start development settings - unsuitable for production
# See https://docs.djangoproject.com/en/4.2/howto/deployment/checklist/


# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = True

ALLOWED_HOSTS = ["*"]


# Application definition

INSTALLED_APPS = [


    #Django default apps
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    
    #API
    'rest_framework',
    "drf_spectacular",
    "corsheaders",  # Pour les erreurs de cors

    
    #Our apps
    "api"
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",  # Pour les erreurs de cors

    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware', 
]

CORS_ALLOWED_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://medflow.localhost:5173"

]

# Utilisation d'un regex pour accepter tous les sous-domaines de medflow.localhost
CORS_ORIGIN_REGEX_WHITELIST = [
    r"^https?://([a-zA-Z0-9-]+)\.medflow\.localhost:5173$"
]

CORS_ALLOW_CREDENTIALS = True

# Pour permettre les cookies avec JWT
CSRF_TRUSTED_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://medflow.localhost:5173"
]


# DEV mode  / pas de HTTPS
SECURE_SSL_REDIRECT = False

APPEND_SLASH = False



ROOT_URLCONF = 'MedFlowBackend.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'MedFlowBackend.wsgi.application'


# Database
# https://docs.djangoproject.com/en/4.2/ref/settings/#databases

# DATABASES = {
#     'default': {
#         'ENGINE': 'django.db.backends.sqlite3',
#         'NAME': BASE_DIR / 'db.sqlite3',
#     }
# }


# Password validation
# https://docs.djangoproject.com/en/4.2/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


# Internationalization
# https://docs.djangoproject.com/en/4.2/topics/i18n/

LANGUAGE_CODE = 'en-us'

TIME_ZONE = 'UTC'

USE_I18N = True

USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/4.2/howto/static-files/

STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'static'

# Default primary key field type
# https://docs.djangoproject.com/en/4.2/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# DRF + OpenAPI/Swagger settings
REST_FRAMEWORK = {
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "api.auth.JWTAuthentication",
        "rest_framework.authentication.SessionAuthentication",
        "rest_framework.authentication.BasicAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",  # Par défaut, toutes les vues nécessitent une authentification
    ],
    # Utiliser un handler d'exception personnalisé pour normaliser les erreurs
    # en un seul champ {"message": "..."}
    "EXCEPTION_HANDLER": "api.middleware.custom_exception_handler",

}
# drf-spectacular settings
SPECTACULAR_SETTINGS = {
    "TITLE": "MedFlow+ API",
    "DESCRIPTION": "Django + MongoDB (MongoEngine) + DRF + Swagger",
    "VERSION": "0.1.0",
     "TAGS": [
        {"name": "Clinics",  "description": "Gestion des cliniques"},
        {"name": "Admins",   "description": "Comptes administrateurs de cliniques"},
        {"name": "Doctors",  "description": "Comptes médecins"},
        {"name": "Receptionists", "description": "Comptes réceptionnistes"},
        {"name": "Users",    "description": "Comptes applicatifs (lecture seule)"},
        {"name": "Patients",    "description": "Comptes patients"},
        {"name": "ClinicRequests",    "description": "Demandes de création de cliniques"},
        {"name": "Services",    "description": "Services médicaux"},
        {"name": "ClinicSchedules",    "description": "Horaires des cliniques"},
        {"name": "Consultations",    "description": "Consultations médicales"},
    ],
    "COMPONENT_SPLIT_REQUEST": True,
    "SERVE_INCLUDE_SCHEMA": False,
    "SECURITY": [{"bearerAuth": []}],
    "SECURITY_SCHEMES": {
        "bearerAuth": {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"},
    },
    "SWAGGER_UI_SETTINGS": {"persistAuthorization": True},
    
}

# ====== MONGOENGINE (ODM) ======
from mongoengine import connect
MONGO_DB = os.getenv("MONGO_DB", "medflow")
MONGO_HOST = os.getenv("MONGO_HOST")

# Option debug temporaire (si toujours échec) : os.getenv("ATLAS_INSECURE") == "1"
INSECURE = os.getenv("ATLAS_INSECURE") == "1"

connect(
    db=MONGO_DB,
    host=MONGO_HOST,
    tls=True,
    tlsCAFile=certifi.where(),
    serverSelectionTimeoutMS=8000,
    **({"tlsAllowInvalidCertificates": True} if INSECURE else {})
)
try:
    from pymongo import MongoClient
    client = MongoClient(MONGO_HOST, tls=True, tlsCAFile=certifi.where(), serverSelectionTimeoutMS=3000)
    client.list_database_names()
    print("✅ Mongo Atlas connected successfully")
except Exception as e:
    print("❌ Mongo Atlas NOT reachable:", e)
    

# ================================
# 📧 EMAIL SMTP PRINCIPAL (Gmail)
# ================================
EMAIL_BACKEND = os.getenv("EMAIL_BACKEND", "django.core.mail.backends.smtp.EmailBackend")
EMAIL_HOST = os.getenv("EMAIL_HOST", "smtp.gmail.com")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", 587))
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER")            # medflow2025@gmail.com (dans .env)
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD")    # mot de passe d'application (dans .env)
EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "True").lower() == "true"
EMAIL_USE_SSL = os.getenv("EMAIL_USE_SSL", "False").lower() == "true"

DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "MedFlow <no-reply@medflow.tn>")

EMAIL_TIMEOUT = int(os.getenv("EMAIL_TIMEOUT", 20))


# ================================
# 📧 MAILTRAP (Fallback auto)
# ================================
MAILTRAP_HOST = os.getenv("MAILTRAP_HOST")
MAILTRAP_PORT = os.getenv("MAILTRAP_PORT")
MAILTRAP_USER = os.getenv("MAILTRAP_USER")
MAILTRAP_PASSWORD = os.getenv("MAILTRAP_PASSWORD")
MAILTRAP_FROM_EMAIL = os.getenv("MAILTRAP_FROM_EMAIL")
MAILTRAP_ENABLED = True  # pour activer/désactiver facilement

CELERY_BROKER_URL = "redis://localhost:6379/0"
CELERY_RESULT_BACKEND = "redis://localhost:6379/1"

CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = "Africa/Tunis"
