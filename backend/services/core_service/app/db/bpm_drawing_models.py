"""
What Building Permissions reads from drawings (SRS BPM-FR-005) and from surveys flown over the city (BPM-FR-013): a building plan with what was measured on
it and the rule-by-rule report, and the outlines of a survey compared with the permits.
"""
from sqlalchemy import Column, Date, DateTime, Float, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import deferred

from app.core.module_kit import utcnow
from app.db.bpm_models import Base
from app.db.fee_mixins import new_id


class BpmDrawing(Base):
    """A building plan sent as DXF. Without `app_no` it is still being tried out on the form, and only the person who sent it sees it."""
    __tablename__ = "bpm_drawings"
    __table_args__ = (Index("ix_bpm_drawing_app", "tenant_id", "app_no"),)

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    app_no = Column(String(40), nullable=True)
    username = Column(String(150), nullable=False)
    added_by = Column(String(150), nullable=False)
    added_at = Column(DateTime, default=utcnow, nullable=False)
    file_ref = Column(String(60), nullable=False)
    file_name = Column(String(200), nullable=True)
    unit = Column(String(4), nullable=False)
    measured_json = Column(Text, nullable=False)
    report_json = Column(Text, nullable=True)             # each rule: what it asks, what is drawn, whether it passes
    shapes_json = deferred(Column(Text, nullable=False))  # the site plan, to show it; read only where it is shown


class BpmSurvey(Base):
    """Building outlines traced from a drone flight, a satellite picture or a ground survey, compared with the permits on the day they were loaded."""
    __tablename__ = "bpm_surveys"
    __table_args__ = (UniqueConstraint("tenant_id", "survey_no", name="uq_bpm_survey"),)

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    survey_no = Column(String(40), nullable=False)
    kind = Column(String(10), nullable=False)             # DRONE, SATELLITE, GROUND
    source = Column(String(200), nullable=False)
    taken_on = Column(Date, nullable=False)
    accuracy_m = Column(Float, nullable=False)            # how far a wall may be from where it is drawn
    height_accuracy_m = Column(Float, nullable=False)
    outlines = Column(Integer, nullable=False)
    known = Column(Integer, nullable=False, default=0)    # outlines of buildings that are on the city's records already
    problems_json = Column(Text, nullable=False, default="[]")
    loaded_by = Column(String(150), nullable=False)
    loaded_at = Column(DateTime, default=utcnow, nullable=False)


class BpmSurveyFind(Base):
    """One building of a survey against its permit. `state`: OK, OVER, BEYOND, EARLY (permit, but no notice of starting) or NO_PERMIT. `answer`: SENT to Town Planning, or LEFT with a reason."""
    __tablename__ = "bpm_survey_finds"
    __table_args__ = (Index("ix_bpm_find_survey", "tenant_id", "survey_no", "state"), Index("ix_bpm_find_app", "tenant_id", "app_no"))

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    survey_no = Column(String(40), nullable=False)
    app_no = Column(String(40), nullable=True)
    name = Column(String(200), nullable=False)
    state = Column(String(10), nullable=False)
    lat = Column(Float, nullable=False)
    lng = Column(Float, nullable=False)
    shape_json = Column(Text, nullable=False)
    area_sqm = Column(Float, nullable=False)
    height_m = Column(Float, nullable=True)
    rows_json = Column(Text, nullable=False, default="[]")  # each measure against the permit
    limits_json = Column(Text, nullable=False, default="[]")  # protected areas it stands in
    answer = Column(String(5), nullable=True)
    note = Column(String(500), nullable=True)
    case_no = Column(String(40), nullable=True)
    answered_by = Column(String(150), nullable=True)
    answered_at = Column(DateTime, nullable=True)
