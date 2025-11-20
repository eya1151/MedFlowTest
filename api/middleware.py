from rest_framework.views import exception_handler
from rest_framework.response import Response
from typing import Any


# Simple translations mapping (extend as needed)
_TRANSLATIONS = {
	"Enter a valid email address.": "Entrez une adresse e-mail valide.",
	"This field is required.": "Ce champ est requis.",
	"Invalid token.": "Jeton invalide.",
	"Not found.": "Introuvable.",
}


def _translate(msg: str) -> str:
	"""Return a French translation if known, otherwise return original."""
	return _TRANSLATIONS.get(msg, msg)


def _extract_first_message(data: Any) -> str:
	"""Extract a single human message from DRF error detail structures.

	Picks the first string it finds in nested dict/list structures and
	returns a translated version when available.
	"""
	# dict: iterate keys in insertion order and return the first message found
	if isinstance(data, dict):
		for _, v in data.items():
			if isinstance(v, (list, tuple)) and v:
				first = v[0]
				if isinstance(first, (str,)):
					return _translate(first)
				return _extract_first_message(first)
			if isinstance(v, dict):
				return _extract_first_message(v)
			if isinstance(v, str):
				return _translate(v)
	# list/tuple: take first element
	if isinstance(data, (list, tuple)) and data:
		first = data[0]
		if isinstance(first, str):
			return _translate(first)
		return _extract_first_message(first)
	# string: translate
	if isinstance(data, str):
		return _translate(data)

	# fallback
	return "Une erreur est survenue."


def custom_exception_handler(exc, context):
	"""Custom DRF exception handler that returns a single 'message' field.

	It delegates to DRF's default handler then normalizes the response body to:
	  {"message": "..."}

	The message is translated to French when a known built-in English message
	is encountered. Unknown messages are returned as-is.
	"""
	# Let DRF build the default response first
	response = exception_handler(exc, context)
	if response is None:
		return response

	try:
		message = _extract_first_message(response.data)
	except Exception:
		message = "Une erreur est survenue."

	return Response({"message": message}, status=response.status_code)

