"""City Map (platform GIS, SRS v2 4.2 / PLT-FR-036): one map that every module publishes its layers to. See router.py."""
from app.db import gis_models  # noqa: F401  (registers the geometry table with the metadata)

from .router import router

__all__ = ["router"]
