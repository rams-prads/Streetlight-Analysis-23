"""
The platform's geometry store for the City Map (SRS v2 4.2, PLT-FR-036).

A shape (ward or zone boundary, locality, land parcel, building footprint, pipe and so on) is kept here as GeoJSON and points at
the module record it belongs to by `ref_id`, so module tables need no new columns. The same rows move one-for-one to a PostGIS
`geometry` column later.

`is_approximate` marks an outline drawn from the points on record (the demo seed) rather than surveyed: the map says so.
An imported shape replaces it and is never overwritten by the seed.
"""
import datetime
import uuid

from sqlalchemy import JSON, Boolean, Column, DateTime, Float, Index, String, UniqueConstraint

from app.db.session import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime.datetime:
    return datetime.datetime.utcnow()


# what a shape can be, and the record its ref_id names
KINDS = {
    "ZONE": "zones.id",
    "WARD": "wards.id",
    "LOCALITY": "localities.id",
    "PARCEL": "ptx_properties.id",
    "FOOTPRINT": "ptx_footprints.id",
}


class GisGeometry(Base):
    __tablename__ = "gis_geometries"
    __table_args__ = (
        UniqueConstraint("tenant_id", "kind", "ref_id", name="uq_gis_geometry_ref"),
        Index("ix_gis_geometry_kind", "tenant_id", "kind"),
    )

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    kind = Column(String(20), nullable=False)
    ref_id = Column(String(36), nullable=False)
    geometry = Column(JSON, nullable=False)  # GeoJSON Polygon or MultiPolygon, WGS84 (lng, lat)
    # bounding box, kept so a map view or a click finds its shapes without reading every outline
    min_lng = Column(Float, nullable=True)
    min_lat = Column(Float, nullable=True)
    max_lng = Column(Float, nullable=True)
    max_lat = Column(Float, nullable=True)
    source = Column(String(20), nullable=False, default="IMPORT")  # IMPORT, DEMO_APPROX
    is_approximate = Column(Boolean, nullable=False, default=False)
    updated_by = Column(String(150), nullable=True)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


#: the city layers that are not outlines of a record: what each is, and the shapes it takes
FEATURE_LAYERS = {
    "ROAD": ("Roads and widths", ("LineString", "MultiLineString")),
    "LANDUSE": ("Land use", ("Polygon", "MultiPolygon")),
    "PLACE": ("Schools, hospitals, markets, parks and places of worship", ("Point",)),
}


class GisFeature(Base):
    """
    A feature of a city layer (GIS phase G3): a road with its width, a land-use area of the master plan, or a place such as a
    school. `kind` is the land use or the kind of place; `width_ft` a road's width; `notified` a street notified for commercial
    or mixed use. `source`: IMPORT (the city's file), OSM (OpenStreetMap, width estimated from the road's class) or DEMO_APPROX.
    An approximate feature never decides alone.
    """
    __tablename__ = "gis_features"
    __table_args__ = (
        UniqueConstraint("tenant_id", "layer", "feature_key", name="uq_gis_feature_key"),
        Index("ix_gis_feature_box", "tenant_id", "layer", "min_lng", "max_lng"),
    )

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    layer = Column(String(12), nullable=False)
    feature_key = Column(String(120), nullable=False)  # what a later file replaces it by
    name = Column(String(150), nullable=True)
    kind = Column(String(30), nullable=True)
    width_ft = Column(Float, nullable=True)
    notified = Column(Boolean, nullable=False, default=False)
    geometry = Column(JSON, nullable=False)
    min_lng = Column(Float, nullable=False)
    min_lat = Column(Float, nullable=False)
    max_lng = Column(Float, nullable=False)
    max_lat = Column(Float, nullable=False)
    source = Column(String(20), nullable=False)
    is_approximate = Column(Boolean, nullable=False, default=False)
    updated_by = Column(String(150), nullable=True)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)
