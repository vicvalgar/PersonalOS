#!/usr/bin/env python3
"""Datos de ejemplo para VictorIA: un grupo de Gastos y tres artículos del Lector.

    python scripts/datos_de_ejemplo.py                  # directorio temporal nuevo
    python scripts/datos_de_ejemplo.py --dir ./ejemplo  # un directorio que elijas

Para qué sirve: Gastos y Lector están construidos y vacíos, y una pantalla vacía
no dice si el módulo sirve. Esto los llena con datos de ejemplo para poder
mirarlos antes de decidir si se aparcan.

Tres reglas que este script cumple, y conviene saberlas antes de correrlo:

  - **Nunca toca el directorio de datos real** (`VICTORIA_DATA_DIR`, o `./data`).
    Si el destino resuelto es ése, o algo dentro de él, se niega y no escribe
    nada.
  - **No arranca el servidor.** Al final imprime el comando exacto y las dos
    URL; el servidor lo arranca quien lo quiera mirar.
  - **Es idempotente por «ya está»**: si el grupo y los artículos ya están en esa
    base, no se vuelven a sembrar ni se duplican. No se reemplaza nada, porque
    los gastos del ejemplo están cerrados y el módulo prohíbe borrar un gasto
    cerrado: reemplazar exigiría reabrirlos, que es el camino de corregir un
    dato real, no el de repetir un ejemplo.

El esquema no se escribe aquí: se pide al registro de módulos y a `core.db`, que
es lo mismo que hace la app al arrancar. Si un módulo cambia sus tablas, el
ejemplo lo sigue sin tocar este archivo.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from core import config as cfg  # noqa: E402
from core import db  # noqa: E402
from core import router as rt  # noqa: E402
from core.money import a_centimos  # noqa: E402
from modules import registry  # noqa: E402
from modules.finance import service as fin  # noqa: E402
from modules.reader import service as lectura  # noqa: E402

# --- El ejemplo de Gastos ----------------------------------------------------
#
# Un piso con cuatro personas, cuatro gastos repartidos de forma desigual y una
# liquidación ya hecha. Los importes son texto con coma decimal, como los escribe
# una persona: `core.money` los convierte a unidades menores y el módulo comprueba
# que cada reparto sume exactamente el importe del gasto (S2). Si un número de
# aquí no cuadra, el módulo lo rechaza y el script falla: el ejemplo se arregla,
# no la invariante.

GRUPO = "Piso de la calle Mayor"
PERSONAS = ("Ana", "Bruno", "Carla", "Diego")

# (clave, días atrás, quién pagó, importe, concepto, {persona: parte})
GASTOS = (
    (
        "ejemplo:supermercado",
        24,
        "Ana",
        "120,00",
        "Compra del mes en el supermercado",
        {"Ana": "40,00", "Bruno": "35,00", "Carla": "25,00", "Diego": "20,00"},
    ),
    (
        "ejemplo:luz-y-agua",
        17,
        "Bruno",
        "90,00",
        "Luz y agua del trimestre",
        {"Ana": "30,00", "Bruno": "20,00", "Carla": "25,00", "Diego": "15,00"},
    ),
    (
        "ejemplo:cumpleanos",
        9,
        "Diego",
        "60,00",
        "Cena del cumpleaños de Carla",
        # Carla no paga su parte: la invitaron. Un reparto con un cero es válido.
        {"Ana": "15,00", "Bruno": "15,00", "Carla": "0,00", "Diego": "30,00"},
    ),
    (
        "ejemplo:limpieza",
        3,
        "Carla",
        "24,00",
        "Productos de limpieza",
        {"Ana": "6,00", "Bruno": "6,00", "Carla": "6,00", "Diego": "6,00"},
    ),
)

# (de, a, días atrás, importe, nota). La nota es lo que distingue esta
# liquidación de cualquier otra: la tabla no tiene clave natural y no se inventa.
LIQUIDACION = ("Diego", "Ana", 6, "10,00", "Bizum de la cena, a cuenta")

# --- El ejemplo del Lector ---------------------------------------------------
#
# Tres artículos con texto propio, escrito para esto: nada copiado y nada traído
# de la red, así que no hay licencia que revisar. Cada uno tiene párrafos de
# verdad, que es lo que hace falta para leer y para escuchar.

FUENTE_ARTICULO = "artículo · cuaderno propio"

ARTICULOS = (
    {
        "titulo": "El cuaderno que no se termina",
        "parrafos": (
            "Hay cuadernos que se compran con una idea y se abandonan con otra. "
            "El mío tiene las primeras veinte páginas escritas con una letra que "
            "ya no reconozco del todo, y el resto en blanco, esperando algo que "
            "nunca llegó a tener nombre.",
            "Al principio pensé que el problema era el cuaderno: demasiado grande, "
            "demasiado caro, con una tapa que pedía a gritos un contenido a su "
            "altura. Compré otro más pequeño y más barato. Le pasó lo mismo en "
            "menos tiempo.",
            "Después pensé que el problema era el método. Probé escribir a mano "
            "todas las mañanas, anotar una sola frase por día, numerar las páginas "
            "antes de usarlas. Cada método funcionó una semana, que es lo que tarda "
            "en gastarse la novedad.",
            "Ahora creo que el problema es la idea de terminar. Un cuaderno no se "
            "termina como se termina un formulario: se va llenando de cosas que no "
            "tienen entre sí más relación que el hecho de haber pasado por la misma "
            "mano.",
            "Lo que sí funciona, y lo digo sin ninguna autoridad, es dejar el "
            "cuaderno abierto en un lugar donde uno lo vea sin buscarlo. Sobre la "
            "mesa de la cocina, por ejemplo, entre la sal y las llaves. La mitad de "
            "lo que tengo escrito ahí empezó como una anotación de treinta segundos "
            "mientras esperaba que hirviera el agua.",
            "El cuaderno sigue sin terminarse. Ya no me parece un fracaso: me "
            "parece el estado normal de las cosas que se usan.",
        ),
    },
    {
        "titulo": "Caminar sin destino",
        "parrafos": (
            "Salir a caminar sin destino es una práctica que se aprende y se olvida "
            "con la misma facilidad. La ciudad empuja en la dirección contraria: "
            "cada esquina tiene una parada, cada parada un horario, cada horario una "
            "promesa de llegar a tiempo a algún sitio.",
            "El primer kilómetro cuesta, y no por el esfuerzo físico. Cuesta porque "
            "la cabeza sigue yendo a la reunión de mañana, a la respuesta que no se "
            "dio, a la lista de cosas que se acumulan en la puerta del refrigerador.",
            "Al segundo kilómetro pasa algo que no sé explicar sin grandilocuencia: "
            "el paso se ordena solo. Las piernas encuentran un ritmo y la respiración "
            "lo acompaña, y por un rato uno es solamente alguien que camina por una "
            "calle que no conoce.",
            "Conviene no llevar el teléfono en la mano. No hace falta dejarlo en "
            "casa; basta con que esté en el bolsillo del abrigo y no en la palma. Esa "
            "distancia mínima es la que separa mirar la calle de mirar una pantalla "
            "que habla de la calle.",
            "Las mejores caminatas que recuerdo terminaron en un banco. No en un "
            "mirador ni en un monumento: en un banco cualquiera, mirando pasar gente "
            "que sí tenía un destino, con la sensación absurda y agradable de estar "
            "haciendo algo importante sin hacer nada.",
            "Después se vuelve. Se vuelve más despacio, por otro camino si es "
            "posible, y con la impresión de que la ciudad es un poco más grande que "
            "antes.",
        ),
    },
    {
        "titulo": "La luz de las cuatro de la tarde",
        "parrafos": (
            "Hay una luz que dura media hora y que no tiene nombre en ninguna "
            "paleta. Llega a media tarde, cuando el sol ya bajó lo suficiente para "
            "dejar de ser un punto en el cielo y empezar a ser una dirección.",
            "En esa luz las paredes de ladrillo se vuelven naranjas y las sombras se "
            "estiran hacia el este como si tuvieran prisa. Las cosas que uno mira "
            "todos los días, la reja, el árbol de la vereda, la ropa tendida, "
            "aparecen con un contorno que no tenían a mediodía.",
            "Los pintores la conocen y la persiguen. Los fotógrafos la llaman hora "
            "dorada y salen a la calle con el mismo apuro. Los demás la atravesamos "
            "sin mirarla, de camino a otra parte, con la cabeza en cualquier cosa "
            "menos en la luz que nos está tocando la cara.",
            "Me gusta porque no se puede guardar. Una foto la detiene, pero lo que "
            "se detiene es la forma, no el efecto: la foto no devuelve el calor que "
            "hacía ni el olor a pasto recién cortado ni el ruido de una puerta que se "
            "cierra en algún patio.",
            "También me gusta porque es breve. Si durara dos horas sería un clima y "
            "no un acontecimiento. Lo que tiene de valioso es exactamente lo que "
            "tiene de efímero, y eso es una lección que uno no aprende de una vez.",
            "Cuando la luz se va, la tarde sigue. Pero queda por un rato esa "
            "sensación de haber visto algo que no vuelve, y conviene no "
            "desaprovecharla: es la misma sensación con la que se cierra un buen "
            "libro, o se termina una conversación que valía la pena.",
        ),
    },
)

TITULOS = tuple(articulo["titulo"] for articulo in ARTICULOS)


# --- La base ----------------------------------------------------------------

@contextmanager
def _conexion(ruta: Path):
    """Abre, entrega y cierra: el mismo patrón que la app, una conexión por uso."""
    conn = db.conectar(ruta)
    try:
        yield conn
    finally:
        conn.close()


def _tablas(ruta: Path, config) -> list[str]:
    """El esquema de la app, pedido al registro de módulos.

    No hay DDL escrito a mano aquí a propósito: el registro es la única lista de
    tablas que la app conoce, y una copia acabaría diciendo otra cosa.
    """
    modulos = registry.construir(lambda: _conexion(ruta), config)
    return registry.tablas_de(modulos) + rt.TABLAS


def _fecha(dias_atras: int) -> str:
    """Una fecha del ejemplo, contada hacia atrás desde hoy.

    Se cuenta desde hoy y no se fija en el calendario para que el ejemplo no
    envejezca: dentro de un año sigue siendo un grupo con gastos recientes.
    """
    return (date.today() - timedelta(days=dias_atras)).isoformat()


# --- Sembrar ----------------------------------------------------------------

def _sembrar_gastos(conn) -> dict:
    """El grupo, sus cuatro personas, cuatro gastos y una liquidación.

    Cada pieza se busca antes de crearla: el grupo por nombre (es `UNIQUE`), las
    personas por nombre dentro del grupo, los gastos por `clave` y la liquidación
    por su nota. Sembrar dos veces no duplica nada.
    """
    grupo = next((g for g in fin.grupos(conn) if g.nombre == GRUPO), None)
    nuevo = grupo is None
    grupo_id = grupo.id if grupo is not None else fin.crear_grupo(conn, GRUPO, "EUR")

    ids = {miembro.nombre: miembro.id for miembro in fin.miembros(conn, grupo_id)}
    for persona in PERSONAS:
        if persona not in ids:
            ids[persona] = fin.crear_miembro(conn, grupo_id, persona)

    for clave, dias, pagador, importe, concepto, partes in GASTOS:
        gasto_id = fin.crear_gasto_compartido(
            conn,
            grupo_id,
            ids[pagador],
            _fecha(dias),
            importe,
            nota=concepto,
            clave=clave,
        )
        if gasto_id is None:
            continue  # la clave ya estaba: ese gasto no se duplica
        # `repartir_gasto` exige que la suma sea exactamente el importe y
        # `cerrar_gasto` lo vuelve a exigir en la base: si un número de arriba no
        # cuadra, esto levanta y el script se detiene en vez de mentir.
        fin.repartir_gasto(
            conn, gasto_id, {ids[nombre]: a_centimos(parte) for nombre, parte in partes.items()}
        )
        fin.cerrar_gasto(conn, gasto_id)

    de, a, dias, importe, nota = LIQUIDACION
    if not any(liq.nota == nota for liq in fin.liquidaciones(conn, grupo_id)):
        fin.liquidar(conn, grupo_id, ids[de], ids[a], _fecha(dias), importe, nota=nota)

    return {
        "nuevo": nuevo,
        "personas": len(fin.miembros(conn, grupo_id)),
        "gastos": len(fin.gastos_compartidos(conn, grupo_id)),
        "liquidaciones": len(fin.liquidaciones(conn, grupo_id)),
    }


def _sembrar_lector(conn) -> dict:
    """Los tres artículos, con sus párrafos.

    El título es la marca del ejemplo: un artículo con ese título ya está y no se
    vuelve a guardar. `guardar` no es idempotente por naturaleza (dos envíos del
    mismo formulario son dos documentos), así que la comprobación va aquí.
    """
    existentes = {documento["titulo"] for documento in lectura.documentos(conn)}
    nuevos = 0
    for articulo in ARTICULOS:
        if articulo["titulo"] in existentes:
            continue
        lectura.guardar(
            conn,
            {
                "titulo": articulo["titulo"],
                "parrafos": list(articulo["parrafos"]),
                "fuente": FUENTE_ARTICULO,
                "origen": "",
            },
        )
        nuevos += 1

    guardados = [
        documento for documento in lectura.documentos(conn) if documento["titulo"] in TITULOS
    ]
    return {
        "nuevo": nuevos > 0,
        "articulos": len(guardados),
        "parrafos": sum(documento["total"] for documento in guardados),
    }


def sembrar(destino: Path) -> dict:
    """Crea la base en `destino`, siembra el ejemplo y devuelve lo que quedó."""
    destino = destino.resolve()
    destino.mkdir(parents=True, exist_ok=True)
    ruta = destino / "victoria.db"
    config = cfg.cargar(RAIZ)

    with _conexion(ruta) as conn:
        db.inicializar(conn, _tablas(ruta, config))
        gastos = _sembrar_gastos(conn)
        lector = _sembrar_lector(conn)

    return {"destino": destino, "ruta": ruta, "gastos": gastos, "lector": lector}


# --- El directorio real -----------------------------------------------------

def directorio_real() -> Path:
    """El directorio de datos de verdad, el que este script no toca nunca.

    Se lee de la misma configuración que la app (`VICTORIA_DATA_DIR`, o `./data`
    si no está), no de una ruta escrita aquí: si el usuario lo cambió, el script
    lo respeta.
    """
    return cfg.cargar(RAIZ).datos.resolve()


def es_el_directorio_real(destino: Path, real: Path) -> bool:
    """¿El destino es el directorio real, o algo dentro de él?

    Lo de dentro también cuenta: escribir en `data/ejemplo/` es escribir dentro
    del directorio de datos real, y la regla es no tocarlo.
    """
    destino = destino.resolve()
    return destino == real or real in destino.parents


# --- Informe ----------------------------------------------------------------

def _informe(resultado: dict, temporal: bool) -> None:
    """Lo que hay que hacer para mirarlo. El servidor lo arranca el usuario.

    `temporal` distingue el directorio que creó el script del que eligió el
    usuario con `--dir`: no es lo mismo un desechable que uno que quiere guardar.
    """
    destino = resultado["destino"]
    gastos = resultado["gastos"]
    lector = resultado["lector"]

    print("Datos de ejemplo de VictorIA\n")
    print(f"  destino: {destino}")
    print(f"  base:    {resultado['ruta']}\n")

    print("Gastos")
    print(
        f"  grupo «{GRUPO}»: {gastos['personas']} personas, "
        f"{gastos['gastos']} gastos, {gastos['liquidaciones']} liquidación"
    )
    if not gastos["nuevo"]:
        print("  ya estaba: no se sembró de nuevo")

    print("\nLector")
    print(f"  {lector['articulos']} artículos, {lector['parrafos']} párrafos")
    if not lector["nuevo"]:
        print("  ya estaba: no se sembró de nuevo")

    print("\nPara verlo, arrancá el servidor contra ese directorio. Este script no lo arranca:\n")
    print(f'  VICTORIA_DATA_DIR="{destino}" python -m uvicorn app:app --port 8000')
    print("\n  En PowerShell:")
    print(f'  $env:VICTORIA_DATA_DIR = "{destino}"')
    print("  python -m uvicorn app:app --port 8000")
    print("\n  Gastos:  http://127.0.0.1:8000/modulo/finance")
    print("  Lector:  http://127.0.0.1:8000/modulo/lector")
    if temporal:
        print("\nEl directorio es temporal: borralo cuando termines de mirarlo.")
    else:
        print("\nEl directorio es tuyo: cuando termines de mirarlo, borralo o quedátelo.")


# --- Programa ---------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Siembra datos de ejemplo de Gastos y Lector en una base aparte"
    )
    ap.add_argument(
        "--dir",
        default="",
        help="directorio de datos donde sembrar (por defecto, uno temporal nuevo)",
    )
    args = ap.parse_args(argv)

    real = directorio_real()
    if args.dir:
        destino = Path(args.dir).expanduser()
        if es_el_directorio_real(destino, real):
            print(
                f"No siembro nada en {destino.resolve()}: es el directorio de datos "
                f"real de VictorIA ({real}). Elegí otro con --dir, o no pases --dir "
                "y se usa uno temporal.",
                file=sys.stderr,
            )
            return 1
    else:
        destino = Path(tempfile.mkdtemp(prefix="victoria-ejemplo-"))

    resultado = sembrar(destino)
    _informe(resultado, temporal=not args.dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
