from mongoengine import (
    DateTimeField,
    StringField, EmailField, BooleanField, URLField,
    ListField, EmbeddedDocument, EmbeddedDocumentField, IntField
)
from bson import ObjectId
from django.conf import settings
from .base import Timestamped

class Service(EmbeddedDocument):
    """
    Service embarqué dans Clinic.services (liste).
    - id: string (par défaut un ObjectId hex)
    - id_clinique: string (redondant mais demandé; on le remplira avec str(clinic.id))
    - photo_path: chemin relatif du visuel du service
    """
    id = StringField(required=True, default=lambda: str(ObjectId()))
    id_clinique = StringField(required=False)
    name = StringField(required=True, max_length=150)
    code = StringField(required=True, max_length=80)
    description = StringField(required=False)
    photo_path = StringField(required=False, default="")

    @property
    def photo_url(self):
        if not self.photo_path:
            return None
        return f"{settings.MEDIA_URL}{self.photo_path}"


class Section(EmbeddedDocument):
    """
    Section used for clinic.sections. Expected shape: {"ordre": 1, "titre": "...", "description": "..."}
    """
    # Backwards-compatible fields
    ordre = IntField(required=False)
    titre = StringField(required=False, max_length=200)
    description = StringField(required=False)

    # Preferred structure for sections exposed to the frontend
    id = StringField(required=False)
    label = StringField(required=False, max_length=200)
    locked = BooleanField(required=False, default=False)
    visible = BooleanField(required=False, default=True)


class FaqEntry(EmbeddedDocument):
    """
    FAQ entry used for clinic.faq. Expected shape: {"question": "...", "reponse": "..."}
    """
    question = StringField(required=True)
    reponse = StringField(required=False)

class Clinic(Timestamped):
    STATUS_ACTIVE   = "ACTIVE"
    STATUS_PAUSED   = "PAUSED"
    STATUS_DISABLED = "DISABLED"
    STATUSES = (STATUS_ACTIVE, STATUS_PAUSED, STATUS_DISABLED)

    # Identité
    slug = StringField(required=True, unique=True, max_length=50)
    name = StringField(required=True, max_length=200)
    address = StringField(required=True, max_length=300)
    country = StringField(required=True, max_length=100)
    city = StringField(required=True, max_length=100)
    phone = StringField(max_length=20, required=True)
    urgency_phone = StringField(max_length=20, required=False)
    alwaysUrgency = BooleanField(default=False)
    email = EmailField(required=True, unique=False)
    website = URLField(required=False)

    # Branding & contenus
    primary_color   = StringField(required=False, max_length=20)   # ex: "#1363DF"
    secondary_color = StringField(required=False, max_length=20)
    accent_color    = StringField(required=False, max_length=20)
    slogan          = StringField(required=False, max_length=250)
    subtitle       = StringField(required=False, max_length=300)
    
    date_demande_creation = DateTimeField(required=False)
    date_approbation      = DateTimeField(required=False)

    hero_image_path  = StringField(required=False, default="")
    about_image_path = StringField(required=False, default="")
    about_text       = StringField(required=False)  # texte long
    horaires         = StringField(required=False)  # JSON string ou texte libre (à toi de choisir)

    # Médias existants
    logo_path    = StringField()                     # images/clinics/<id>/logo/<file>
    images_paths = ListField(StringField())          # galerie: liste de chemins relatifs

    # Services (structurés)
    services = ListField(EmbeddedDocumentField(Service))

    # Spécialités
    specialites = ListField(StringField())           # ["Cardiologie", "Pédiatrie", ...]
    # Sections and FAQ are stored as embedded documents (structured JSON objects)
    sections = ListField(EmbeddedDocumentField(Section))   # sections de la clinique (pour affichage sur site)
    faq = ListField(EmbeddedDocumentField(FaqEntry))       # FAQ de la clinique

    # Statut
    is_active = BooleanField(default=True)
    status = StringField(choices=STATUSES, default=STATUS_ACTIVE)

    meta = {
        "collection": "clinics",
        "indexes": [
            {"fields": ["slug"], "unique": True},
            {"fields": ["email"]},
            {"fields": ["name"]},
            {"fields": ["status"]},
            # Index utile pour rechercher par code service à l'intérieur du tableau (si besoin de requêtes avancées)
            # MongoEngine n'ajoute pas d'index sous-docs par défaut; pour des recherches fréquentes sur services.code,
            # mieux vaut dé-normaliser ou créer une collection Service séparée.
        ],
        "ordering": ["-created_at"],
    }

    def __str__(self):
        return f"{self.slug} - {self.name}"

    # URLs calculées
    @property
    def images_urls(self):
        if not self.images_paths:
            return []
        # forcer `/` pour l’URL publique
        return [f"{settings.MEDIA_URL}{p.replace('\\', '/')}" for p in self.images_paths]

    @property
    def logo_url(self):
        if not self.logo_path:
            return None
        return f"{settings.MEDIA_URL}{self.logo_path.replace('\\','/')}"

    @property
    def hero_image_url(self):
        if not self.hero_image_path:
            return None
        return f"{settings.MEDIA_URL}{self.hero_image_path}"

    @property
    def about_image_url(self):
        if not self.about_image_path:
            return None
        return f"{settings.MEDIA_URL}{self.about_image_path}"

    @property
    def is_operational(self):
        return self.status == self.STATUS_ACTIVE