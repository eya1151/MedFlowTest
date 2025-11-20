from rest_framework import serializers

class ClinicGalleryImageDeleteSerializer(serializers.Serializer):
    path = serializers.CharField()

    def validate_path(self, value: str):
        v = (value or "").strip()
        # Sécurité basique: on n’autorise que des chemins relatifs “images/clinics/...”
        if not v or ".." in v or not v.startswith("images/clinics/"):
            raise serializers.ValidationError("Chemin d'image invalide.")
        return v
