"""Request bodies for the City Map API (app/api/v1/gis)."""
from typing import Any, Dict, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


class GisImportRequest(CamelModel):
    """Surveyed shapes from the city's GIS, as a GeoJSON FeatureCollection of Polygons / MultiPolygons in WGS84."""
    kind: Literal["ZONE", "WARD", "LOCALITY", "PARCEL", "FOOTPRINT"]
    feature_collection: Dict[str, Any] = Field(..., description="GeoJSON FeatureCollection")
    reason: str = Field(..., min_length=5, max_length=500, description="Why the shapes are being loaded, for the audit trail")
