# Vigilante

Comprueba cada 10 minutos, desde GitHub, que las herramientas de BiselLab funcionan. Solo mira y apunta: no corrige, no publica y no borra.

- **Qué mira:** que la web responde, que el proyecto de Supabase está en marcha (no en pausa ni suspendido), que el certificado no caduca en 7 días y que hay una copia de menos de 48 horas.
- **Un fallo cuenta si se repite** a los 2 minutos. En cuanto la herramienta responde, la urgencia desaparece.
- **El resultado** queda en `estado.json`, en la rama `estado`. Es público: lleva nombres, webs, qué falla y desde cuándo.
- `herramientas.json` lo escribe la fábrica. Al añadir, cambiar o retirar una herramienta hay que subirlo otra vez y, si cambia su base de datos, actualizar `BASES`.

## Secretos del repositorio

Settings → Secrets and variables → Actions. Son opcionales: lo que falte sale como «sin vigilar».

| Nombre | Qué es |
|---|---|
| `BASES` | el contenido de `nube/bases-vigilante.json` del portátil. Ese archivo **no** se sube |
| `COPIAS_REPO` | `usuario/repositorio` de las copias |
| `COPIAS_TOKEN` | clave de GitHub de **solo lectura** (Contents: Read-only) y solo para el repositorio de las copias |

## Límites

- El repositorio es **público** porque ahí GitHub no cobra ni limita los minutos. En uno privado, cada 10 minutos agotaría el cupo gratuito.
- GitHub puede retrasar o saltarse alguna comprobación, y puede apagar las tareas de un repositorio público con 60 días sin actividad. Si pasa, `hecho` se queda antiguo: Actions → Vigilante → **Enable workflow**.
- De la base de datos solo ve si el proyecto contesta: una base bloqueada por dentro no la detecta.
- Quien lea el estado tiene que mirar `hecho`: si es antiguo, no vale como «todo en orden».
- No comprueba la caducidad del dominio, lo llena que está la base de datos ni si una pantalla concreta falla por dentro.
