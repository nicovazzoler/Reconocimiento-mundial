from datetime import UTC, datetime, timedelta

from app.visitas import AbrirVisita, ExtenderVisita, Punto, procesar

T0 = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)
# ~0,001° de latitud son unos 111 m.
CASA = (-33.0, -65.0)
LEJOS = (-33.02, -65.0)


def p(minutos: float, lugar=CASA, dlat=0.0, precision=10.0) -> Punto:
    return Punto(lugar[0] + dlat, lugar[1], T0 + timedelta(minutes=minutos), precision)


def correr(puntos):
    estadia, acciones = None, []
    for punto in puntos:
        estadia, accion = procesar(estadia, punto)
        if isinstance(accion, AbrirVisita) and accion.sigue_ahi:
            estadia = estadia.__class__(**{**estadia.__dict__, "visita_id": 1})
        acciones.append(accion)
    return estadia, acciones


def test_paso_rapido_no_es_visita():
    _, acciones = correr([p(0), p(3), p(6, LEJOS)])
    assert all(a is None for a in acciones)


def test_quedarse_abre_una_sola_visita_y_la_extiende():
    _, acciones = correr([p(0), p(5, dlat=0.0005), p(12), p(20), p(30, LEJOS)])
    abiertas = [a for a in acciones if isinstance(a, AbrirVisita)]
    assert len(abiertas) == 1 and abiertas[0].sigue_ahi
    assert abiertas[0].llegada == T0
    assert isinstance(acciones[-1], ExtenderVisita)
    assert acciones[-1].salida == T0 + timedelta(minutes=30)


def test_modo_significativo_la_salida_cierra_la_parada():
    # Quieto no manda nada: el siguiente punto llega recién cuando te vas.
    _, acciones = correr([p(0), p(90, LEJOS)])
    assert acciones[-1] == AbrirVisita(CASA[0], CASA[1], T0, T0 + timedelta(minutes=90), False)


def test_punto_impreciso_no_cuenta():
    estadia, acciones = correr([p(0), p(15, LEJOS, precision=900)])
    assert acciones == [None, None]
    assert estadia.lat == CASA[0]


def test_punto_viejo_o_repetido_se_ignora():
    estadia, acciones = correr([p(0), p(20), p(5, LEJOS)])
    assert acciones[-1] is None
    assert estadia.lat == CASA[0]


def test_nombre_del_lugar_lee_la_respuesta(monkeypatch):
    from app import geocodificar

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"name": "", "address": {"road": "Av. del Sol", "house_number": "120", "town": "Merlo"}}

    monkeypatch.setattr(geocodificar.requests, "get", lambda *a, **k: Resp())
    monkeypatch.setattr(geocodificar, "_ultimo", 0.0)
    assert geocodificar.nombre_del_lugar(-32.3, -65.0) == ("Av. del Sol 120", "Merlo")
