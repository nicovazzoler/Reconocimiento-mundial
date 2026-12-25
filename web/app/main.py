import sqlite3
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import geocodificar, visitas
from app.config import Config, leer_config
from app.db import ahora, ajuste, conectar, preparar
from app.sesion import COOKIE, DURACION_S, base, dispositivo, firmador, persona_actual, rol_de, solo_admin

ESTATICOS = Path(__file__).parent / "static"
MAX_FOTO_BYTES = 8 * 1024 * 1024
DIAS_PUNTOS = 90
FIRMAS_IMAGEN = {b"\xff\xd8\xff": ".jpg", b"\x89PNG\r\n\x1a\n": ".png"}


def crear_app(config: Config | None = None) -> FastAPI:
    config = config or leer_config()
    app = FastAPI(title="Mapa", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.config = config
    app.state.ruta_db = config.carpeta_datos / "mapa.db"
    app.state.fotos = config.carpeta_datos / "fotos"
    app.state.fotos.mkdir(parents=True, exist_ok=True)
    con = conectar(app.state.ruta_db)
    preparar(con, config.admins)
    con.close()

    _rutas_sesion(app)
    _rutas_ubicacion(app)
    _rutas_lugares(app)
    _rutas_admin(app)

    @app.get("/api/salud")
    def salud() -> dict:
        return {"ok": True}

    @app.get("/")
    def portada() -> FileResponse:
        return FileResponse(ESTATICOS / "index.html", headers={"Cache-Control": "no-cache"})

    app.mount("/", StaticFiles(directory=ESTATICOS), name="estaticos")
    return app


# ---------- sesión ----------


class LoginGoogle(BaseModel):
    credencial: str


class LoginDev(BaseModel):
    email: str


def _abrir_sesion(request: Request, respuesta: Response, con: sqlite3.Connection, email: str) -> dict:
    email = email.strip().lower()
    rol = rol_de(con, email)
    if rol is None:
        raise HTTPException(403, "Ese mail no está en la lista. Pedile acceso a Nico.")
    token = firmador(request.app.state.config.clave_secreta).dumps(email)
    segura = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    respuesta.set_cookie(COOKIE, token, max_age=DURACION_S, httponly=True, secure=segura, samesite="lax")
    return {"email": email, "rol": rol}


def _rutas_sesion(app: FastAPI) -> None:
    @app.get("/api/config")
    def config_publica(request: Request) -> dict:
        c = request.app.state.config
        return {"google_client_id": c.google_client_id, "login_dev": c.login_dev, "titulo": c.titulo}

    @app.post("/api/sesion/google")
    def login_google(datos: LoginGoogle, request: Request, respuesta: Response, con=Depends(base)) -> dict:
        from google.auth.transport import requests as transporte
        from google.oauth2 import id_token

        cid = request.app.state.config.google_client_id
        if not cid:
            raise HTTPException(503, "Falta configurar GOOGLE_CLIENT_ID")
        try:
            info = id_token.verify_oauth2_token(datos.credencial, transporte.Request(), cid)
        except ValueError:
            raise HTTPException(401, "No se pudo verificar la cuenta de Google") from None
        if not info.get("email_verified"):
            raise HTTPException(401, "El mail de Google no está verificado")
        return _abrir_sesion(request, respuesta, con, info["email"])

    @app.post("/api/sesion/dev")
    def login_dev(datos: LoginDev, request: Request, respuesta: Response, con=Depends(base)) -> dict:
        if not request.app.state.config.login_dev:
            raise HTTPException(404)
        return _abrir_sesion(request, respuesta, con, datos.email)

    @app.post("/api/sesion/salir")
    def salir(respuesta: Response) -> dict:
        respuesta.delete_cookie(COOKIE)
        return {"ok": True}

    @app.get("/api/yo")
    def yo(persona: dict = Depends(persona_actual)) -> dict:
        return persona


# ---------- ubicación ----------


def _estadia(con: sqlite3.Connection) -> visitas.Estadia | None:
    f = con.execute("select * from estadia where id = 1").fetchone()
    if f is None:
        return None
    return visitas.Estadia(
        f["lat"],
        f["lng"],
        f["n"],
        datetime.fromisoformat(f["inicio"]),
        datetime.fromisoformat(f["ultimo"]),
        f["visita_id"],
    )


def _guardar_estadia(con: sqlite3.Connection, e: visitas.Estadia) -> None:
    con.execute(
        "insert into estadia (id, lat, lng, n, inicio, ultimo, visita_id) values (1, ?, ?, ?, ?, ?, ?)"
        " on conflict (id) do update set lat = excluded.lat, lng = excluded.lng, n = excluded.n,"
        " inicio = excluded.inicio, ultimo = excluded.ultimo, visita_id = excluded.visita_id",
        (e.lat, e.lng, e.n, e.inicio.isoformat(), e.ultimo.isoformat(), e.visita_id),
    )


def lugar_cercano(con: sqlite3.Connection, lat: float, lng: float) -> int | None:
    mejor, mejor_d = None, visitas.RADIO_MISMO_LUGAR_M
    for f in con.execute("select id, lat, lng from lugares where oculto = 0"):
        d = visitas.distancia_m(lat, lng, f["lat"], f["lng"])
        if d <= mejor_d:
            mejor, mejor_d = f["id"], d
    return mejor


def _poner_nombre(ruta_db: Path, lugar_id: int, lat: float, lng: float) -> None:
    nombre, ciudad = geocodificar.nombre_del_lugar(lat, lng)
    con = conectar(ruta_db)
    try:
        con.execute(
            "update lugares set nombre = coalesce(nombre, ?), ciudad = coalesce(ciudad, ?) where id = ?",
            (nombre, ciudad, lugar_id),
        )
        con.commit()
    finally:
        con.close()


def registrar_punto(
    con: sqlite3.Connection, punto: visitas.Punto, bateria: int | None, velocidad: float | None
) -> int | None:
    """Guarda el punto y actualiza visitas. Devuelve el id de un lugar nuevo, si se creó."""
    con.execute(
        "insert into puntos (lat, lng, precision_m, bateria, velocidad_kmh, registrado, recibido)"
        " values (?, ?, ?, ?, ?, ?, ?)",
        (punto.lat, punto.lng, punto.precision_m, bateria, velocidad, punto.t.isoformat(), ahora()),
    )
    estadia, accion = visitas.procesar(_estadia(con), punto)
    lugar_nuevo = None
    if isinstance(accion, visitas.AbrirVisita):
        lugar_id = lugar_cercano(con, accion.lat, accion.lng)
        if lugar_id is None:
            lugar_id = con.execute(
                "insert into lugares (lat, lng, creado) values (?, ?, ?)",
                (accion.lat, accion.lng, ahora()),
            ).lastrowid
            lugar_nuevo = lugar_id
        visita_id = con.execute(
            "insert into visitas (lugar_id, llegada, salida, origen) values (?, ?, ?, 'auto')",
            (lugar_id, accion.llegada.isoformat(), accion.salida.isoformat()),
        ).lastrowid
        if accion.sigue_ahi and estadia is not None:
            estadia = replace(estadia, visita_id=visita_id)
    elif isinstance(accion, visitas.ExtenderVisita):
        con.execute(
            "update visitas set salida = max(salida, ?) where id = ?",
            (accion.salida.isoformat(), accion.visita_id),
        )
    if estadia is not None:
        _guardar_estadia(con, estadia)
    return lugar_nuevo


def resumen(con: sqlite3.Connection) -> dict:
    """Kilómetros, lugares y ciudades desde el primer punto guardado."""
    km, anterior, primero = 0.0, None, None
    for f in con.execute(
        "select lat, lng, registrado from puntos where coalesce(precision_m, 0) <= ? order by registrado",
        (visitas.PRECISION_MAXIMA_M,),
    ):
        primero = primero or f["registrado"]
        if anterior is not None:
            km += visitas.distancia_m(anterior["lat"], anterior["lng"], f["lat"], f["lng"]) / 1000
        anterior = f
    lugares = con.execute(
        "select count(*) as n, count(distinct ciudad) as ciudades from lugares where oculto = 0"
    ).fetchone()
    return {"km": round(km), "lugares": lugares["n"], "ciudades": lugares["ciudades"], "desde": primero}


def _rutas_ubicacion(app: FastAPI) -> None:
    @app.post("/api/owntracks", dependencies=[Depends(dispositivo)])
    async def owntracks(request: Request, tareas: BackgroundTasks) -> list:
        try:
            datos = await request.json()
        except ValueError:
            raise HTTPException(400, "JSON inválido") from None
        # OwnTracks también manda estados, regiones, etc.: solo interesan las ubicaciones.
        if not isinstance(datos, dict) or datos.get("_type") != "location":
            return []
        try:
            punto = visitas.Punto(
                float(datos["lat"]),
                float(datos["lon"]),
                datetime.fromtimestamp(int(datos["tst"]), UTC),
                float(datos["acc"]) if "acc" in datos else None,
            )
        except (KeyError, TypeError, ValueError):
            raise HTTPException(400, "Faltan lat, lon o tst") from None
        bateria = datos.get("batt") if isinstance(datos.get("batt"), int) else None
        velocidad = datos.get("vel") if isinstance(datos.get("vel"), (int, float)) else None

        ruta_db = request.app.state.ruta_db
        con = conectar(ruta_db)
        try:
            con.execute("begin immediate")
            lugar_nuevo = registrar_punto(con, punto, bateria, velocidad)
            limite = (datetime.now(UTC) - timedelta(days=DIAS_PUNTOS)).isoformat()
            con.execute("delete from puntos where registrado < ?", (limite,))
            con.commit()
        finally:
            con.close()
        if lugar_nuevo is not None and request.app.state.config.geocodificar:
            tareas.add_task(_poner_nombre, ruta_db, lugar_nuevo, punto.lat, punto.lng)
        return []

    @app.get("/api/ahora")
    def ahora_mismo(persona: dict = Depends(persona_actual), con=Depends(base)) -> dict:
        compartiendo = ajuste(con, "compartiendo") == "1"
        if not compartiendo and persona["rol"] != "admin":
            return {"compartiendo": False}
        ultimo = con.execute(
            "select lat, lng, precision_m, bateria, velocidad_kmh, registrado"
            " from puntos order by registrado desc limit 1"
        ).fetchone()
        desde = (datetime.now(UTC) - timedelta(hours=24)).isoformat()
        recorrido = [
            [f["lat"], f["lng"]]
            for f in con.execute(
                "select lat, lng from puntos where registrado >= ? and coalesce(precision_m, 0) <= ?"
                " order by registrado",
                (desde, visitas.PRECISION_MAXIMA_M),
            )
        ]
        lugar = con.execute(
            "select l.id, l.nombre, l.ciudad, v.llegada from estadia e"
            " join visitas v on v.id = e.visita_id join lugares l on l.id = v.lugar_id"
            " where e.id = 1 and l.oculto = 0"
        ).fetchone()
        return {
            "compartiendo": compartiendo,
            "ultimo": dict(ultimo) if ultimo else None,
            "recorrido": recorrido,
            "lugar_actual": dict(lugar) if lugar else None,
            "proximo": ajuste(con, "proximo") or None,
            "resumen": resumen(con),
        }


# ---------- lugares ----------


class LugarNuevo(BaseModel):
    nombre: str = Field(min_length=1, max_length=120)
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class LugarCambio(BaseModel):
    nombre: str | None = Field(default=None, min_length=1, max_length=120)
    oculto: bool | None = None


class ResenaNueva(BaseModel):
    puntaje: int | None = Field(default=None, ge=1, le=5)
    texto: str = Field(default="", max_length=4000)


def _lugar_o_404(con: sqlite3.Connection, lugar_id: int, admin: bool) -> sqlite3.Row:
    f = con.execute("select * from lugares where id = ?", (lugar_id,)).fetchone()
    if f is None or (f["oculto"] and not admin):
        raise HTTPException(404, "No existe ese lugar")
    return f


def _rutas_lugares(app: FastAPI) -> None:
    @app.get("/api/lugares")
    def lugares(persona: dict = Depends(persona_actual), con=Depends(base)) -> list[dict]:
        admin = persona["rol"] == "admin"
        filas = con.execute(
            """
            select l.id, l.nombre, l.ciudad, l.lat, l.lng, l.oculto,
                   count(distinct v.id) as visitas, max(v.salida) as ultima_visita,
                   min(v.llegada) as primera_visita,
                   (select round(avg(puntaje), 1) from resenas r where r.lugar_id = l.id) as puntaje,
                   (select count(*) from fotos f where f.lugar_id = l.id) as fotos,
                   (select min(f.id) from fotos f where f.lugar_id = l.id) as portada
            from lugares l left join visitas v on v.lugar_id = l.id
            where l.oculto = 0 or ?
            group by l.id
            order by ultima_visita desc
            """,
            (admin,),
        )
        return [dict(f) for f in filas]

    @app.get("/api/lugares/{lugar_id}")
    def lugar(lugar_id: int, persona: dict = Depends(persona_actual), con=Depends(base)) -> dict:
        f = _lugar_o_404(con, lugar_id, persona["rol"] == "admin")
        return {
            **dict(f),
            "visitas": [
                dict(v)
                for v in con.execute(
                    "select id, llegada, salida, origen from visitas where lugar_id = ? order by llegada desc",
                    (lugar_id,),
                )
            ],
            "resenas": [
                dict(r)
                for r in con.execute(
                    "select id, puntaje, texto, creada from resenas where lugar_id = ? order by creada desc",
                    (lugar_id,),
                )
            ],
            "fotos": [
                dict(x)
                for x in con.execute(
                    "select id, creada from fotos where lugar_id = ? order by creada desc", (lugar_id,)
                )
            ],
        }

    @app.get("/api/fotos/{foto_id}")
    def foto(
        foto_id: int, request: Request, persona: dict = Depends(persona_actual), con=Depends(base)
    ) -> FileResponse:
        f = con.execute(
            "select f.archivo, l.oculto from fotos f join lugares l on l.id = f.lugar_id where f.id = ?",
            (foto_id,),
        ).fetchone()
        if f is None or (f["oculto"] and persona["rol"] != "admin"):
            raise HTTPException(404)
        return FileResponse(
            request.app.state.fotos / f["archivo"], headers={"Cache-Control": "private, max-age=86400"}
        )

    @app.post("/api/lugares")
    def crear_lugar(datos: LugarNuevo, _=Depends(solo_admin), con=Depends(base)) -> dict:
        lugar_id = lugar_cercano(con, datos.lat, datos.lng)
        if lugar_id is None:
            lugar_id = con.execute(
                "insert into lugares (nombre, lat, lng, creado) values (?, ?, ?, ?)",
                (datos.nombre.strip(), datos.lat, datos.lng, ahora()),
            ).lastrowid
        momento = ahora()
        con.execute(
            "insert into visitas (lugar_id, llegada, salida, origen) values (?, ?, ?, 'manual')",
            (lugar_id, momento, momento),
        )
        con.commit()
        return {"id": lugar_id}

    @app.patch("/api/lugares/{lugar_id}")
    def cambiar_lugar(lugar_id: int, datos: LugarCambio, _=Depends(solo_admin), con=Depends(base)) -> dict:
        _lugar_o_404(con, lugar_id, True)
        if datos.nombre is not None:
            con.execute("update lugares set nombre = ? where id = ?", (datos.nombre.strip(), lugar_id))
        if datos.oculto is not None:
            con.execute("update lugares set oculto = ? where id = ?", (int(datos.oculto), lugar_id))
        con.commit()
        return {"ok": True}

    @app.post("/api/lugares/{lugar_id}/resenas")
    def resenar(lugar_id: int, datos: ResenaNueva, _=Depends(solo_admin), con=Depends(base)) -> dict:
        _lugar_o_404(con, lugar_id, True)
        if datos.puntaje is None and not datos.texto.strip():
            raise HTTPException(422, "Poné un puntaje o un texto")
        rid = con.execute(
            "insert into resenas (lugar_id, puntaje, texto, creada) values (?, ?, ?, ?)",
            (lugar_id, datos.puntaje, datos.texto.strip(), ahora()),
        ).lastrowid
        con.commit()
        return {"id": rid}

    @app.delete("/api/resenas/{resena_id}")
    def borrar_resena(resena_id: int, _=Depends(solo_admin), con=Depends(base)) -> dict:
        con.execute("delete from resenas where id = ?", (resena_id,))
        con.commit()
        return {"ok": True}

    @app.post("/api/lugares/{lugar_id}/fotos")
    async def subir_foto(
        lugar_id: int, archivo: UploadFile, request: Request, _=Depends(solo_admin), con=Depends(base)
    ) -> dict:
        _lugar_o_404(con, lugar_id, True)
        contenido = await archivo.read(MAX_FOTO_BYTES + 1)
        if len(contenido) > MAX_FOTO_BYTES:
            raise HTTPException(413, "La foto pesa más de 8 MB")
        extension = next((ext for firma, ext in FIRMAS_IMAGEN.items() if contenido.startswith(firma)), None)
        if extension is None and contenido[:4] == b"RIFF" and contenido[8:12] == b"WEBP":
            extension = ".webp"
        if extension is None:
            raise HTTPException(415, "Solo JPG, PNG o WEBP")
        nombre = f"{uuid.uuid4().hex}{extension}"
        (request.app.state.fotos / nombre).write_bytes(contenido)
        fid = con.execute(
            "insert into fotos (lugar_id, archivo, creada) values (?, ?, ?)", (lugar_id, nombre, ahora())
        ).lastrowid
        con.commit()
        return {"id": fid}

    @app.delete("/api/fotos/{foto_id}")
    def borrar_foto(foto_id: int, request: Request, _=Depends(solo_admin), con=Depends(base)) -> dict:
        f = con.execute("select archivo from fotos where id = ?", (foto_id,)).fetchone()
        if f is not None:
            con.execute("delete from fotos where id = ?", (foto_id,))
            con.commit()
            (request.app.state.fotos / f["archivo"]).unlink(missing_ok=True)
        return {"ok": True}


# ---------- admin ----------


class PersonaNueva(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)


class Compartir(BaseModel):
    activo: bool


class Proximo(BaseModel):
    texto: str = Field(default="", max_length=120)


def _rutas_admin(app: FastAPI) -> None:
    @app.get("/api/personas")
    def personas(persona: dict = Depends(persona_actual), con=Depends(base)) -> list[dict]:
        if persona["rol"] != "admin":
            raise HTTPException(403)
        return [dict(f) for f in con.execute("select email, rol, agregada from personas order by agregada")]

    @app.post("/api/personas")
    def agregar_persona(datos: PersonaNueva, _=Depends(solo_admin), con=Depends(base)) -> dict:
        con.execute(
            "insert or ignore into personas (email, rol, agregada) values (?, 'ver', ?)",
            (datos.email.strip().lower(), ahora()),
        )
        con.commit()
        return {"ok": True}

    @app.delete("/api/personas/{email}")
    def sacar_persona(email: str, _=Depends(solo_admin), con=Depends(base)) -> dict:
        # Los admins salen de ADMIN_EMAILS, no desde la web: así no te podés dejar afuera.
        con.execute("delete from personas where email = ? and rol = 'ver'", (email.lower(),))
        con.commit()
        return {"ok": True}

    @app.post("/api/compartir")
    def compartir(datos: Compartir, _=Depends(solo_admin), con=Depends(base)) -> dict:
        con.execute("update ajustes set valor = ? where clave = 'compartiendo'", ("1" if datos.activo else "0",))
        con.commit()
        return {"compartiendo": datos.activo}

    @app.post("/api/proximo")
    def proximo(datos: Proximo, _=Depends(solo_admin), con=Depends(base)) -> dict:
        con.execute(
            "insert into ajustes (clave, valor) values ('proximo', ?)"
            " on conflict (clave) do update set valor = excluded.valor",
            (datos.texto.strip(),),
        )
        con.commit()
        return {"proximo": datos.texto.strip() or None}
