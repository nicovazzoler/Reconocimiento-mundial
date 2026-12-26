import os
from dataclasses import dataclass
from pathlib import Path


def _lista(valor: str | None) -> list[str]:
    return [x.strip().lower() for x in (valor or "").split(",") if x.strip()]


@dataclass(frozen=True)
class Config:
    clave_secreta: str
    google_client_id: str | None
    admins: list[str]
    owntracks_usuario: str | None
    owntracks_clave: str | None
    carpeta_datos: Path
    login_dev: bool
    geocodificar: bool
    titulo: str


def leer_config() -> Config:
    login_dev = os.environ.get("LOGIN_DEV") == "1"
    clave = os.environ.get("CLAVE_SECRETA")
    if not clave:
        if not login_dev:
            raise RuntimeError("Falta CLAVE_SECRETA en el entorno")
        clave = "solo-para-probar-en-la-pc"
    return Config(
        clave_secreta=clave,
        google_client_id=os.environ.get("GOOGLE_CLIENT_ID") or None,
        admins=_lista(os.environ.get("ADMIN_EMAILS")),
        owntracks_usuario=os.environ.get("OWNTRACKS_USUARIO") or None,
        owntracks_clave=os.environ.get("OWNTRACKS_CLAVE") or None,
        carpeta_datos=Path(os.environ.get("CARPETA_DATOS", "./datos")),
        login_dev=login_dev,
        geocodificar=os.environ.get("GEOCODIFICAR", "1") == "1",
        titulo=os.environ.get("TITULO", "Dónde anda Nico"),
    )
