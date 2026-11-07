"""UUIDv7: versión correcta, variante RFC y orden por fecha de creación."""

import uuid

from core import ids


def test_es_un_uuid_version_7():
    valor = uuid.UUID(ids.uuid7())
    assert valor.version == 7


def test_usa_la_variante_rfc_4122():
    valor = uuid.UUID(ids.uuid7())
    assert valor.variant == uuid.RFC_4122


def test_dos_llamadas_no_repiten():
    generados = {ids.uuid7() for _ in range(1000)}
    assert len(generados) == 1000


def test_el_orden_del_texto_es_el_orden_de_creacion():
    """La propiedad que justifica v7: ordenar por id es ordenar por fecha."""
    generados = [ids.uuid7() for _ in range(1000)]
    assert generados == sorted(generados)
    assert len(set(generados)) == len(generados)


def test_la_marca_de_tiempo_va_en_los_bits_altos():
    """Los 48 bits altos son milisegundos desde la época Unix."""
    import time

    antes = int(time.time() * 1000)
    valor = uuid.UUID(ids.uuid7())
    despues = int(time.time() * 1000)

    assert antes <= (valor.int >> 80) <= despues
