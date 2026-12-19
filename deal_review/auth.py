"""Application identity boundary, separate from Cloud Run invocation IAM."""

from dataclasses import dataclass
import json
import os
from typing import Callable, Protocol

from .access import ENROLLMENTS

IDENTITY_HEADER = "x-deal-identity"
# Public, deliberately non-secret tokens. Never accepted under K_SERVICE.
DEMO_TOKENS = {
    "demo-north-full": "north-full",
    "demo-north-limited": "north-limited",
    "demo-south-reviewer": "south-reviewer",
    "demo-north-empty": "north-empty",
}


class Authenticator(Protocol):
    def authenticate(self, token: str) -> str | None: ...


class SyntheticAuthenticator:
    def authenticate(self, token: str) -> str | None:
        return DEMO_TOKENS.get(token)


def verify_google(token: str, audience: str) -> dict:
    # Import only for the Google identity mode; the offline suite stays cloud-free.
    from google.auth.transport.requests import Request
    from google.oauth2.id_token import verify_oauth2_token

    return verify_oauth2_token(token, Request(), audience=audience)


@dataclass(frozen=True)
class GoogleAuthenticator:
    audience: str
    subjects: dict[str, str]
    verify: Callable[[str, str], dict] = verify_google

    def authenticate(self, token: str) -> str | None:
        try:
            # The library verifies signature, issuer, audience and expiration.
            # Only the verified subject identifies a user; ignore role/tenant/email claims.
            claims = self.verify(token, self.audience)
            subject = claims.get("sub")
            if not isinstance(subject, str) or not subject:
                return None
            return self.subjects.get(subject)
        except Exception:
            # Fail closed for bad tokens, verifier failures or certificate-fetch outages.
            # Never log credentials, claims or verifier exception contents.
            return None


def _unique_pairs(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate subject mapping")
    return result


def authenticator_from_env(app_mode: str) -> tuple[str, Authenticator]:
    mode = os.getenv("DEAL_AUTH_MODE", "")
    if mode == "synthetic":
        if os.getenv("K_SERVICE") or app_mode != "offline":
            raise RuntimeError("Synthetic authentication is local/offline only")
        return mode, SyntheticAuthenticator()
    if mode == "google":
        audience = os.getenv("DEAL_IDENTITY_AUDIENCE", "").strip()
        try:
            subjects = json.loads(os.getenv("DEAL_IDENTITY_SUBJECTS_JSON", ""), object_pairs_hook=_unique_pairs)
            if (not audience or not isinstance(subjects, dict) or not subjects
                    or any(not isinstance(k, str) or not 1 <= len(k) <= 255 or not k.isascii()
                           or any(c.isspace() for c in k) or not isinstance(v, str)
                           or v not in ENROLLMENTS for k, v in subjects.items())
                    or len(set(subjects.values())) != len(subjects)):
                raise ValueError
        except (ValueError, TypeError):
            raise RuntimeError("Explicit Google audience and unique subject mapping required") from None
        return mode, GoogleAuthenticator(audience, subjects, verify_google)
    raise RuntimeError("Select DEAL_AUTH_MODE=synthetic (local offline) or google explicitly")
