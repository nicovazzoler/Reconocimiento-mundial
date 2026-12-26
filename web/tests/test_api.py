from base64 import b64encode
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.config import Config
from app.main import crear_app

ADMIN = "nico@ejemplo.com"
AMIGO = "amigo@ejemplo.com"
DISPOSITIVO = {"Authorization": "Basic " + b64encode(b"celu:clave-larga").decode()}
JPG = b"\xff\xd8\xff\xe0" + b"0" * 100


@pytest.fixture
def app(tmp_path):
    config = Config(
        clave_secreta="test",
        google_client_id=None,
        admins=[ADMIN],
        owntracks_usuario="celu",
        owntracks_clave="clave-larga",
        carpeta_datos=tmp_path,
        login_dev=True,
        geocodificar=False,
        titulo="Test",
    )
    return crear_app(config)


def cliente(app, email=None) -> TestClient:
    c = TestClient(app)
    if email:
        r = c.post("/api/sesion/dev", json={"email": email})
        assert r.status_code == 200, r.text
    c.headers["x-mapa"] = "1"
    return c


def ubicacion(minutos: float, lat=-33.0, lng=-65.0) -> dict:
    tst = int((datetime.now(UTC) - timedelta(hours=2) + timedelta(minutes=minutos)).timestamp())
    return {"_type": "location", "lat": lat, "lon": lng, "tst": tst, "acc": 12, "batt": 80}


def test_sin_sesion_no_se_ve_nada(app):
    c = cliente(app)
    assert c.get("/api/ahora").status_code == 401
    assert c.get("/api/lugares").status_code == 401


def test_quien_no_esta_en_la_lista_no_entra(app):
    r = cliente(app).post("/api/sesion/dev", json={"email": "extrano@ejemplo.com"})
    assert r.status_code == 403


def test_owntracks_pide_clave(app):
    c = cliente(app)
    assert c.post("/api/owntracks", json=ubicacion(0)).status_code == 401
    malo = {"Authorization": "Basic " + b64encode(b"celu:otra").decode()}
    assert c.post("/api/owntracks", json=ubicacion(0), headers=malo).status_code == 401


def test_flujo_completo(app):
    dueno, celu = cliente(app, ADMIN), cliente(app)
    for minutos, lat in [(0, -33.0), (6, -33.0002), (15, -33.0001), (40, -33.05)]:
        r = celu.post("/api/owntracks", json=ubicacion(minutos, lat), headers=DISPOSITIVO)
        assert r.status_code == 200 and r.json() == []
    assert celu.post("/api/owntracks", json={"_type": "status"}, headers=DISPOSITIVO).json() == []

    dueno.post("/api/personas", json={"email": AMIGO})
    amigo = cliente(app, AMIGO)
    ahora = amigo.get("/api/ahora").json()
    assert ahora["ultimo"]["lat"] == -33.05 and ahora["ultimo"]["bateria"] == 80
    assert len(ahora["recorrido"]) == 4
    assert ahora["resumen"]["km"] == 6 and ahora["resumen"]["lugares"] == 1

    lugares = amigo.get("/api/lugares").json()
    assert len(lugares) == 1 and lugares[0]["visitas"] == 1
    lid = lugares[0]["id"]

    assert dueno.patch(f"/api/lugares/{lid}", json={"nombre": "Hostel"}).status_code == 200
    assert dueno.post(f"/api/lugares/{lid}/resenas", json={"puntaje": 4, "texto": "Lindo"}).status_code == 200
    r = dueno.post(f"/api/lugares/{lid}/fotos", files={"archivo": ("t.jpg", JPG, "image/jpeg")})
    assert r.status_code == 200
    detalle = amigo.get(f"/api/lugares/{lid}").json()
    assert detalle["nombre"] == "Hostel" and detalle["resenas"][0]["puntaje"] == 4
    assert amigo.get(f"/api/fotos/{detalle['fotos'][0]['id']}").content == JPG

    # El amigo solo mira.
    assert amigo.post(f"/api/lugares/{lid}/resenas", json={"texto": "x"}).status_code == 403
    assert amigo.post("/api/compartir", json={"activo": False}).status_code == 403


def test_pausar_compartir_oculta_la_ubicacion(app):
    dueno = cliente(app, ADMIN)
    dueno.post("/api/owntracks", json=ubicacion(0), headers=DISPOSITIVO)
    dueno.post("/api/personas", json={"email": AMIGO})
    dueno.post("/api/compartir", json={"activo": False})
    assert cliente(app, AMIGO).get("/api/ahora").json() == {"compartiendo": False}
    assert dueno.get("/api/ahora").json()["ultimo"] is not None


def test_sacar_a_alguien_corta_su_sesion(app):
    dueno = cliente(app, ADMIN)
    dueno.post("/api/personas", json={"email": AMIGO})
    amigo = cliente(app, AMIGO)
    dueno.delete(f"/api/personas/{AMIGO}")
    assert amigo.get("/api/lugares").status_code == 403


def test_admin_sin_encabezado_no_puede_escribir(app):
    dueno = cliente(app, ADMIN)
    del dueno.headers["x-mapa"]
    assert dueno.post("/api/compartir", json={"activo": False}).status_code == 403


def test_foto_que_no_es_imagen_se_rechaza(app):
    dueno = cliente(app, ADMIN)
    lid = dueno.post("/api/lugares", json={"nombre": "Kiosco", "lat": -33, "lng": -65}).json()["id"]
    r = dueno.post(f"/api/lugares/{lid}/fotos", files={"archivo": ("x.jpg", b"<script>", "image/jpeg")})
    assert r.status_code == 415


def test_proximo_destino(app):
    dueno = cliente(app, ADMIN)
    dueno.post("/api/proximo", json={"texto": "Merlo, San Luis"})
    dueno.post("/api/personas", json={"email": AMIGO})
    assert cliente(app, AMIGO).get("/api/ahora").json()["proximo"] == "Merlo, San Luis"
