"""
First articles of the knowledge base (SRS GRV-FR-026), once per city. They only say how this system works and which papers its own
forms ask for; timings, supply schedules and local fees are for the content team to write, because no module holds them yet.
"""
import datetime
import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.grv_insight_models import GrvArticle
from app.db.grv_models import GrvDepartment, utcnow
from app.db.grv_seed import SEED_ACTOR, TENANT

# kind, department, service, title (English, Telugu), text (English, Telugu), papers, words people use
ARTICLES = [
    ("FAQ", "GENERAL", "GRV", "How do I report a problem?", "సమస్యను ఎలా తెలియజేయాలి?",
     "Open “Report a problem”, choose what is wrong, say where it is and add a photo if you can. You get a complaint number, and an SMS at each step. "
     "You can also call or visit the Citizen Service Desk, or scan the QR code on a street light, bin or toilet.",
     "“సమస్య తెలియజేయండి” తెరిచి, సమస్య ఏమిటో ఎంచుకోండి, ఎక్కడో చెప్పండి, వీలైతే ఫోటో జత చేయండి. మీకు ఫిర్యాదు సంఖ్య వస్తుంది, ప్రతి దశలో SMS వస్తుంది. "
     "సిటిజన్ సర్వీస్ డెస్క్‌కు ఫోన్ చేయవచ్చు లేదా రావచ్చు, లేదా వీధి దీపం, చెత్త డబ్బాపై ఉన్న QR కోడ్ స్కాన్ చేయవచ్చు.",
     [], ["report a problem", "make a complaint", "file a complaint", "register a complaint", "ఫిర్యాదు ఎలా", "ఫిర్యాదు చేయడం"]),
    ("FAQ", "GENERAL", "GRV", "How long will my complaint take?", "నా ఫిర్యాదుకు ఎంత సమయం పడుతుంది?",
     "Each kind of complaint has its own time limit, and you see the date when you send it and on “My complaints”. If the limit passes, the complaint moves up to a senior officer by itself.",
     "ప్రతి రకం ఫిర్యాదుకు సొంత గడువు ఉంటుంది. పంపినప్పుడు, “నా ఫిర్యాదులు”లో ఆ తేదీ కనిపిస్తుంది. గడువు దాటితే ఫిర్యాదు దానంతట అదే సీనియర్ అధికారికి వెళ్తుంది.",
     [], ["how long", "how many days", "time limit", "ఎన్ని రోజులు", "ఎంత సమయం"]),
    ("FAQ", "GENERAL", "GRV", "It was marked fixed, but it is not. What can I do?", "పరిష్కరించామన్నారు, కానీ కాలేదు. ఏమి చేయాలి?",
     "Open the complaint on “My complaints” and choose to reopen it, with a line on what is still wrong. It goes to a more senior officer. The page shows how many days you have to do this.",
     "“నా ఫిర్యాదులు”లో ఆ ఫిర్యాదు తెరిచి, ఇంకా ఏమి మిగిలిందో రాసి మళ్లీ తెరవండి. అది మరింత సీనియర్ అధికారికి వెళ్తుంది. ఎన్ని రోజుల్లో చేయాలో పేజీలో కనిపిస్తుంది.",
     [], ["not fixed", "not solved", "reopen", "open it again", "మళ్లీ తెరవ", "పరిష్కారం కాలేదు"]),
    ("FAQ", "GENERAL", "GRV", "How do I suggest something to the city?", "నగరానికి సూచన ఎలా ఇవ్వాలి?",
     "Open “Have your say” and write your suggestion. It goes to the department it concerns, and they tell you whether it is taken up, and why. The surveys open in your ward are on the same page.",
     "“మీ అభిప్రాయం” తెరిచి మీ సూచన రాయండి. అది సంబంధిత విభాగానికి వెళ్తుంది; స్వీకరించారో లేదో, ఎందుకో వారు చెబుతారు. మీ వార్డులో జరుగుతున్న సర్వేలు కూడా అదే పేజీలో ఉంటాయి.",
     [], ["suggestion", "suggest", "idea for", "survey", "సూచన", "సర్వే"]),
    ("GUIDE", "GENERAL", "GRV", "How do I ask for information under the RTI Act?", "RTI చట్టం కింద సమాచారం ఎలా అడగాలి?",
     "First look at “What the city publishes”: it may already be there. If not, open “Apply for information”, say what you want to know and pay the application fee online. "
     "People below the poverty line pay nothing. The Public Information Officer replies within the time the law gives, and you can appeal from the same page.",
     "ముందుగా “నగరం ప్రచురించేది” చూడండి: అక్కడే ఉండవచ్చు. లేకపోతే “సమాచారం కోసం దరఖాస్తు” తెరిచి, కావాల్సిన సమాచారం రాసి, దరఖాస్తు రుసుము ఆన్‌లైన్‌లో చెల్లించండి. "
     "దారిద్ర్యరేఖకు దిగువన ఉన్నవారికి రుసుము లేదు. చట్టం ఇచ్చిన గడువులోగా పౌర సమాచార అధికారి సమాధానం ఇస్తారు; అదే పేజీ నుంచి అప్పీలు చేయవచ్చు.",
     [], ["rti", "right to information", "information act", "సమాచార హక్కు"]),
    ("GUIDE", "REVENUE", "PTX", "How do I pay my property tax?", "ఆస్తి పన్ను ఎలా చెల్లించాలి?",
     "Open Property Tax. If your property is not there yet, add it with its property number and registered mobile. The page shows what is due; pay it online and the receipt comes at once. You can also pay at the counter with the same number.",
     "ఆస్తి పన్ను తెరవండి. మీ ఆస్తి అక్కడ లేకపోతే ఆస్తి సంఖ్య, నమోదైన మొబైల్‌తో జోడించండి. చెల్లించాల్సింది కనిపిస్తుంది; ఆన్‌లైన్‌లో చెల్లిస్తే వెంటనే రసీదు వస్తుంది. అదే సంఖ్యతో కౌంటర్‌లో కూడా చెల్లించవచ్చు.",
     [], ["pay property tax", "pay my property tax", "pay house tax", "pay tax", "house tax", "ఆస్తి పన్ను", "ఇంటి పన్ను"]),
    ("CHECKLIST", "REVENUE", "PTX", "Papers to change the owner of a property", "ఆస్తి యజమాని పేరు మార్చడానికి కావాల్సిన పత్రాలు",
     "Bring or attach the papers for your reason only. The change is made after an officer checks them.",
     "మీ కారణానికి సంబంధించిన పత్రాలు మాత్రమే తీసుకురండి లేదా జత చేయండి. అధికారి తనిఖీ చేసిన తర్వాత మార్పు జరుగుతుంది.",
     [("Bought: the registered sale deed and the encumbrance certificate", "కొనుగోలు: రిజిస్టర్డ్ విక్రయ పత్రం, ఎన్‌కంబరెన్స్ సర్టిఫికెట్"),
      ("Gift: the registered gift deed", "బహుమతి: రిజిస్టర్డ్ బహుమతి పత్రం"),
      ("Inherited: the death certificate, and the legal heir or succession certificate", "వారసత్వం: మరణ ధృవీకరణ పత్రం, వారసత్వ ధృవీకరణ పత్రం"),
      ("Partition: the registered partition deed", "విభజన: రిజిస్టర్డ్ విభజన పత్రం"),
      ("Court order: a certified copy of the order", "కోర్టు ఉత్తర్వు: ధృవీకరించిన ప్రతి")],
     ["change owner", "change the owner", "change name", "change the name", "mutation", "transfer property", "sale deed", "పేరు మార్పు", "పేరు మార్చ", "మ్యుటేషన్"]),
    ("GUIDE", "WATER", "WTR", "How do I pay my water bill?", "నీటి బిల్లు ఎలా చెల్లించాలి?",
     "Open Water and choose “Pay my bill”. Your connection shows by itself when it is on a property you have added in Property Tax. The receipt comes at once.",
     "నీటి సేవలు తెరిచి “నా బిల్లు చెల్లించండి” ఎంచుకోండి. ఆస్తి పన్నులో జోడించిన ఆస్తికి ఉన్న కనెక్షన్ దానంతట అదే కనిపిస్తుంది. వెంటనే రసీదు వస్తుంది.",
     [], ["pay water bill", "pay my water bill", "water bill", "water charges", "నీటి బిల్లు"]),
    ("GUIDE", "GENERAL", "TRL", "How do I get or renew a trade licence?", "వాణిజ్య లైసెన్సు ఎలా పొందాలి, రెన్యూ చేయాలి?",
     "Open Trade Licences. “Apply for a licence” works out the fee from your trade and area and lists the papers it needs. To renew, press Renew on your licence and pay; the new year’s licence is ready at once. A late fee is added after the last date.",
     "వాణిజ్య లైసెన్సులు తెరవండి. “లైసెన్సుకు దరఖాస్తు” మీ వ్యాపారం, విస్తీర్ణం ఆధారంగా రుసుము లెక్కించి, కావాల్సిన పత్రాలు చూపిస్తుంది. రెన్యూ చేయడానికి మీ లైసెన్సుపై రెన్యూ నొక్కి చెల్లించండి; కొత్త లైసెన్సు వెంటనే వస్తుంది. చివరి తేదీ తర్వాత ఆలస్య రుసుము ఉంటుంది.",
     [], ["trade licence", "trade license", "shop licence", "shop license", "renew licence", "renew my licence", "వాణిజ్య లైసెన్సు", "దుకాణం లైసెన్సు"]),
]


async def seed_articles(db: AsyncSession) -> None:
    if await db.scalar(select(GrvArticle.id).where(GrvArticle.tenant_id == TENANT).limit(1)):
        return
    depts = set((await db.execute(select(GrvDepartment.code).where(GrvDepartment.tenant_id == TENANT))).scalars().all())
    now = utcnow()
    for kind, dept, module, title_en, title_te, body_en, body_te, papers, words in ARTICLES:
        db.add(GrvArticle(tenant_id=TENANT, kind=kind, department_code=dept if dept in depts else None, module_code=module, title_en=title_en, title_te=title_te,
                          body_en=body_en, body_te=body_te, documents_json=json.dumps([{"en": en, "te": te} for en, te in papers], ensure_ascii=False),
                          keywords_json=json.dumps(words, ensure_ascii=False), published=True, review_due_at=now + datetime.timedelta(days=180),
                          created_by=SEED_ACTOR, updated_by=SEED_ACTOR, created_at=now, updated_at=now))
    await db.commit()
