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
