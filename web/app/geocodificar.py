import threading
import time

import requests

# Nominatim (OpenStreetMap) pide identificar la app y no pasar de un pedido por segundo.
URL = "https://nominatim.openstreetmap.org/reverse"
AGENTE = "mapa-viaje/1.0 (app personal autohospedada)"
_candado = threading.Lock()
_ultimo = 0.0


def nombre_del_lugar(lat: float, lng: float) -> tuple[str | None, str | None]:
    """Devuelve (nombre, ciudad) del punto, o (None, None) si no se pudo."""
    global _ultimo
    with _candado:
        espera = 1.1 - (time.monotonic() - _ultimo)
        if espera > 0:
            time.sleep(espera)
        _ultimo = time.monotonic()
        try:
            r = requests.get(
                URL,
                params={"lat": lat, "lon": lng, "format": "jsonv2", "zoom": 18, "accept-language": "es"},
                headers={"User-Agent": AGENTE},
                timeout=8,
            )
            r.raise_for_status()
            datos = r.json()
        except (requests.RequestException, ValueError):
            return None, None

    dir_ = datos.get("address", {})
    ciudad = next((dir_[k] for k in ("city", "town", "village", "municipality", "county") if k in dir_), None)
    nombre = datos.get("name") or " ".join(x for x in (dir_.get("road"), dir_.get("house_number")) if x)
    return (nombre or None), ciudad
