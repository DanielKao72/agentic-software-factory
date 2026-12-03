# Gate 1 - Plan decision

- Decision: **MODIFIED**
- By: Daniel Kao / Tech Lead
- At: 2026-12-03T15:03:39+00:00
- Plan: `03-implementation-plan.md` sha256 `2e0e384f4ccdc2132fb989f9295edba3c6517f356affdf840dec5d532a5e070f`
- Files the Coder may write: campusflow/errors.py, campusflow/service.py, campusflow/api.py, tests/product/test_service.py

## Reason / requested modifications
El plan va bien, pero falta agregar tests/product/test_known_gaps.py a files_to_touch y a TASK-03. Cambios: (1) en ese archivo, quitar xfail de test_duplicate_registration_is_rejected, conservar su nombre y su assert, y esperar DuplicateRegistrationError en el segundo registro; (2) rechazar duplicados si la persona esta ACTIVE o WAITLISTED, y probar ambos casos; (3) el rechazo no cambia las inscripciones ni el orden de espera; (4) tras cancelar, la persona puede registrarse otra vez, con test; (5) la API responde 409 ante un duplicado; (6) no borrar, renombrar ni debilitar tests existentes; (7) la regla va en Service y usa has_registration. Fuera de alcance: docs y migrar datos existentes.

# Gate 1 - Plan decision

- Decision: **APPROVED**
- By: Frida Pineada & Daniel Kao / Product Owner + Tech Lead
- At: 2026-12-03T15:36:56+00:00
- Plan: `03-implementation-plan.md` sha256 `7d15832f92725d1a6b101e961a9dc5c86a3918b963b5ec7edec387c07175b579`
- Files the Coder may write: campusflow/errors.py, campusflow/service.py, campusflow/api.py, tests/product/test_service.py, tests/product/test_known_gaps.py

## Reason / requested modifications
El plan incluye los cambios pedidos y cubre AC-CR003.1 a AC-CR003.4. Siguen vigentes todos los puntos del MODIFIED. Al corregir test_duplicate_registration_is_rejected, conserva su nombre y su assert, y comprueba con pytest.raises que el segundo registro lanza DuplicateRegistrationError. No borres, renombres ni debilites otros tests.

