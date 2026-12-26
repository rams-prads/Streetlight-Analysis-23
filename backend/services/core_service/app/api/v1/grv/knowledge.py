"""
The knowledge base and the assistant (SRS GRV-FR-026). Articles are questions with answers, guides and lists of papers to bring, in
English and the state's language; the content team keeps them. The assistant answers in the language it is asked in, from three
places: the person's own live records (status.py), the articles, and the kinds of complaint. It only repeats what is written there: it
never makes an answer up, and what it cannot answer goes to the content team. WhatsApp will use the same answer() once connected.
"""
import datetime
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.grv_insight_models import GrvArticle, GrvArticleVote, GrvChatQuestion
from app.db.grv_models import GrvCategory, utcnow
from app.db.session import get_read_db, get_write_db
from app.schemas.grv import ArticleIn, ArticleVoteIn, ChatAsk

from .common import (
    GrvContext, bad_request, categories, departments, dumps, get_setting, grv_context, loads, not_found, page, people, short_name,
)
from .status import _public, find_thing, my_things
from .taxonomy import module_names

router = APIRouter()
QUESTIONS_PER_HOUR = 60


# ------------------------------------------------------------------------------------------------
# Articles
# ------------------------------------------------------------------------------------------------

async def _votes(db: AsyncSession, ids: List[str]) -> Dict[str, Tuple[int, int]]:
    if not ids:
        return {}
    rows = await db.execute(select(GrvArticleVote.article_id, func.sum(case((GrvArticleVote.helpful.is_(True), 1), else_=0)), func.count())
                            .where(GrvArticleVote.article_id.in_(ids)).group_by(GrvArticleVote.article_id))
    return {a: (int(yes or 0), n - int(yes or 0)) for a, yes, n in rows.all()}


async def _article_dicts(db: AsyncSession, ctx: GrvContext, rows: List[GrvArticle]) -> List[Dict[str, Any]]:
    depts = await departments(db, ctx.tenant_id)
    out = []
    manager = ctx.can("knowledge.manage")
    votes = await _votes(db, [a.id for a in rows]) if manager else {}
    names = await people(db, [a.updated_by for a in rows]) if manager else {}
    for a in rows:
        d = depts.get(a.department_code)
        x = {"id": a.id, "kind": a.kind, "titleEn": a.title_en, "titleTe": a.title_te, "bodyEn": a.body_en, "bodyTe": a.body_te, "documents": loads(a.documents_json, []),
             "moduleCode": a.module_code, "departmentCode": a.department_code, "departmentEn": d.name_en if d else None, "departmentTe": d.name_te if d else None, "updatedAt": a.updated_at}
        if manager:
            yes, no = votes.get(a.id, (0, 0))
            x.update({"keywords": loads(a.keywords_json, []), "published": a.published, "reviewDueAt": a.review_due_at, "reviewDue": utcnow() > a.review_due_at,
                      "translated": bool(a.title_te and a.body_te), "helpfulYes": yes, "helpfulNo": no, "updatedByName": short_name(names.get(a.updated_by)) or a.updated_by,
                      "mayChange": _may_change(ctx, a.department_code)})
        out.append(x)
    return out


def _may_change(ctx: GrvContext, department_code: Optional[str]) -> bool:
    """The grievance cell keeps every article; a department's officer keeps their own department's."""
    return ctx.can("knowledge.manage") and (ctx.city_wide or department_code in ctx.officer_of)


