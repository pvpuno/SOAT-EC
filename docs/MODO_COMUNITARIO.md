# Modo comunitario (proyecto no oficial)

SOAT-EC es un proyecto **independiente, abierto y sin vínculo con SNGR, INAMHI, ECU 911 ni ARCOTEL**.
Esto cambia varias decisiones de `SPEC.md`. Si hay conflicto, **este documento manda**.

## Reglas no negociables

1. **No suplantar.** Prohibido usar logos, nombres, dominios `.gob.ec` o un tono que parezca oficial. Todo mensaje lleva el aviso de `config.DISCLAIMER_ES` y la etiqueta **NO OFICIAL**.
2. **Lo oficial manda.** Ante una alerta oficial, la app dirige a los canales oficiales y al 911. Este proyecto complementa, no sustituye.
3. **Sin Cell Broadcast.** Solo un convenio formal con ARCOTEL/SNGR lo permitiría. Sin convenio, el módulo `dispatcher/arcotel.py` no se implementa ni se activa.
4. **Sin aprobación SNGR.** Donde `SPEC.md` dice "SNGR aprueba", en modo comunitario aprueba un **moderador** de la comunidad.
5. **Respeto a las fuentes.** Solo datos públicos, cumpliendo sus términos de uso, con atribución, caché y límites de frecuencia. Nada de scraping agresivo.

## Tipos de aviso (`alerts.origin`)

| origin | Qué es | Aprobación |
|---|---|---|
| `official_relay` | Copia fiel de un aviso oficial público, con `source_ref` obligatorio (enlace/ID) | Puede ser automática: no se altera el contenido |
| `community_rule` | Aviso generado por reglas sobre datos públicos (p. ej. nivel de río) | **Siempre moderador**, nunca `auto_approve` |
| `community_report` | Reporte ciudadano verificado | Moderador |

`auto_approve` solo es válido en `official_relay`. Es la protección principal contra falsas alarmas.

## Canales posibles

Push (FCM/APNs), Telegram/webhooks, SMS opcional con proveedor propio y sirenas comunitarias propias (IoT). La app debe funcionar bien aunque solo haya push.

## CAP en modo comunitario

- `sender`: dominio de la comunidad (`CAP_SENDER`).
- `headline` con prefijo `[NO OFICIAL]` y `<note>` con el aviso legal.
- `<web>` apunta a la fuente oficial cuando existe.
- Fuera de producción, `status = Test`.

## Datos personales (LOPDP)

Quien opere una instancia es responsable del tratamiento: consentimiento explícito y versionado, minimización, cifrado de teléfono/token, derecho al olvido. Los datos personales **nunca** van al repositorio, a fixtures ni a logs.

## Gobernanza (propuesta inicial)

- **Maintainers:** revisan y fusionan PRs; al menos 2 aprobaciones para cambios en `rule_engine`, `cap` o `dispatcher`.
- **Moderadores de alertas:** rol operativo por instancia, separado del código.
- Decisiones relevantes por *issue*/discusión pública.

## Moderación (estado actual)

- Aprobar **no** envía: solo cambia el estado a `approved`. El worker despacha después y descarta lo vencido.
- **Regla de dos personas:** `severe`, `extreme` o respuesta `Evacuate` exigen la aprobación de personas *distintas* (por defecto 2; `MIN_APPROVALS_HIGH_RISK`). La misma persona no puede aprobar dos veces, un solo rechazo veta, y la base de datos impide liberar una alerta sin quórum aunque falle el código. Severidades menores con `Prepare` requieren una aprobación.
- **Etapas de respuesta:** el valor por defecto es `Prepare`. `Evacuate` solo se usa si la regla lo pide expresamente (y entonces exige dos personas). Pasar de `Prepare` a `Evacuate` sobre un aviso ya publicado se hace con una hija `Update` aprobada por dos personas DISTINCTAS y CAP `Update` con `<references>`.
- Todo (propuesta, aprobación, rechazo con motivo, vencimiento, envío) queda en `audit_log`.
- La API pública solo muestra avisos ya enviados y vigentes, siempre con el aviso legal.
