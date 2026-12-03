## RF-01 (reviewer, MUST FIX), gate round 0: **REJECTED**

- By: Andrea Gongora / Human Reviewer
- At: 2026-12-03T20:17:42+00:00
- Reason: Repository puede recibir y guardar la lista: eso es guardar datos, no decidir una regla. FR-01 y NFR-01 no lo prohiben. El problema real es RF-03.

## RF-02 (reviewer, MUST FIX), gate round 0: **REJECTED**

- By: Andrea Gongora / Human Reviewer
- At: 2026-12-03T20:18:07+00:00
- Reason: El plan aprobado pide no agregar validaciones. Service puede enviar la lista a Repository para guardarla. El problema real es RF-03.

## RF-03 (reviewer, SHOULD FIX), gate round 0: **DEFERRED**

- By: Andrea Gongora / Human Reviewer
- At: 2026-12-03T20:19:14+00:00
- Reason: Se acepta por tiempo. La prioridad funciona y pasan 287 tests, pero la regla quedo en Repository e incumple NFR-01 y el plan. Tambien quedan pendientes los tests incompletos y el uso de campusflow.db real en test_api.py. Debe corregirse en otro CR.

