import sqlite3
from datetime import UTC, datetime
from pathlib import Path

ESQUEMA = """
create table if not exists personas (
    email text primary key,
    rol text not null check (rol in ('admin', 'ver')),
    agregada text not null
);
create table if not exists puntos (
    id integer primary key,
    lat real not null,
    lng real not null,
    precision_m real,
    bateria integer,
    velocidad_kmh real,
    registrado text not null,
    recibido text not null
);
create index if not exists puntos_registrado on puntos (registrado);
create table if not exists lugares (
    id integer primary key,
    nombre text,
    lat real not null,
    lng real not null,
    ciudad text,
    oculto integer not null default 0,
    creado text not null
);
create table if not exists visitas (
    id integer primary key,
    lugar_id integer not null references lugares (id),
    llegada text not null,
    salida text not null,
    origen text not null check (origen in ('auto', 'manual'))
);
create index if not exists visitas_lugar on visitas (lugar_id);
create table if not exists resenas (
    id integer primary key,
    lugar_id integer not null references lugares (id),
    puntaje integer check (puntaje between 1 and 5),
    texto text not null default '',
    creada text not null
);
create table if not exists fotos (
    id integer primary key,
    lugar_id integer not null references lugares (id),
    archivo text not null unique,
    creada text not null
);
-- Una sola fila: la estadía que se está formando con los últimos puntos.
create table if not exists estadia (
    id integer primary key check (id = 1),
    lat real not null,
    lng real not null,
    n integer not null,
    inicio text not null,
    ultimo text not null,
    visita_id integer
);
create table if not exists ajustes (
    clave text primary key,
    valor text not null
);
"""


def ahora() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def conectar(ruta: Path) -> sqlite3.Connection:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(ruta, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("pragma journal_mode = wal")
    con.execute("pragma foreign_keys = on")
    return con


def preparar(con: sqlite3.Connection, admins: list[str]) -> None:
    con.executescript(ESQUEMA)
    for email in admins:
        con.execute(
            "insert into personas (email, rol, agregada) values (?, 'admin', ?)"
            " on conflict (email) do update set rol = 'admin'",
            (email, ahora()),
        )
    con.execute("insert or ignore into ajustes (clave, valor) values ('compartiendo', '1')")
    con.commit()


def ajuste(con: sqlite3.Connection, clave: str) -> str | None:
    fila = con.execute("select valor from ajustes where clave = ?", (clave,)).fetchone()
    return fila["valor"] if fila else None
