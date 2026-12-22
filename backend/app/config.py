"""Configuración central. Todo se lee de variables de entorno (ver .env.example)."""
from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

DISCLAIMER_ES = (
    "NO OFICIAL. Proyecto comunitario independiente, sin vínculo con SNGR, INAMHI, ECU 911 "
    "ni ARCOTEL. En una emergencia siga las indicaciones oficiales y llame al 911."
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: Literal["dev", "staging", "prod"] = "dev"
    database_url: str = "postgresql+psycopg://soat:soat@localhost:5432/soat"
    redis_url: str = "redis://localhost:6379/0"

    # community: proyecto no oficial (por defecto). official: solo con convenio institucional.
    alert_mode: Literal["community", "official"] = "community"
    cap_sender: str = "alertas@example.org"  # dominio de la comunidad; NUNCA uno gubernamental
    disclaimer: str = DISCLAIMER_ES
    cap_sender_name: str = "SOAT-EC (comunidad, NO OFICIAL)"

    # Firma XMLDSig del CAP (SPEC §8): si AMBOS están definidos, el worker firma al despachar.
    # En comunidad se usa un par clave RSA + certificado X509 auto firmado (ver .env.example).
    cap_private_key_pem: str | None = None
    cap_cert_pem: str | None = None

    # Aplica a ambas rutas: fuera de prod, los CAP salen como Test
    @property
    def cap_status(self) -> str:
        return "Actual" if self.env == "prod" else "Test"

    # Ingestor INAMHI: vacío = usar el mock local (no se hace ninguna petición de red)
    inamhi_base_url: str = ""
    inamhi_timeout_s: float = 10.0
    # API pública del visor CASTEHR (índices climáticos mensuales, NO niveles de río en tiempo
    # real; ver docs/FUENTES_DATOS.md y requerir autorización de INAMHI antes de producción).
    inamhi_levels_base_url: str = "http://200.110.94.20:8000"

    # GEOGLOWS: ruta local de package-metadata-table.parquet (~139 MB) para mapear punto -> river_id.
    # El v2-model-table.parquet por defecto del paquete NO incluye lat/lon (ver docs/FUENTES_DATOS.md).
    geoglows_metadata_table_path: str = ""
    http_user_agent: str = "SOAT-EC-community/0.1 (proyecto comunitario no oficial)"
    stale_after_min: int = 45  # 3 x periodo nominal de 15 min

    # Conector official_relay (copia fiel de avisos oficiales públicos): si true, se auto-aprueba
    # con aprobación del sistema (excepción de MODO_COMUNITARIO); si false, modera como cualquier
    # otra alerta con quórum de personas distintas.
    relay_auto_approve: bool = False

    # Autenticación de moderadores
    jwt_secret: str = "dev-secret-change-me-dev-secret-change-me"
    jwt_ttl_min: int = 60
    login_max_attempts: int = 5
    login_lock_min: int = 15
    # Límite por IP en /auth/login: intentos FALLIDOS máximos por ventana deslizante.
    # Se cuentan desde audit_log (action='login_failed'), así funciona entre réplicas sin Redis.
    login_ip_max_failed: int = 20
    login_ip_window_min: int = 1
    cors_origins: list[str] = []  # lista vacía = sin CORS (restrictivo por defecto)

    # Regla de dos personas: severidades de alto riesgo (o respuesta 'Evacuate') necesitan
    # aprobaciones de personas DISTINTAS antes de poder enviarse.
    two_person_severities: list[str] = ["severe", "extreme"]
    two_person_for_evacuate: bool = True
    min_approvals_high_risk: int = 2

    # Default global de response_priority; zones.vuln_weight puede sobrescribirlo por zona.
    # La vulnerabilidad modifica únicamente la prioridad operativa, nunca el umbral físico.
    vuln_weight: float = 0.25
    ensemble_exceedance_probability_min: float = 0.40  # sujeto a validación local
    ensemble_min_valid_members: int = 41
    operational_horizon_h: float = 72
    medium_horizon_h: float = 120
    long_horizon_h: float = 336
    enable_geoglows_predictive_channel: bool = False
    allow_low_confidence_trigger: bool = False
    require_mapping_approved: bool = True

    # Gestión automática de particiones mensuales de readings en cada ciclo del worker.
    # Para retenciones/borrados use backend/scripts/manage_partitions.py.
    partition_management: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()


DEFAULT_JWT_SECRET = Settings.model_fields["jwt_secret"].default


def assert_production_ready(s: Settings) -> None:
    """Falla al arrancar en producción con configuración insegura o de ejemplo."""
    if s.env != "prod":
        return
    problems = []
    if s.jwt_secret == DEFAULT_JWT_SECRET or len(s.jwt_secret) < 32:
        problems.append("JWT_SECRET debe ser propio y de >= 32 caracteres")
    if s.min_approvals_high_risk < 2:
        problems.append("MIN_APPROVALS_HIGH_RISK debe ser >= 2 en producción")
    if not {"severe", "extreme"} <= set(s.two_person_severities):
        problems.append("TWO_PERSON_SEVERITIES debe incluir severe y extreme")
    if s.cap_sender.endswith("@example.org"):
        problems.append("CAP_SENDER sigue con el dominio de ejemplo")
    if problems:
        raise RuntimeError("Configuración insegura para producción: " + "; ".join(problems))
