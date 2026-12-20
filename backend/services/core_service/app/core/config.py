import os
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    PROJECT_NAME: str = "Urban ERP Core Service"
    API_V1_STR: str = "/api/v1"
    ENVIRONMENT: str = os.getenv("ENVIRONMENT", "development")
    
    # Database - Read/Write Replica Splitting (CQRS / Master-Replica)
    DATABASE_URL: str = os.getenv(
        "DATABASE_URL", 
        "postgresql+asyncpg://urban_admin:urban_password123@localhost:5432/urban_erp"
    )
    WRITE_DATABASE_URL: str = os.getenv("WRITE_DATABASE_URL", "")
    READ_DATABASE_URL: str = os.getenv("READ_DATABASE_URL", "")

    @property
    def write_db_url(self) -> str:
        return self.WRITE_DATABASE_URL or self.DATABASE_URL

    @property
    def read_db_url(self) -> str:
        return self.READ_DATABASE_URL or self.DATABASE_URL
    
    # Redis
    REDIS_URL: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    
    # Keycloak
    KEYCLOAK_URL: str = os.getenv("KEYCLOAK_URL", "http://localhost:8080")
    KEYCLOAK_REALM: str = os.getenv("KEYCLOAK_REALM", "urban")
    KEYCLOAK_CLIENT_ID: str = os.getenv("KEYCLOAK_CLIENT_ID", "urban-web")
    
    # Tenant
    DEFAULT_TENANT_ID: str = os.getenv("DEFAULT_TENANT_ID", "GWMC")

    # Sign-in and browser access (see docs/SECURITY.md)
    # JWT_SECRET_KEY signs the API's own tokens. It must be set outside development; in development a random key is made once
    # and kept in a local file that git ignores, so nobody can sign tokens with a key copied from the code.
    JWT_SECRET_KEY: str = os.getenv("JWT_SECRET_KEY", "")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "480"))
    # Development only, and only when switched on by hand: a call with no token acts as a demo officer, and Keycloak tokens
    # are read without checking their signature while Keycloak is not running. Never set this on a server.
    AUTH_DEV_BYPASS: bool = os.getenv("AUTH_DEV_BYPASS", "false").lower() == "true"
    # Browser origins allowed to call the API with a token, comma separated. "*" is refused because tokens are sent.
    CORS_ORIGINS: str = os.getenv("CORS_ORIGINS", "http://localhost:4200,http://127.0.0.1:4200,http://localhost")
    # The first platform administrator outside development (development keeps the demo accounts in the README).
    BOOTSTRAP_ADMIN_EMAIL: str = os.getenv("BOOTSTRAP_ADMIN_EMAIL", "")
    BOOTSTRAP_ADMIN_PASSWORD: str = os.getenv("BOOTSTRAP_ADMIN_PASSWORD", "")

    @property
    def is_development(self) -> bool:
        return self.ENVIRONMENT.strip().lower() == "development"

    @property
    def cors_origins(self) -> list:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip() and o.strip() != "*"]

    # City Map base maps (raster tile URL templates). Defaults are public stand-ins until the state's own GIS base map is
    # connected (PT-IR-10); set these per deployment to point at it.
    # The light map is the default view: quiet, so the city's own data stands out. By default it is the street map drawn muted
    # (no extra provider or key); point it at a light base map service if the state has one. Several URLs may be comma separated.
    GIS_LIGHT_TILES: str = os.getenv("GIS_LIGHT_TILES", "https://tile.openstreetmap.org/{z}/{x}/{y}.png")
    GIS_LIGHT_ATTRIBUTION: str = os.getenv("GIS_LIGHT_ATTRIBUTION", "© OpenStreetMap contributors")
    GIS_LIGHT_MUTED: bool = os.getenv("GIS_LIGHT_MUTED", "true").lower() == "true"
    # The dark map (City Map's dark mode): by default the street map drawn inverted, so it needs no extra provider or key; point
    # it at a dark base map service if the state has one (then set GIS_DARK_INVERT=false).
    GIS_DARK_TILES: str = os.getenv("GIS_DARK_TILES", "https://tile.openstreetmap.org/{z}/{x}/{y}.png")
    GIS_DARK_ATTRIBUTION: str = os.getenv("GIS_DARK_ATTRIBUTION", "© OpenStreetMap contributors")
    GIS_DARK_INVERT: bool = os.getenv("GIS_DARK_INVERT", "true").lower() == "true"
    GIS_STREETS_TILES: str = os.getenv("GIS_STREETS_TILES", "https://tile.openstreetmap.org/{z}/{x}/{y}.png")
    GIS_STREETS_ATTRIBUTION: str = os.getenv("GIS_STREETS_ATTRIBUTION", "© OpenStreetMap contributors")
    GIS_SATELLITE_TILES: str = os.getenv(
        "GIS_SATELLITE_TILES", "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}")
    GIS_SATELLITE_ATTRIBUTION: str = os.getenv("GIS_SATELLITE_ATTRIBUTION", "Imagery © Esri, Maxar, Earthstar Geographics")

    class Config:
        case_sensitive = True

settings = Settings()
