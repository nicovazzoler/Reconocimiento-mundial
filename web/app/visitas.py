"""Detección de paradas: convierte la serie de puntos GPS en visitas a lugares."""

import math
from dataclasses import dataclass, replace
from datetime import datetime

RADIO_PARADA_M = 150
MINUTOS_PARADA = 10
RADIO_MISMO_LUGAR_M = 100
# Con peor precisión que esto el punto no sirve para decidir si te quedaste quieto.
PRECISION_MAXIMA_M = 200


@dataclass(frozen=True)
class Punto:
    lat: float
    lng: float
    t: datetime
    precision_m: float | None = None


@dataclass(frozen=True)
class Estadia:
    lat: float
    lng: float
    n: int
    inicio: datetime
    ultimo: datetime
    visita_id: int | None = None


@dataclass(frozen=True)
class AbrirVisita:
    lat: float
    lng: float
    llegada: datetime
    salida: datetime
    # True si seguís ahí: la visita queda asociada a la estadía actual.
    sigue_ahi: bool


@dataclass(frozen=True)
class ExtenderVisita:
    visita_id: int
    salida: datetime


Accion = AbrirVisita | ExtenderVisita | None


def distancia_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6_371_000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _minutos(desde: datetime, hasta: datetime) -> float:
    return (hasta - desde).total_seconds() / 60


def procesar(estadia: Estadia | None, punto: Punto) -> tuple[Estadia | None, Accion]:
    """Devuelve la estadía actualizada y qué hacer con las visitas.

    En modo "cambios significativos" el celu casi no manda puntos mientras estás quieto:
    el primer punto lejos marca cuándo te fuiste, así que también cuenta como fin de la parada.
    """
    if punto.precision_m is not None and punto.precision_m > PRECISION_MAXIMA_M:
        return estadia, None
    if estadia is None:
        return Estadia(punto.lat, punto.lng, 1, punto.t, punto.t), None
    if punto.t <= estadia.ultimo:
        return estadia, None

    lejos = distancia_m(estadia.lat, estadia.lng, punto.lat, punto.lng) > RADIO_PARADA_M
    if not lejos:
        n = estadia.n + 1
        centro = replace(
            estadia,
            lat=estadia.lat + (punto.lat - estadia.lat) / n,
            lng=estadia.lng + (punto.lng - estadia.lng) / n,
            n=n,
            ultimo=punto.t,
        )
        if centro.visita_id is not None:
            return centro, ExtenderVisita(centro.visita_id, punto.t)
        if _minutos(centro.inicio, punto.t) >= MINUTOS_PARADA:
            return centro, AbrirVisita(centro.lat, centro.lng, centro.inicio, punto.t, True)
        return centro, None

    nueva = Estadia(punto.lat, punto.lng, 1, punto.t, punto.t)
    if estadia.visita_id is not None:
        return nueva, ExtenderVisita(estadia.visita_id, punto.t)
    if _minutos(estadia.inicio, punto.t) >= MINUTOS_PARADA:
        return nueva, AbrirVisita(estadia.lat, estadia.lng, estadia.inicio, punto.t, False)
    return nueva, None
