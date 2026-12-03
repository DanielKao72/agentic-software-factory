# Human intervention: rework to INTAKE_PENDING

- By: Daniel Kao / Tech Lead
- At: 2026-12-03T17:09:26+00:00
- Escalation reason: insufficient_evidence: intake report unparseable (invalid JSON: Extra data: line 7 column 1 (char 356))

El reporte de Intake tenia una llave de cierre de mas y el JSON no se pudo leer. Repetir Intake. La politica del Product Owner no cambia.

# Human intervention: rework to IMPLEMENTING

- By: Daniel Kao / Tech Lead
- At: 2026-12-03T19:10:01+00:00
- Previous status reason: evidence consolidated (missing: 0; agent recommends READY)

Corregir el codigo existente sin rehacerlo: (1) NFR-01: la regla de quien sube va en CampusFlowService. Service lee la lista de espera por orden de id y los IDs con prioridad, elige a quien sube y pide a Repository activar ese registro. Repository solo lee y guarda; no decide por prioridad. (2) Conservar check_same_thread=False: queda aprobado porque la API falla sin el. Quitar self.db_path si no se usa. (3) En test_api.py, usar TestClient y reemplazar campusflow.api.service con monkeypatch por un CampusFlowService con SQLiteCampusFlowRepository en memoria, nuevo en cada test. Esto reemplaza la instruccion de llamar directamente a las funciones. Ningun test debe escribir eventos en campusflow.db. (4) test_event_priority_isolation: user-x tiene prioridad solo en el evento 1. Llenar el evento 2, poner en espera a regular-1 y despues a user-x, cancelar al ACTIVE y comprobar que sube regular-1. (5) test_reregistration_after_cancellation_enters_at_end_of_group: conservar sus asserts y probar tambien con dos usuarios con prioridad: el primero cancela, vuelve, y al liberarse un lugar sube el segundo. (6) test_arrival_order_within_each_group: agregar otro usuario sin prioridad y cancelar varias veces hasta comprobar el orden de llegada en ambos grupos. (7) No borrar, renombrar ni debilitar tests. Siguen vigentes el Gate 0 y el plan aprobado.

# Human intervention: rework to IMPLEMENTING

- By: Daniel Kao / Tech Lead
- At: 2026-12-03T19:37:16+00:00
- Escalation reason: coder rework reported IMPLEMENTED but committed no changes

Esta nota reemplaza a la nota anterior de rework. Hacer SOLO este cambio: en campusflow/repository.py, borrar la linea self.db_path = db_path, porque no se usa. Conservar check_same_thread=False. No cambiar nada mas. Debes editar el archivo con write_file, ejecutar run_verification y hacer git_commit. Los demas puntos de la nota anterior quedan pendientes y no se implementan en este intento.

