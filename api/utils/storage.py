# api/utils/storage.py
import os, re, uuid
from pathlib import Path
from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.core.exceptions import ValidationError

FS = FileSystemStorage(location=settings.MEDIA_ROOT)
_slug_re = re.compile(r"[^A-Za-z0-9_.-]+")

def _slugify(s: str) -> str:
    s = (s or "").strip().replace(" ", "-")
    return _slug_re.sub("-", s)

def _safe_ext(filename: str) -> str:
    return Path(filename).suffix.lower()

def validate_image_file(upload):
    ext = _safe_ext(upload.name)
    if ext not in settings.ALLOWED_IMAGE_EXTENSIONS:
        raise ValidationError(f"Type de fichier non autorisé: {ext}")
    if upload.size > settings.MAX_UPLOAD_SIZE:
        raise ValidationError("Fichier trop volumineux (> 5MB)")

def build_relative_path(entity: str, clinic_slug: str, filename: str, name: str | None = None) -> str:
    clinic = _slugify(clinic_slug)
    entity = entity.lower()
    ext = _safe_ext(filename)
    base_name = _slugify(name) if name else "file"
    short_code = uuid.uuid4().hex[:8]
    # ⚠️ forcer POSIX (/) même sous Windows
    return (Path("images") / "clinics" / clinic / entity / f"{base_name}_{short_code}{ext}").as_posix()

def save_uploaded_file(upload, entity: str, clinic_slug: str, name: str = None) -> str:
    validate_image_file(upload)
    rel_path = build_relative_path(entity, clinic_slug, upload.name, name=name)
    # Dir POSIX → créer dossier
    abs_dir = (Path(settings.MEDIA_ROOT) / Path(rel_path).parent).resolve()
    abs_dir.mkdir(parents=True, exist_ok=True)
    # Django FS accepte un chemin relatif POSIX; le fichier sera bien écrit
    FS.save(rel_path, upload)
    return rel_path

def delete_file_if_exists(rel_path: str):
    if not rel_path:
        return
    # tolérer les anciens backslashes
    rel_path = rel_path.replace("\\", "/").lstrip("/")
    abs_path = (Path(settings.MEDIA_ROOT) / rel_path).resolve()
    try:
        if abs_path.exists() and abs_path.is_file():
            abs_path.unlink()
    except Exception:
        pass
