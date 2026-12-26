# Mapa del viaje (versión web rápida)

Web privada para que la gente que elijas vea dónde estás y los lugares que visitaste, con tus reseñas y fotos de tickets. Es la versión chica de Reconocimiento mundial, pensada para andar ya; la app nativa del plan de `docs/` sigue siendo el objetivo largo.

## Cómo funciona

```
Celu (OwnTracks) ──HTTPS + usuario/clave──▶ /api/owntracks ──▶ SQLite (puntos, lugares, visitas)
                                                                   │
Navegador de tus amigos ──login con Google──▶ /api/ahora, /api/lugares ◀┘
```

- **Ubicación:** la manda OwnTracks en segundo plano. Una página web no puede leer el GPS con el celu bloqueado.
- **Lugares visitados:** si te quedás 10 minutos o más en un radio de 150 m, se guarda una visita. Si ya había un lugar a menos de 100 m, se suma ahí; si no, se crea uno y se le pone nombre con OpenStreetMap (Nominatim).
- **Acceso:** login con Google contra una lista de mails. Los mails de `ADMIN_EMAILS` editan; los que agregás desde Ajustes solo miran. Sacar a alguien le corta el acceso al instante.
- **Fotos:** se achican a 1600 px en el navegador antes de subir, y así pierden los datos EXIF (ubicación incluida). Solo las ve quien tiene sesión.
- **Pausa:** desde Ajustes podés dejar de mostrar tu ubicación sin apagar OwnTracks. Los lugares siguen visibles.
- Los puntos crudos se borran a los 90 días. Lugares, visitas, reseñas y fotos quedan.

## Probar en la PC

```
cd web
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pytest
LOGIN_DEV=1 ADMIN_EMAILS=vos@gmail.com OWNTRACKS_USUARIO=celu OWNTRACKS_CLAVE=prueba uvicorn app.asgi:app --reload
```

Con `LOGIN_DEV=1` aparece un campo para entrar con cualquier mail de la lista, sin Google. Nunca va en el servidor.

Para simular el celu:

```
curl -u celu:prueba -H 'content-type: application/json' \
  -d '{"_type":"location","lat":-32.35,"lon":-65.01,"tst":'"$(date +%s)"',"acc":10,"batt":80}' \
  localhost:8000/api/owntracks
```

## Subir al VPS

Igual que Kioskardo: Docker en el VPS, escuchando solo en `127.0.0.1:8083`, y el túnel de Cloudflare publica el subdominio.

1. En el VPS: crear `/srv/mapa/.env` a partir de `despliegue/.env.ejemplo`.
2. Desde la PC: `sh web/despliegue/subir.sh`.
3. En Cloudflare, en el mismo túnel de Kioskardo: hostname `mapa.vazzoler.com.ar` → `http://localhost:8083`.
4. En Google Cloud, en el cliente OAuth web: agregar `https://mapa.vazzoler.com.ar` como origen de JavaScript autorizado.

Los datos viven en `/srv/mapa/datos` (`mapa.db` y `fotos/`).

## Configurar OwnTracks en el celu

1. Instalar OwnTracks (Play Store o App Store).
2. Preferencias → Conexión: modo **HTTP**, URL `https://mapa.vazzoler.com.ar/api/owntracks`, usuario y clave los de `OWNTRACKS_USUARIO` y `OWNTRACKS_CLAVE`.
3. Permiso de ubicación **"Todo el tiempo"**.
4. Modo de monitoreo **Significativo**: gasta poca batería y manda un punto cuando te movés unos cientos de metros. Si querés ver el recorrido más fino un rato, pasalo a **Moverse** y volvé.
5. Android: en Ajustes del celu → Batería, sacar a OwnTracks de la optimización, si no el sistema la duerme.
6. En la app, el botón de subir manda tu ubicación al toque: sirve para probar que llega.
