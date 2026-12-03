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
