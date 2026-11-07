"""Identificadores de VictorIA: UUIDv7 generados por el cliente.

Auditoría §3.6: «Claves **UUIDv7** generadas por el cliente; `rev` y `deleted_at`
en toda entidad editable, para dejar abierta la puerta a una sync futura.»

Por qué v7 y no v4: los 48 bits altos son la marca de tiempo en milisegundos, así
que los identificadores ordenan por fecha de creación. En una tabla eso significa
que el índice crece al final en vez de repartirse, y que «lo más reciente» es un
`ORDER BY id` sin columna extra.

Python 3.11 no trae `uuid.uuid7()` (llegó en 3.14), así que se implementa aquí.

Dentro del mismo milisegundo, los 12 bits de `rand_a` se usan como contador para
que dos identificadores seguidos sigan ordenando. Sin eso, dos altas en el mismo
milisegundo podrían salir desordenadas y la propiedad de v7 quedaría a medias.
"""

from __future__ import annotations

import secrets
import threading
import time
import uuid

__all__ = ["uuid7"]

_CERROJO = threading.Lock()
_ultimo_ms = -1
_contador = 0
_MAX_CONTADOR = 0xFFF


def uuid7() -> str:
    """Devuelve un UUIDv7 en texto, estrictamente creciente entre llamadas."""
    global _ultimo_ms, _contador

    with _CERROJO:
        ms = time.time_ns() // 1_000_000
        if ms > _ultimo_ms:
            _ultimo_ms = ms
            _contador = 0
        else:
            _contador += 1
            if _contador > _MAX_CONTADOR:
                # Se agotó el contador del milisegundo: se adelanta el reloj un
                # milisegundo en vez de repetir o desordenar.
                _ultimo_ms += 1
                _contador = 0
            ms = _ultimo_ms

        # 48 bits de tiempo | 4 de versión | 12 de contador | 2 de variante | 62 aleatorios
        valor = (
            (ms << 80)
            | (0x7 << 76)
            | (_contador << 64)
            | (0b10 << 62)
            | secrets.randbits(62)
        )

    return str(uuid.UUID(int=valor))