@router.get("/knowledge")
async def list_articles(search: Optional[str] = Query(None), kind: Optional[str] = Query(None, pattern="^(FAQ|GUIDE|CHECKLIST|)$"),
                        view: Optional[str] = Query(None, pattern="^(review_due|hidden|untranslated|)$"), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                        ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    """What is published, for anyone signed in. The content team also sees what is not published, and what is due for a look."""
    A = GrvArticle
    conds = [A.tenant_id == ctx.tenant_id]
    if not ctx.can("knowledge.manage"):
        conds.append(A.published.is_(True))
    elif view == "review_due":
        conds.append(A.review_due_at < utcnow())
    elif view == "hidden":
        conds.append(A.published.is_(False))
    elif view == "untranslated":
        conds.append(or_(A.title_te.is_(None), A.body_te.is_(None)))
    if kind:
        conds.append(A.kind == kind)
    if (search or "").strip():
        like = f"%{search.strip()}%"
        conds.append(or_(A.title_en.ilike(like), A.title_te.ilike(like), A.body_en.ilike(like), A.body_te.ilike(like), A.keywords_json.ilike(like)))
    total = await db.scalar(select(func.count()).select_from(A).where(*conds)) or 0
    rows = (await db.execute(select(A).where(*conds).order_by(A.title_en).offset(skip).limit(limit))).scalars().all()
    return page(await _article_dicts(db, ctx, list(rows)), total, skip, limit)


async def _article(db: AsyncSession, ctx: GrvContext, article_id: str) -> GrvArticle:
    a = await db.scalar(select(GrvArticle).where(GrvArticle.tenant_id == ctx.tenant_id, GrvArticle.id == article_id))
    if a is None or not (a.published or ctx.can("knowledge.manage")):
        raise not_found("That article was not found. It may have been taken down.")
    return a


async def _fill(db: AsyncSession, ctx: GrvContext, a: GrvArticle, p: ArticleIn) -> None:
    dept = (p.department_code or "").strip().upper() or None
    if dept and dept not in await departments(db, ctx.tenant_id):
        raise bad_request("Choose the department from the list.")
    if not _may_change(ctx, dept):
        raise bad_request("Choose one of your own departments: other departments keep their own articles.")
    module = (p.module_code or "").strip().upper() or None
    if module and module not in await module_names(db):
        raise bad_request("Choose the service from the list.")
    if p.kind == "CHECKLIST" and not p.documents:
        raise bad_request("List at least one paper to bring.")
    a.kind, a.department_code, a.module_code = p.kind, dept, module
    a.title_en, a.title_te, a.body_en, a.body_te = p.title_en.strip(), (p.title_te or "").strip() or None, p.body_en.strip(), (p.body_te or "").strip() or None
    a.documents_json = dumps([{"en": d.en.strip(), "te": (d.te or "").strip() or None} for d in p.documents])
    a.keywords_json = dumps(sorted({" ".join(k.lower().split()) for k in p.keywords if k.strip()}))
    a.published = p.published
    a.updated_by, a.updated_at = ctx.username, utcnow()
    a.review_due_at = utcnow() + datetime.timedelta(days=30 * int((await get_setting(db, ctx.tenant_id, "knowledge"))["reviewMonths"]))


@router.post("/knowledge", status_code=201)
async def add_article(payload: ArticleIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("knowledge.manage")
    a = GrvArticle(tenant_id=ctx.tenant_id, created_by=ctx.username, created_at=utcnow())
    await _fill(db, ctx, a, payload)
    db.add(a)
    if payload.answers_question_id:
        q = await _question(db, ctx, payload.answers_question_id)
        q.dealt_by, q.dealt_at, q.article_id = ctx.username, utcnow(), a.id
    await db.commit()
    return (await _article_dicts(db, ctx, [a]))[0]


@router.put("/knowledge/{article_id}")
async def change_article(article_id: str, payload: ArticleIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    """Saving an article also counts as looking it over: its next review moves on."""
    ctx.require("knowledge.manage")
    a = await _article(db, ctx, article_id)
    if not _may_change(ctx, a.department_code):
        raise bad_request("Another department keeps this article.")
    await _fill(db, ctx, a, payload)
    await db.commit()
    return (await _article_dicts(db, ctx, [a]))[0]


@router.post("/knowledge/{article_id}/helpful")
async def rate_article(article_id: str, payload: ArticleVoteIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    a = await _article(db, ctx, article_id)
    v = await db.scalar(select(GrvArticleVote).where(GrvArticleVote.article_id == a.id, GrvArticleVote.username == ctx.username))
    if v is None:
        v = GrvArticleVote(tenant_id=ctx.tenant_id, article_id=a.id, username=ctx.username)
        db.add(v)
    v.helpful, v.at = payload.helpful, utcnow()
    await db.commit()
    return {"helpful": v.helpful}


# ------------------------------------------------------------------------------------------------
# The assistant
# ------------------------------------------------------------------------------------------------

NUMBER = re.compile(r"(?<![\w-])[A-Za-z]{1,8}(?:-[A-Za-z0-9]{1,12}){1,4}(?![\w-])")
ASKING = ("how ", "what ", "when ", "where ", "which ", "who ", "can i", "do i", "is there", "?", "ఎలా", "ఎప్పుడు", "ఎక్కడ", "ఏమి", "ఏ ", "ఎంత", "ఎవరు")
OWN = (" my ", " mine ", " i owe", " do i ", " have i ", " నా ", " నేను ", " నాకు ")
DUES = (" owe", " due", " to pay", " how much", "బకాయి", "చెల్లించాల్సిన", "ఎంత కట్ట")
STATUS = ("status", "stage", "what happened", "progress", "where is", "స్థితి", "ఎక్కడ ఉంది", "ఏమైంది")
# how people name a service, so "how much water bill do I owe" is answered about water alone
SERVICE_WORDS: Dict[str, Tuple[str, Tuple[str, ...]]] = {
    "PTX": ("ఆస్తి పన్ను", (" property tax", " house tax", "ఆస్తి పన్ను", "ఇంటి పన్ను")), "WTR": ("నీటి బిల్లు", (" water", "నీటి")),
    "TRL": ("వ్యాపార లైసెన్స్", (" trade licen", " shop licen", "వ్యాపార లైసెన్స్", "ట్రేడ్ లైసెన్స్")), "BPM": ("భవన అనుమతి", (" building perm", " building plan", "భవన అనుమతి")),
    "FNC": ("ఫైర్ NOC", (" fire noc", " fire certificate", "ఫైర్")), "GRV": ("ఫిర్యాదులు, RTI", (" complaint", " rti ", "ఫిర్యాదు")),
    "UCH": ("వినియోగ రుసుములు", (" waste charge", " garbage charge", " user charge", " garbage bill", " parking pass", "చెత్త రుసుము", "పార్కింగ్ పాస్")),
    "TPL": ("పట్టణ ప్రణాళిక", (" town planning", " land use", " layout", " plot regular", " lrs ", " hoarding", "భూ వినియోగ", "లేఅవుట్", "హోర్డింగ్", "పట్టణ ప్రణాళిక")),
}
COMMON = {"what", "when", "where", "which", "how", "does", "with", "that", "this", "from", "have", "your", "they", "will", "the", "for", "are", "can", "and", "need", "want", "about"}


# Telugu vowel signs are not letters to \w, so the whole block is kept, with the joiner used inside words
PUNCTUATION = re.compile(r"[^\w\s?\-\u0c00-\u0c7f\u200c]")


def _words(text: str) -> str:
    return f" {' '.join(PUNCTUATION.sub(' ', text.lower()).split())} "


def article_score(text: str, a: GrvArticle) -> float:
    """How well an article fits a question: the words people use for it count in full, words of its title count half."""
    words = _words(text)
    score = float(sum(2 * len(k.split()) for k in loads(a.keywords_json, []) if f" {k}" in words))
    title: Set[str] = {w for w in f"{_words(a.title_en)} {_words(a.title_te or '')}".split() if len(w) > 2 and w not in COMMON}
    return score + 0.5 * sum(f" {w}" in words for w in title)


def complaint_score(text: str, cats: Dict[str, GrvCategory]) -> Tuple[Optional[GrvCategory], float]:
    """The kind of complaint the words point to; in Telugu, through the kind's own name."""
    from .tickets import classify
    cat, score = classify(text, cats)
    if cat:
        return cat, 2.0 * score
    words, best, most = _words(text), None, 0
    for c in cats.values():
        hits = sum(w in words for w in (c.name_te or "").split() if len(w) > 3)
        if c.is_active and hits > most:
            best, most = c, hits
    return best, float(most)


async def answer(db: AsyncSession, ctx: GrvContext, text: str, language: str) -> Dict[str, Any]:
    """What the assistant says to one question, and with what: a live record, the person's own list, an article, or the complaint form."""
    te = language == "te"
    words = _words(text)
    citizen = ctx.can("citizen.self")

    number = NUMBER.search(text)
    if number and any(ch.isdigit() for ch in number.group()):
        x = await find_thing(db, ctx, number.group(), None, "CHAT")
        if x:
            return {"kind": "STATUS", "text": x["text"], "things": [_public(x)]}
        return {"kind": "NONE", "text": "ఆ సంఖ్య మీ రికార్డుల్లో కనిపించలేదు. సంఖ్య సరిచూడండి, లేదా నమోదైన మొబైల్ నంబర్‌తో “నా పనుల స్థితి” పేజీలో వెతకండి." if te else
                "I could not find that number among your records. Check it, or look it up with its registered mobile number on “Where things stand”.", "lookUp": True}

    own = any(w in words for w in OWN)
    if citizen and own and any(w in words for w in DUES + STATUS):
        things = await my_things(db, ctx.tenant_id, ctx.username)
        about_dues = any(w in words for w in DUES)
        shown = [x for x in things if x["amountDue"]] if about_dues else [x for x in things if not x["finished"] and x["kind"] != "DUES"]
        named = [m for m, (_, ways) in SERVICE_WORDS.items() if any(w in words for w in ways)]
        shown = [x for x in shown if not named or x["moduleCode"] in named]
        if named:
            names = await module_names(db)
            about = " / ".join(SERVICE_WORDS[m][0] if te else names.get(m, m) for m in named)
            if about_dues:
                said = (f"{about}: చెల్లించాల్సినవి {len(shown)}." if shown else f"{about}: మీరు చెల్లించాల్సింది ఏమీ లేదు.") if te else \
                       (f"{about}: you have {len(shown)} to pay." if shown else f"{about}: you have nothing to pay now.")
            else:
                said = f"{about}: పురోగతిలో ఉన్నవి {len(shown)}." if te else f"{about}: you have {len(shown)} open." if shown else f"{about}: you have nothing open."
        elif about_dues:
            said = (f"మీరు చెల్లించాల్సినవి {len(shown)} ఉన్నాయి." if shown else "మీరు చెల్లించాల్సింది ఏమీ లేదు.") if te else \
                   (f"You have {len(shown)} to pay." if shown else "You have nothing to pay.")
        else:
            said = (f"పురోగతిలో ఉన్నవి {len(shown)}." if shown else "పురోగతిలో ఏమీ లేవు.") if te else (f"You have {len(shown)} open." if shown else "You have nothing open.")
        return {"kind": "MINE", "text": said, "things": [_public(x) for x in shown[:5]], "more": max(0, len(shown) - 5)}

    rows = (await db.execute(select(GrvArticle).where(GrvArticle.tenant_id == ctx.tenant_id, GrvArticle.published.is_(True)))).scalars().all()
    ranked = sorted(((article_score(text, a), a) for a in rows), key=lambda x: (-x[0], x[1].title_en))
    best = ranked[0] if ranked and ranked[0][0] >= 1 else None
    cat, points = complaint_score(text, await categories(db, ctx.tenant_id))
    asking = any(w in words for w in ASKING)
    if cat and points and (best is None or (not asking and points >= best[0])):
        name = cat.name_te if te and cat.name_te else cat.name_en
        return {"kind": "REPORT", "text": f"ఇది “{name}” లా ఉంది. ఫిర్యాదు నమోదు చేస్తే సంబంధిత బృందానికి వెళ్తుంది." if te else
                f"This sounds like “{name}”. Report it and it goes straight to the team that fixes it.", "categoryCode": cat.code}
    if best:
        also = [a for s, a in ranked[1:4] if s >= max(1, best[0] / 2)]
        a = best[1]
        return {"kind": "ARTICLE", "text": (a.body_te if te and a.body_te else a.body_en), "articleId": a.id, "article": (await _article_dicts(db, ctx, [a]))[0],
                "also": [{"id": x.id, "titleEn": x.title_en, "titleTe": x.title_te} for x in also]}
    return {"kind": "NONE", "text": "దీనికి నా దగ్గర సమాధానం లేదు. మీ ప్రశ్నను సమాచారం రాసే బృందానికి పంపాను. ఇప్పుడే సమాధానం కావాలంటే ఫిర్యాదుల విభాగాన్ని అడగండి." if te else
            "I do not have an answer to that. I have passed your question to the people who write these answers. To have a person answer you, send it to the grievance cell.", "askPerson": True}


@router.post("/chat")
async def chat(payload: ChatAsk, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("chat.ask")
    since = utcnow() - datetime.timedelta(hours=1)
    asked = await db.scalar(select(func.count()).select_from(GrvChatQuestion).where(GrvChatQuestion.tenant_id == ctx.tenant_id, GrvChatQuestion.asked_by == ctx.username, GrvChatQuestion.at >= since)) or 0
    if asked >= QUESTIONS_PER_HOUR:
        raise bad_request("That is a lot of questions in an hour. Try again a little later, or read the guides on this page.")
    language = "te" if any("\u0c00" <= ch <= "\u0c7f" for ch in payload.text) else payload.language
    said = await answer(db, ctx, payload.text, language)
    q = GrvChatQuestion(tenant_id=ctx.tenant_id, language=language, text=payload.text, answer_kind=said["kind"], article_id=said.get("articleId"), asked_by=ctx.username, at=utcnow())
    db.add(q)
    await db.commit()
    return {**said, "id": q.id, "language": language}


async def _question(db: AsyncSession, ctx: GrvContext, question_id: str) -> GrvChatQuestion:
    q = await db.scalar(select(GrvChatQuestion).where(GrvChatQuestion.tenant_id == ctx.tenant_id, GrvChatQuestion.id == question_id))
    if q is None:
        raise not_found("That question was not found.")
    return q


@router.post("/chat/{question_id}/helpful")
async def rate_answer(question_id: str, payload: ArticleVoteIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    q = await _question(db, ctx, question_id)
    if q.asked_by != ctx.username:
        raise not_found("That question was not found.")
    q.helpful = payload.helpful
    await db.commit()
    return {"helpful": q.helpful}


@router.get("/chat/questions")
async def unanswered(search: Optional[str] = Query(None), view: str = Query("waiting", pattern="^(waiting|dealt|all)$"), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                     ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    """Questions the assistant could not answer, or whose answer did not help: what to write next. Who asked is not shown."""
    ctx.require("knowledge.manage")
    Q = GrvChatQuestion
    conds = [Q.tenant_id == ctx.tenant_id, or_(Q.answer_kind == "NONE", Q.helpful.is_(False))]
    if view != "all":
        conds.append(Q.dealt_at.is_(None) if view == "waiting" else Q.dealt_at.is_not(None))
    if (search or "").strip():
        conds.append(Q.text.ilike(f"%{search.strip()}%"))
    total = await db.scalar(select(func.count()).select_from(Q).where(*conds)) or 0
    rows = (await db.execute(select(Q).where(*conds).order_by(Q.at.desc()).offset(skip).limit(limit))).scalars().all()
    titles = dict((await db.execute(select(GrvArticle.id, GrvArticle.title_en).where(GrvArticle.id.in_([q.article_id for q in rows if q.article_id])))).all())
    return page([{"id": q.id, "text": q.text, "language": q.language, "answerKind": q.answer_kind, "article": titles.get(q.article_id), "at": q.at, "dealtAt": q.dealt_at} for q in rows], total, skip, limit)


@router.post("/chat/questions/{question_id}/dealt")
async def deal_with(question_id: str, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("knowledge.manage")
    q = await _question(db, ctx, question_id)
    q.dealt_by, q.dealt_at = ctx.username, utcnow()
    await db.commit()
    return {"ok": True}


async def knowledge_work(db: AsyncSession, ctx: GrvContext) -> Dict[str, Dict[str, int]]:
    """Home page: articles due for a look (an officer's own departments' only), and, for the cell, questions waiting for an answer."""
    A, Q = GrvArticle, GrvChatQuestion
    mine = [] if ctx.city_wide else [A.department_code.in_(sorted(ctx.officer_of))]
    due = await db.scalar(select(func.count()).select_from(A).where(A.tenant_id == ctx.tenant_id, A.review_due_at < utcnow(), *mine)) or 0
    out = {"articles": {"count": due, "late": 0}}
    if ctx.city_wide:
        out["questions"] = {"count": await db.scalar(select(func.count()).select_from(Q).where(
            Q.tenant_id == ctx.tenant_id, Q.dealt_at.is_(None), or_(Q.answer_kind == "NONE", Q.helpful.is_(False)))) or 0, "late": 0}
    return out
