"""Firma XMLDSig (enveloped, RSA-SHA256) del CAP 1.2.

Flujo (SPEC §8): el CAP se VALIDA contra el XSD **antes** de firmar. La copia local del XSD no
declara `ds:Signature`, así que el XML YA FIRMADO no se valida contra ese XSD: su integridad se
verifica criptográficamente con `verify_cap_signature`.

En modo comunidad se usa un par clave RSA + certificado X509 auto firmados configurados en
`CAP_PRIVATE_KEY_PEM` / `CAP_CERT_PEM`. Sin ambos, el CAP se envía sin firma (comportamiento
previo). Un gateway oficial validaría la firma con la PKI institucional correspondiente.
"""
from lxml import etree
from signxml import XMLSigner, XMLVerifier, methods
from signxml.exceptions import InvalidSignature

DS_NS = "http://www.w3.org/2000/09/xmldsig#"
C14N_EXC = "http://www.w3.org/2001/10/xml-exc-c14n#"  # canonicalización exclusiva


def _signer() -> XMLSigner:
    return XMLSigner(method=methods.enveloped, signature_algorithm="rsa-sha256",
                     digest_algorithm="sha256", c14n_algorithm=C14N_EXC)


def sign_cap_xml(xml: str, private_key_pem: str, cert_pem: str) -> str:
    """Devuelve el CAP con `<ds:Signature>` enveloped.

    La entrada debe ser un CAP ya validado contra el XSD. NO se serializa con `pretty_print`:
    añadir whitespace después de firmar invalidaría el digest de la referencia.
    """
    root = etree.fromstring(xml.encode("utf-8"))
    signed = _signer().sign(root, key=private_key_pem, cert=cert_pem)
    return etree.tostring(signed, xml_declaration=True, encoding="UTF-8").decode()


def verify_cap_signature(xml: str | bytes, cert_pem: str) -> bool:
    """True si la firma enveloped es válida para `cert_pem`; False si fue alterada o es inválida."""
    data = xml.encode("utf-8") if isinstance(xml, str) else xml
    try:
        XMLVerifier().verify(data, x509_cert=cert_pem)
    except InvalidSignature:
        return False
    return True
