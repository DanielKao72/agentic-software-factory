# CR-002 — Autorización para modificar eventos

**Decisión final: `NOT_READY`.** El Release Manager bloqueó la liberación el 3 de
diciembre de 2026 por el hallazgo `HIGH` de [CR-006](../../../change_requests/CR-006-authorization-hardening.md),
que afecta a `AC-CR002.3`. La verificación aprobó sus comprobaciones y Evidence
Consolidator recomendó `READY`. La revisión humana posterior confirmó que el
candidato aceptaba una identidad y un rol sin validarlos contra una fuente autenticada.
El candidato evaluado fue `8fbff37a37c18b187a9b6d4c262f0dfb11b41358` en `factory/CR-002`.

## Flujo y resultados

| Etapa | Resultado registrado |
|---|---|
| Intake y Planner | Requisitos claros. El plan inicial se devolvió para precisar la fuente de identidad y privilegios. |
| Gate 1 | `MODIFIED` y luego `APPROVED`. La aprobación exigió identidad autenticada, privilegios controlados por el servidor y pruebas de seguridad. |
| Coder y Test Analyst | Implementación del candidato y análisis de pruebas. |
| Verificación 1 | `FAIL`. El expediente registra 29 fallos y 17 errores, incluidos problemas de la fábrica y de acceso a SQLite entre hilos. |
| Verificación 2 | `PASS`. 311 pruebas aprobadas, 0 fallos y 1 `xfail`. Ruff, contrato e integridad pasaron. |
| Reviewer, Security y Gate 2 | Reviewer y Security emitieron `PASS`. Semgrep, pip-audit y detect-secrets registraron cero hallazgos, y el gate quedó `NOT_NEEDED`. |
| Evidence Consolidator | Evidencia completa, con recomendación `READY` previa al diagnóstico humano. |
| Gate 3 | `NOT_READY` por el hallazgo humano de autorización. |

El contador final registra **73 llamadas de modelo, 7 reintentos por límite de
cuota, 34 por saturación, 3 intervenciones humanas y 0 iteraciones del ciclo de
corrección tras revisión**. Las tres intervenciones fueron las dos decisiones del
plan y la decisión terminal de liberación.

## Problemas y soluciones

- Dos migraciones de base autorizadas incorporaron correcciones de infraestructura
  y conservaron la procedencia de los commits y las evidencias. La verificación
  vigente evaluó `8fbff37` sobre `91d6315`. El baseline original del run corresponde
  a `a9f85db`.
- El controlador limitó el contexto de verificación que recibe el Coder. La
  consolidación se pausó al intentar adjuntar un reporte histórico completo. Con
  la selección de artefactos y la paginación, la solicitud inicial pasó de 218 040
  a 56 573 caracteres serializados al medir el mismo checkpoint, por debajo de
  los presupuestos de 60 000 inicial y 80 000 global.
- Los informes automáticos evaluaron el comportamiento del servicio con una
  identidad y un rol ya suministrados. La revisión humana comprobó cómo se
  obtenían esos dos datos en la API y registró el hallazgo de CR-006. El expediente
  conserva los veredictos emitidos en cada etapa.

## Procedencia e integridad

`15-release-decision.json` registró los SHA-256 de la evidencia consolidada antes
de la transición. Después de registrar `NOT_READY`, el controlador regeneró
`traceability.md` y `factory-run.json` para reflejar el estado terminal. Los valores
de la tabla corresponden a los **archivos originales privados**.

| Archivo | SHA-256 registrado en Gate 3 | SHA-256 del original tras la transición |
|---|---|---|
| `14-evidence-summary.md` | `e8ba211427a99127a0c41f96ed818dc6adc9aa9c41f6821306aa60fd6d34030c` | `e8ba211427a99127a0c41f96ed818dc6adc9aa9c41f6821306aa60fd6d34030c` |
| `traceability.md` | `2ff2f3f3c094c6e544a923e574f1492541d966000e3f4d430bbb7a8265cfdef5` | `755da6f55f24cb8272230eb2a10e2a4a458d62d6a591f73f32f9acc1f206db09` |
| `factory-run.json` | `ce6c4f0d5a405b59655eb3395c9e1f0e2bee17f833d8d01325ebddfb93560b22` | `4190f5db93f2b9bf6204403ac3aec9648f91a8f21b45d005c42af06485f4ce05` |

Esta selección sustituye nombres por roles, reserva un detalle del informe de
Reviewer y normaliza espacios finales. Los hashes que aparecen en las copias
identifican originales, por lo que pueden diferir de los hashes de las copias.
El expediente completo, los
reportes de verificación brutos, los JUnit, los registros de contexto, el estado,
los escaneos y las instantáneas de migración se custodian en el expediente privado.

- [Aprobación del plan](04-human-plan-approval.md)
- [Reviewer](08-review-report.md) y [Security](09-security-report.md)
- [Recomendación de Evidence](14-evidence-summary.md) y [decisión humana](15-release-decision.json)
- [Trazabilidad](traceability.md) e [informe de participación](informe-de-participacion.md)
