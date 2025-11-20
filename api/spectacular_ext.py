# api/spectacular_ext.py
from drf_spectacular.extensions import OpenApiAuthenticationExtension

class JWTAuthenticationScheme(OpenApiAuthenticationExtension):
    """
    Décrit l'authentificateur api.auth.JWTAuthentication pour la doc OpenAPI.
    Ceci supprime les warnings "could not resolve authenticator ...".
    """
    target_class = 'api.auth.JWTAuthentication'  # chemin importable
    name = 'BearerAuth'                          # nom du schéma utilisé dans SECURITY
    match_subclasses = True

    def get_security_definition(self, auto_schema):
        # Schéma standard "HTTP Bearer" (JWT)
        return {
            'type': 'http',
            'scheme': 'bearer',
            'bearerFormat': 'JWT',
            'description': 'Bearer JWT access token (Authorization: Bearer <token>)'
        }
