# Fuentes de diseño consultadas

Registro de procedencia. Cada fuente dice qué se tomó y bajo qué licencia.
Ver `docs/AUDITORIA_AGENTE.md` P-12 (estrategia de licencias).

---

## `hardikpandya/stop-slop`

| Campo | Valor |
| --- | --- |
| URL | https://github.com/hardikpandya/stop-slop |
| Licencia | **MIT** — verificada en `LICENSE`, Copyright (c) 2025 Hardik Pandya |
| Fecha de consulta | 2026-11-06 |
| Qué es | Reglas para quitar las marcas de escritura de IA: muletillas, estructuras formulaicas, voz pasiva, adverbios |

**Qué se tomó**: las ocho reglas y la lista de comprobación, **adaptadas al español** y
llevadas a `03_UI_ESTILO_APPLE.md` §6. Atribución MIT mantenida en ese apartado.

**Por qué aplica a este proyecto**: la guía de UI ya pedía «texto breve, en español,
voz neutra y precisa» (§6) y tenía una lista anti-slop visual (§5). Faltaba la parte
de escritura. Un producto con interfaz sobria y textos de relleno sigue siendo slop.

---

## `HamnerEthan/apple-like-ui-skill`

| Campo | Valor |
| --- | --- |
| URL | https://github.com/HamnerEthan/apple-like-ui-skill |
| Licencia | **Sin licencia.** No hay fichero `LICENSE` ni sección de licencia en el README |
| Fecha de consulta | 2026-11-06 |
| Qué es | Skill para diseñar y auditar interfaces inspiradas en las Apple HIG, con una síntesis de la documentación oficial de Apple |

**Qué se tomó**: nada de su texto.

**Por qué no**: sin licencia, el derecho de autor aplica por defecto y **todos los
derechos quedan reservados**. Copiar sus ficheros al repositorio sería una infracción,
aunque el repositorio sea privado: la licencia rige sobre la copia, no sobre quién la
lee.

**Qué sí se hizo**: se usó como **referencia de criterio** —qué revisar y qué evitar—
y las reglas resultantes se escribieron con palabras propias en
`03_UI_ESTILO_APPLE.md`. Los principios subyacentes son de las Apple Human Interface
Guidelines, que son documentación pública de Apple y no del repositorio.

**Si se quisiera integrar de verdad**: pedir licencia al autor, o usar una alternativa
con licencia explícita. Queda como pregunta abierta.

---

## Apple Human Interface Guidelines

| Campo | Valor |
| --- | --- |
| URL | https://developer.apple.com/design/human-interface-guidelines/ |
| Licencia | Documentación de Apple; se cita, no se copia |
| Fecha de consulta | 2026-11-06, de forma indirecta |

**Qué se tomó**: nada literal. Los principios ya estaban en `03_UI_ESTILO_APPLE.md`,
redactados por el autor del proyecto.

**Regla del proyecto**: nunca copiar capturas, iconos, logotipos ni el *trade dress* de
aplicaciones de Apple. Inspirarse en las pautas es legítimo; clonar una app no.

---

## Regla general para futuras fuentes

1. **Antes de copiar, mirar la licencia.** Sin fichero de licencia no hay permiso.
2. **MIT y Apache-2.0** se pueden usar manteniendo la atribución.
3. **GPL y AGPL** no entran en el backend, sólo como proceso aislado (P-12).
4. **Sin licencia** se lee como referencia y se reescribe con palabras propias.
5. **Toda fuente nueva va a este fichero** con su licencia y qué se tomó.
