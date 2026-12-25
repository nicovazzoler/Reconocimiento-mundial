import secrets
import sqlite3
from collections.abc import Iterator

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from itsdangerous import BadSignature, URLSafeTimedSerializer

from app.db import conectar

COOKIE = "sesion"
DURACION_S = 30 * 24 * 3600
_basica = HTTPBasic(auto_error=False)


def firmador(clave: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(clave, salt="sesion")


def base(request: Request) -> Iterator[sqlite3.Connection]:
    con = conectar(request.app.state.ruta_db)
    try:
        yield con
    finally:
        con.close()


def persona_actual(request: Request, con: sqlite3.Connection = Depends(base)) -> dict:
    estado = request.app.state
    token = request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(401, "Sin sesión")
    try:
        email = firmador(estado.config.clave_secreta).loads(token, max_age=DURACION_S)
    except BadSignature:
        raise HTTPException(401, "Sesión vencida") from None
    # Se vuelve a mirar la lista en cada pedido: sacar a alguien le corta el acceso al toque.
    fila = con.execute("select email, rol from personas where email = ?", (email,)).fetchone()
    if fila is None:
        raise HTTPException(403, "No estás en la lista")
    return dict(fila)


def solo_admin(request: Request, persona: dict = Depends(persona_actual)) -> dict:
    if persona["rol"] != "admin":
        raise HTTPException(403, "Solo el dueño puede hacer esto")
    # Un formulario de otro sitio no puede mandar este encabezado sin permiso del navegador.
    if request.headers.get("x-mapa") != "1":
        raise HTTPException(403, "Falta el encabezado de la app")
    return persona


def dispositivo(request: Request, cred: HTTPBasicCredentials | None = Depends(_basica)) -> None:
    config = request.app.state.config
    if not (config.owntracks_usuario and config.owntracks_clave):
        raise HTTPException(503, "OwnTracks no está configurado")
    ok = cred is not None and secrets.compare_digest(
        cred.username.encode(), config.owntracks_usuario.encode()
    ) & secrets.compare_digest(cred.password.encode(), config.owntracks_clave.encode())
    if not ok:
        raise HTTPException(401, "Usuario o clave incorrectos", {"WWW-Authenticate": "Basic"})


def rol_de(con: sqlite3.Connection, email: str) -> str | None:
    fila = con.execute("select rol from personas where email = ?", (email,)).fetchone()
    return fila["rol"] if fila else None
