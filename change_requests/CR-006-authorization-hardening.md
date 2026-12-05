# CR-006 — Autorización de cambios de eventos desde una identidad autenticada

- Severidad: `HIGH`
- Liberación: bloqueante para `CR-002`
- Hallazgo: revisión humana posterior a Reviewer y Security
- Commit afectado: `8fbff37a37c18b187a9b6d4c262f0dfb11b41358`
- Criterio afectado: `AC-CR002.3` de [CR-002](CR-002-authorization.md)

## Descripción e impacto

La API deriva la identidad y el rol administrativo de los encabezados `X-User-Id` y
`X-Is-Admin` proporcionados por el cliente, sin validarlos contra una fuente autenticada.
El servicio aplica la regla de propietario o administrador a los valores que recibe.
Esto permite que una solicitud llegue al servicio con una identidad o un rol sin validar,
con el riesgo de modificación no autorizada de eventos y escalamiento de privilegios.

## Evidencia

- `8fbff37:campusflow/api.py:33-38`: `get_current_user` devuelve la identidad y el rol
  derivados de los encabezados. `8fbff37:campusflow/api.py:51-59`: el endpoint de
  actualización pasa esos valores a `CampusFlowService.update_event`.
- `8fbff37:campusflow/service.py:24-38`: el servicio compara la identidad con la del
  propietario o permite el cambio cuando recibe el rol de administrador.
- [Plan aprobado](../docs/evidence/CR-002/03-implementation-plan.md), líneas 35–45 y 64–68, y
  [aprobación humana](../docs/evidence/CR-002/04-human-plan-approval.md), líneas 10 y 21. Exigen
  una identidad y un rol controlados por el servidor y pruebas de escalamiento.
- [Reviewer](../docs/evidence/CR-002/08-review-report.md), líneas 1–4 y 12–14. Registró `PASS`
  sin hallazgos y citó la cabecera de administrador como evidencia del caso permitido.
- [Security](../docs/evidence/CR-002/09-security-report.md), líneas 1–7 y 17. Registró `PASS`
  sin hallazgos al evaluar la comprobación del servicio y la dependencia de FastAPI.
  Ninguno de los dos informes comprobó la procedencia autenticada de la identidad y el rol.

## Corrección requerida y criterios de aceptación

- `AC-CR006.1`: obtener la identidad y los privilegios desde una fuente autenticada y
  controlada por el servidor. La regla de autorización sigue en el servicio.
- `AC-CR006.2`: agregar pruebas negativas de suplantación de identidad y escalamiento de
  privilegios que comprueben el rechazo y que el evento persistido no cambie.
- `AC-CR006.3`: conservar la modificación permitida para el propietario y el administrador
  autenticados y cubrir ambos casos en las pruebas de regresión.
