# Esquema CAP 1.2

| Campo | Valor |
|---|---|
| Archivo | `cap_1_2.xsd` |
| Fuente oficial | http://docs.oasis-open.org/emergency/cap/v1.2/CAP-v1.2.xsd |
| Fecha de obtención | 2026-12-19 |
| Tamaño | 10 098 bytes |
| SHA-256 | `b7798ef25868b068c97b268bda02d067c7d4ba9373adc5638bf37105804ee723` |
| targetNamespace | `urn:oasis:names:tc:emergency:cap:1.2` |

## Cómo se obtuvo (leer esto)

`curl`/`wget` **fallaron** desde el entorno de desarrollo: el DNS no resolvía `docs.oasis-open.org`
(`Could not resolve host`, sin problema de certificados). No se usó `--insecure` ni ningún XSD de prueba.
El contenido se obtuvo con una herramienta de lectura web de la URL oficial (que sirvió el XML) y se
guardó en este archivo.

**Verificado el 2026-12-19 con descarga directa: el SHA-256 de la descarga oficial es IDÉNTICO al
de esta copia (ver sección inferior). La copia local es byte a byte el archivo oficial de OASIS.**
**Antes de producción, verifícalo con una descarga directa:**

```bash
curl -fsSL http://docs.oasis-open.org/emergency/cap/v1.2/CAP-v1.2.xsd -o /tmp/oasis.xsd
sha256sum /tmp/oasis.xsd backend/app/cap/schemas/cap_1_2.xsd
# Si difieren, compara el contenido ignorando espacios:
diff <(xmllint --c14n /tmp/oasis.xsd) <(xmllint --c14n backend/app/cap/schemas/cap_1_2.xsd) && echo "equivalentes"
```
Si la diferencia es solo de espacios, actualiza el SHA de esta tabla con el del archivo oficial y
reemplaza la copia por la descarga directa.

## Verificaciones realizadas

1. Existe, no está vacío y empieza con `<?xml`; contiene `<schema` (espacio de nombres XSD por defecto).
2. Tamaño dentro de 8–12 KB (10 098 bytes).
3. `targetNamespace` = `urn:oasis:names:tc:emergency:cap:1.2`.
4. `xmllint --noout cap_1_2.xsd` → bien formado.
5. `lxml.etree.XMLSchema(...)` lo compila sin errores.
6. 2026-12-19: descarga directa de OASIS con `curl` → SHA-256 idéntico (ver sección inferior).

## Restricciones del esquema que importan al generador

- `sent`, `effective`, `onset`, `expires` exigen desfase numérico (`-05:00`); **`Z` no es válido**.
- El orden de los elementos es estricto (`xs:sequence`).
- `<info>` y `<area>` son opcionales en el esquema; el generador de SOAT-EC los exige por política.
- Esta copia **no declara `ds:Signature`**: el CAP ya firmado no valida contra ella. El flujo es
  validar contra el XSD **antes** de firmar y verificar la integridad criptográficamente
  (`app/cap/signer.py`).

## Verificación con descarga directa (2026-12-19) ✅

```bash
curl -fsSL http://docs.oasis-open.org/emergency/cap/v1.2/CAP-v1.2.xsd -o /tmp/oasis.xsd
sha256sum /tmp/oasis.xsd backend/app/cap/schemas/cap_1_2.xsd
# b7798ef25868b068c97b268bda02d067c7d4ba9373adc5638bf37105804ee723  (ambos)
```

Resultado: **idénticos byte a byte** (10 098 bytes). Para repetir la verificación de forma
automática: `cd backend && python scripts/verify_xsd.py` (0 = idénticos/equivalentes, 1 = difieren,
2 = descarga fallida). Si algún día difieren, el script indica si son equivalentes al canonicalizar
(el XML es el mismo pero no los bytes) o difieren en contenido.
