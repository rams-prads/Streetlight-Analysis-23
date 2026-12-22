"""
Module 3 (GRV) tables for information, self-service and insight (SRS GRV-FR-025 to 030). They only add to the module: nothing in
grv_models.py changes. JSON is kept as text, dates as naive UTC, like the rest of the module.
"""
from sqlalchemy import Boolean, Column, Date, DateTime, Float, Index, Integer, Numeric, String, Text, UniqueConstraint

from app.db.grv_models import _uuid, utcnow
from app.db.session import Base


class GrvStatusQuery(Base):
    """One "where does it stand" question answered live from a module (SRS GRV-FR-025): who asked, about which number, and whether
    it was found. Staff can look up other people's dues, so every look-up leaves a trace."""
    __tablename__ = "grv_status_queries"
    __table_args__ = (Index("ix_grv_status_query_asked", "tenant_id", "asked_by", "at"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    number = Column(String(60), nullable=False)
    module_code = Column(String(10), nullable=True)
    found = Column(Boolean, nullable=False)
    channel = Column(String(20), nullable=False)  # PORTAL, WALK_IN, CALL_CENTRE, CHAT
    asked_by = Column(String(150), nullable=False)
    at = Column(DateTime, default=utcnow, nullable=False)


class GrvArticle(Base):
    """One piece of the knowledge base (SRS GRV-FR-026): a question and its answer, a guide to a service, or the papers to bring,
    in English and the state's language. The content team keeps it, and looks at each one again when its review falls due."""
    __tablename__ = "grv_articles"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    kind = Column(String(12), nullable=False)  # FAQ, GUIDE, CHECKLIST
    department_code = Column(String(30), nullable=True)
    module_code = Column(String(10), nullable=True)  # whose page the reader goes to next
    title_en = Column(String(200), nullable=False)
    title_te = Column(String(300), nullable=True)
    body_en = Column(Text, nullable=False)
    body_te = Column(Text, nullable=True)
    documents_json = Column(Text, nullable=False, default="[]")  # [{en, te}]
    keywords_json = Column(Text, nullable=False, default="[]")  # words people use, in either language
    published = Column(Boolean, nullable=False, default=False)
    review_due_at = Column(DateTime, nullable=False)
    created_by = Column(String(150), nullable=False)
    updated_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, nullable=False)


class GrvArticleVote(Base):
    """Whether an article answered the reader's question: one answer a person, the last one counts."""
    __tablename__ = "grv_article_votes"
    __table_args__ = (UniqueConstraint("article_id", "username", name="uq_grv_article_vote"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    article_id = Column(String(36), nullable=False, index=True)
    username = Column(String(150), nullable=False)
    helpful = Column(Boolean, nullable=False)
    at = Column(DateTime, default=utcnow, nullable=False)


class GrvChatQuestion(Base):
    """One question put to the assistant and what it answered with. The ones it could not answer are the content team's list of
    articles to write."""
    __tablename__ = "grv_chat_questions"
    __table_args__ = (Index("ix_grv_chat_asked", "tenant_id", "asked_by", "at"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    channel = Column(String(20), nullable=False, default="PORTAL")  # PORTAL; WHATSAPP once it is connected
    language = Column(String(5), nullable=False, default="en")
    text = Column(String(500), nullable=False)
    answer_kind = Column(String(12), nullable=False)  # STATUS, MINE, ARTICLE, REPORT, NONE
    article_id = Column(String(36), nullable=True)
    helpful = Column(Boolean, nullable=True)
    asked_by = Column(String(150), nullable=False)
    at = Column(DateTime, default=utcnow, nullable=False)
    dealt_by = Column(String(150), nullable=True)
    dealt_at = Column(DateTime, nullable=True)


class GrvSuggestionReply(Base):
    """What the city said to a suggestion (SRS GRV-FR-027): taken up, being looked at, or not taken up, and why. The suggestion
    itself is a complaint-desk ticket of the suggestion sort, so it has a number, a department and a time limit like the rest."""
    __tablename__ = "grv_suggestion_replies"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    ticket_id = Column(String(36), nullable=False, unique=True)
    outcome = Column(String(12), nullable=False)  # ADOPTED, CONSIDERED, DECLINED
    reply = Column(Text, nullable=False)
    replied_by = Column(String(150), nullable=False)
    replied_at = Column(DateTime, default=utcnow, nullable=False)


class GrvSurvey(Base):
    """A perception survey (SRS GRV-FR-027): a few questions put to people ward by ward for a set time. Its smiley questions make a
    score out of 100 for each ward, which the Citizen Happiness Index uses."""
    __tablename__ = "grv_surveys"
    __table_args__ = (UniqueConstraint("tenant_id", "survey_no", name="uq_grv_survey_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    survey_no = Column(String(40), nullable=False)
    title_en = Column(String(200), nullable=False)
    title_te = Column(String(300), nullable=True)
    intro_en = Column(String(500), nullable=True)
    intro_te = Column(String(700), nullable=True)
    questions_json = Column(Text, nullable=False)  # [{id, type: FACES|CHOICE|TEXT, en, te, options: [{en, te}]}]
    ward_ids_json = Column(Text, nullable=False, default="[]")  # empty: every ward
    target_per_ward = Column(Integer, nullable=False)
    opens_on = Column(Date, nullable=False)
    closes_on = Column(Date, nullable=False)
    status = Column(String(10), nullable=False, default="DRAFT")  # DRAFT, OPEN, CLOSED
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    opened_at = Column(DateTime, nullable=True)
    closed_at = Column(DateTime, nullable=True)


class GrvSurveyAnswer(Base):
    """One person's answers to one survey. The person is kept only as a fingerprint, to stop a second answer; results never show it."""
    __tablename__ = "grv_survey_answers"
    __table_args__ = (UniqueConstraint("survey_id", "person_key", name="uq_grv_survey_person"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    survey_id = Column(String(36), nullable=False, index=True)
    person_key = Column(String(64), nullable=False)
    ward_id = Column(String(36), nullable=False, index=True)
    channel = Column(String(15), nullable=False)  # PORTAL, DOORSTEP, CALL
    answers_json = Column(Text, nullable=False)  # {question id: "HAPPY" | option number | text}
    comment = Column(String(1000), nullable=True)
    score = Column(Numeric(5, 2), nullable=False)  # 0 to 100, from the smiley questions
    taken_by = Column(String(150), nullable=True)  # staff who asked; empty when the person answered online
    at = Column(DateTime, default=utcnow, nullable=False)


class GrvHotspot(Base):
    """A place, or one thing, that the same kind of complaint keeps coming from (SRS GRV-FR-028). Found every day from the complaints."""
    __tablename__ = "grv_hotspots"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    kind = Column(String(8), nullable=False)  # PLACE, ASSET
    category_code = Column(String(40), nullable=False)
    department_code = Column(String(30), nullable=False, index=True)
    asset_id = Column(String(36), nullable=True)
    ward_id = Column(String(36), nullable=True, index=True)
    address = Column(String(500), nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    complaints = Column(Integer, nullable=False)
    tickets_json = Column(Text, nullable=False, default="[]")  # ids of the complaints counted
    first_at = Column(DateTime, nullable=False)
    last_at = Column(DateTime, nullable=False)
    status = Column(String(10), nullable=False, default="NEW", index=True)  # NEW, ORDERED, DONE, DISMISSED, QUIET
    settled_at = Column(DateTime, nullable=True)  # work done or set aside: only complaints after this can make a new one here
    settled_by = Column(String(150), nullable=True)
    settled_note = Column(String(500), nullable=True)
    found_at = Column(DateTime, default=utcnow, nullable=False)


class GrvPreventiveOrder(Base):
    """Work to stop a hotspot for good, given to the department that owns it (SRS GRV-FR-028)."""
    __tablename__ = "grv_preventive_orders"
    __table_args__ = (UniqueConstraint("tenant_id", "order_no", name="uq_grv_preventive_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    order_no = Column(String(40), nullable=False)
    hotspot_id = Column(String(36), nullable=False, unique=True)
    department_code = Column(String(30), nullable=False, index=True)
    module_code = Column(String(10), nullable=True)  # the module whose work it is; it takes the order over once it has its own work orders
    work = Column(Text, nullable=False)
    due_on = Column(Date, nullable=False)
    given_to = Column(String(150), nullable=True)
    ordered_by = Column(String(150), nullable=False)
    ordered_at = Column(DateTime, default=utcnow, nullable=False)
    done_note = Column(Text, nullable=True)
    photo_ref = Column(String(80), nullable=True)
    done_by = Column(String(150), nullable=True)
    done_at = Column(DateTime, nullable=True)


class GrvTouchRating(Base):
    """How one dealing with the city felt (SRS GRV-FR-030): a payment, an application or a visit to a counter. Complaints keep
    their answer on the complaint itself. One answer for each dealing."""
    __tablename__ = "grv_touch_ratings"
    __table_args__ = (UniqueConstraint("tenant_id", "kind", "reference", name="uq_grv_touch"), Index("ix_grv_touch_at", "tenant_id", "at"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False)
    kind = Column(String(12), nullable=False)  # PAYMENT, APPLICATION, COUNTER
    module_code = Column(String(10), nullable=False)
    reference = Column(String(60), nullable=False)  # receipt or application number; a number of its own for a counter visit
    rating = Column(Integer, nullable=False)  # 5 happy, 3 neither, 1 unhappy, as on complaints
    comment = Column(String(1000), nullable=True)
    channel = Column(String(20), nullable=False)  # PORTAL, COUNTER
    ward_id = Column(String(36), nullable=True)
    given_by = Column(String(150), nullable=False)  # the citizen, or the staff member who asked at the counter
    at = Column(DateTime, default=utcnow, nullable=False)


class GrvCommitteeReport(Base):
    """The month's good governance report for the Standing Committee (SRS GRV-FR-029), its figures as they were when it was made."""
    __tablename__ = "grv_committee_reports"
    __table_args__ = (UniqueConstraint("tenant_id", "month", name="uq_grv_committee_month"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    month = Column(String(7), nullable=False)  # 2026-12
    figures_json = Column(Text, nullable=False)
    score = Column(Numeric(5, 1), nullable=True)  # the happiness index, for its trend
    made_at = Column(DateTime, default=utcnow, nullable=False)
    remarks = Column(Text, nullable=True)
    placed_on = Column(Date, nullable=True)  # the committee's meeting
    resolution_no = Column(String(80), nullable=True)
    placed_by = Column(String(150), nullable=True)
