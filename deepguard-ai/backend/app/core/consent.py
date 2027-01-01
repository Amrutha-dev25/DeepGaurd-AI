"""Which external services may receive something about the current upload.

Nothing may, unless the user named the service for this one request. Keys, settings and
earlier requests never count as consent. Consent for one service says nothing about another.

Two checks use this module. Each caller asks `allowed()` before it builds a request, and the
HTTP clients call `check_request()` for every request they are about to send, so a changed
endpoint or a redirect cannot lead anywhere else.
"""

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from enum import StrEnum
from urllib.parse import urlsplit

from app.core.config import settings


class ExternalService(StrEnum):
    SIGHTENGINE = "sightengine"
    NVIDIA = "nvidia"
    GEMINI = "gemini"
    GROQ = "groq"
    TAVILY = "tavily"


# The only address each service may be reached at. Deliberately not a setting.
ORIGINS: dict[ExternalService, str] = {
    ExternalService.SIGHTENGINE: "https://api.sightengine.com",
    ExternalService.NVIDIA: "https://integrate.api.nvidia.com",
    ExternalService.GEMINI: "https://generativelanguage.googleapis.com",
    ExternalService.GROQ: "https://api.groq.com",
    ExternalService.TAVILY: "https://api.tavily.com",
}


class InvalidConsent(ValueError):
    """The consent of a request cannot be understood, so it is no consent."""


class NotPermitted(Exception):
    """A request to an external service was refused before anything was sent."""


# A context variable belongs to one request: each runs in its own task, and tasks that it
# starts inherit a copy. Code that runs outside a request sees the empty default.
_permitted: ContextVar[frozenset[ExternalService]] = ContextVar("external_services", default=frozenset())


def parse_consent(values: Iterable[str]) -> frozenset[ExternalService]:
    """Read names such as "sightengine,groq". Empty means none. Anything unknown refuses it all."""
    names = [name for value in values if value != "" for name in value.split(",")]
    try:
        return frozenset(ExternalService(name) for name in names)
    except ValueError:
        raise InvalidConsent(
            "external_services must be empty or a comma-separated list of: "
            f"{', '.join(ExternalService)}. The file was not analysed.") from None


@contextmanager
def permit(services: Iterable[ExternalService]) -> Iterator[None]:
    """Allow exactly these services until the block ends. Replaces any earlier permission."""
    chosen = frozenset(services)
    if not all(isinstance(s, ExternalService) for s in chosen):
        raise InvalidConsent("consent must name known services")
    token = _permitted.set(chosen)
    try:
        yield
    finally:
        _permitted.reset(token)


def allowed(service: ExternalService) -> bool:
    return not settings.offline_mode and service in _permitted.get()


def is_official(service: ExternalService, url: str) -> bool:
    """Exactly the service's own HTTPS address, with no user name and no other port."""
    try:
        parts = urlsplit(url)
        official = urlsplit(ORIGINS[service])
        port = parts.port or {"https": 443, "http": 80}.get(parts.scheme)
        return (parts.username is None and parts.password is None
                and (parts.scheme, parts.hostname, port)
                == (official.scheme, official.hostname, official.port or 443))
    except ValueError:
        return False


def check_request(service: ExternalService, url: str) -> None:
    """Raise NotPermitted unless this exact request may be sent now."""
    if settings.offline_mode:
        raise NotPermitted("OFFLINE_MODE is on")
    if service not in _permitted.get():
        raise NotPermitted(f"no consent for {service} in this request")
    if not is_official(service, url):
        raise NotPermitted(f"this is not the official address of {service}")
