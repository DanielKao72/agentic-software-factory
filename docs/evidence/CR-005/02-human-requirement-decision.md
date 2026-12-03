# Gate 0 - Product Owner requirement decision (round 1)

- Decision: **APPROVED**
- By: Frida Pineda / Product Owner
- At: 2026-12-03T17:01:10+00:00

## Questions raised by Intake
- How are users determined to have priority access (e.g., user role, account attribute, VIP flag)?
- What is the definition and trigger for a 'popular event' (e.g., event flag, capacity utilization threshold, waitlist size)?
- How should priority access be enforced during registration (e.g., priority ordering in waitlist, reserved capacity allocation, preemption)?
- How are ties resolved between multiple priority users competing for the same spot?

## Authoritative policy / clarification
Politica: (1) Al crear un evento, el organizador puede dar una lista opcional de user_id con prioridad; por defecto esta vacia. (2) Un evento es popular cuando no tiene lugares ACTIVE libres. (3) Si hay lugar, todos se registran normalmente. Si no hay, quedan WAITLISTED. Al liberarse un lugar, sube primero la persona con prioridad. Nunca se le quita el lugar a alguien ACTIVE ni se reservan lugares. (4) Entre personas con la misma prioridad, sube primero quien llego antes. (5) Se conservan la lista de espera de CR-001, el rechazo de duplicados con 409 de CR-003 y el registro nuevo tras cancelar, que entra al final de su grupo. (6) Agregar tests de cada regla, sin borrar, renombrar ni debilitar los existentes. Fuera de alcance: editar la lista despues de crear el evento, autenticacion y migrar bases de datos existentes.

