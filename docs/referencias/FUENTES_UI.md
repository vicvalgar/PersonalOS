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

## `dickwu/apple-design-skill`

| Campo | Valor |
| --- | --- |
| URL | https://github.com/dickwu/apple-design-skill |
| Licencia | **Sin licencia.** No hay `LICENSE`, ni `COPYING`, ni SPDX, ni mención de MIT o Apache |
| Fecha de consulta | 2026-11-06 |
| Qué es | Revisor de diseño apoyado en 123 páginas de las HIG de Apple, con lentes de accesibilidad, plataforma, oficio y contenido |

**Qué se tomó**: los criterios, en palabras propias. En concreto, los ocho principios de
diseño de Apple (2026) y la comprobación anti-plantilla de los tres looks que dominan
las interfaces generadas. Ambos van a `03_UI_ESTILO_APPLE.md` §1 y §5.

**Qué no se tomó**: ninguno de sus ficheros. Tampoco las 123 páginas de HIG que
reproduce.

**Por qué**: la sección «Origin and license» del README no concede licencia, es un
descargo («provided as they are; use them at your own discretion»). Y el propio autor
declara que el texto de las guías pertenece a Apple y está **reproducido**: aunque
licenciara su trabajo, no puede licenciar el texto de Apple. Vendorizar ese repositorio
propagaría el problema.

**Sobre el argumento de fair use**: no aplica como se suele creer.

1. Es una doctrina estadounidense (17 U.S.C. §107) y es un test de cuatro factores, no
   un permiso por no comercializar. El uso no comercial es **un** factor.
2. La **cantidad** pesa en contra: son 123 páginas completas, no fragmentos.
3. En España y la UE **no existe fair use**. Existen límites tasados; el de cita admite
   fragmentos breves con atribución para crítica o reseña, no la obra entera.
4. Un repositorio privado no altera nada: la copia es la copia.

**Vía correcta si se quiere el corpus**: consultar las HIG en
`developer.apple.com/design/human-interface-guidelines` y guardar las conclusiones
propias. Un script que consulte las páginas necesarias con su enlace es legítimo;
redistribuir el texto ajeno no lo es.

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

### Distinción que evita casi todos los problemas

| Acción | ¿Necesita licencia? |
| --- | --- |
| Leer una fuente y escribir tus propias reglas a partir de ella | No |
| Citar un fragmento breve con atribución | No, en general |
| Copiar el fichero al repositorio | **Sí** |
| Redistribuir la obra completa | **Sí** |

La primera es lo que hacemos con las tres fuentes de este documento. La tercera y la
cuarta son las que crean el problema, y ninguna de las dos hace falta para diseñar
bien.

### Nota de proceso

De las tres skills de diseño evaluadas, **dos no tienen licencia** y la tercera reproduce
texto de Apple. El filtro funcionó: se leyó todo, se copió nada. Revisar la raíz de un
repositorio en busca de `LICENSE` antes de importar cuesta diez segundos.
