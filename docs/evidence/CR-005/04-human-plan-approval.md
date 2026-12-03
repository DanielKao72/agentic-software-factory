# Gate 1 - Plan decision

- Decision: **MODIFIED**
- By: Frida Pineda & Daniel Kao / Product Owner + Tech Lead
- At: 2026-12-03T17:18:58+00:00
- Plan: `03-implementation-plan.md` sha256 `19bd806ea7ee30df633890ba83399faa5f80cbc2e8f90e703a2d78a6cb7144af`
- Files the Coder may write: campusflow/domain.py, campusflow/repository.py, campusflow/service.py, campusflow/api.py, tests/product/test_service.py

## Reason / requested modifications
El plan sigue la politica, pero hay que cambiar: (1) No mostrar la lista de prioridad en GET /events ni en otras respuestas; Event y domain.py no cambian y domain.py sale de files_to_touch. (2) Guardar la lista en una tabla nueva creada con CREATE TABLE IF NOT EXISTS, sin cambiar columnas de events ni registrations, para que un campusflow.db existente siga funcionando. (3) La regla de quien sube primero va en Service; Repository solo lee y guarda datos. Primero sube quien tiene prioridad y, dentro de cada grupo, quien llego antes, por id de registro. (4) priority_user_ids es un parametro opcional al final de create_event, para no romper llamadas existentes. Los IDs se comparan exactos, los repetidos se ignoran y no se agregan otras validaciones. (5) Agregar tests/product/test_api.py a files_to_touch y a TASK-03: probar el 409 por duplicado, crear un evento con y sin lista, y que la lista no aparece en las respuestas. Llamar directamente a las funciones de la API y reemplazar service con monkeypatch por uno en memoria. (6) En test_service.py probar: sin lista se conserva el orden de llegada; la prioridad sube antes aunque llegue despues; orden de llegada dentro de cada grupo; nadie ACTIVE pierde su lugar; la prioridad de un evento no afecta a otro; cancelar a alguien WAITLISTED no promueve; quien cancela y vuelve entra al final de su grupo. (7) No borrar, renombrar ni debilitar tests existentes. Siguen vigentes todas las reglas del Gate 0.

# Gate 1 - Plan decision

- Decision: **APPROVED**
- By: Frida Pineda & Daniel Kao / Product Owner + Tech Lead
- At: 2026-12-03T17:23:01+00:00
- Plan: `03-implementation-plan.md` sha256 `fe5a2226fa1f8dabd6d9a5353d6f97376786933a23134dc19f8c19b42fbbcd9d`
- Files the Coder may write: campusflow/repository.py, campusflow/service.py, campusflow/api.py, tests/product/test_service.py, tests/product/test_api.py

## Reason / requested modifications
El plan sigue el Gate 0 y los cambios pedidos. Siguen vigentes los 7 puntos del MODIFIED. Aclaraciones: donde el plan dice validar los IDs, solo se exige que la API reciba una lista de textos; no agregar otras validaciones ni errores. Los IDs se comparan exactos y los repetidos se ignoran. Incluir todos los tests de los puntos 5 y 6 del MODIFIED. No borrar, renombrar ni debilitar tests existentes.

