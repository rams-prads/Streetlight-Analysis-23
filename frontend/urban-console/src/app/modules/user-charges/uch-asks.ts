import { map } from 'rxjs/operators';
import { UchDue, UchOptions, UchParkPlace, UchSpace } from '../../core/models/uch.model';
import { UchService } from '../../core/services/uch.service';
import { dateText } from '../../shared/format/pj-format';
import { Ask, AskField, AskValues } from '../../shared/register';
import { dayFrom, modeOptions, openText, monthOptions, num, optionsOf, priceRows, rupees, wardOptions } from './uch-utils';

/** The forms both the public and the staff use to ask for something. `te` gives a citizen the Telugu words. */

const say = (te: boolean) => (en: string, t: string) => (te ? t : en);
const DAYS: [string, string][] = [['Monday', 'సోమవారం'], ['Tuesday', 'మంగళవారం'], ['Wednesday', 'బుధవారం'], ['Thursday', 'గురువారం'], ['Friday', 'శుక్రవారం'], ['Saturday', 'శనివారం'], ['Sunday', 'ఆదివారం']];

/** What the booking form's answers say about when: one event, or a group's days each week for a month. */
function whenOf(v: AskValues): any {
  return v['how'] === 'MONTH'
    ? { passMonth: v['passMonth'], weekdays: (v['weekdays'] || []).map(Number), fromTime: v['fromTime'], toTime: v['toTime'] }
    : { startsAt: v['startsAt'], endsAt: v['endsAt'] };
}

export function bookingAsk(s: UchSpace, o: UchOptions, api: UchService, te = false, day?: string): Ask {
  const L = say(te), group = num(s.groupMonth) ? true : false, once = (v: AskValues) => v['how'] !== 'MONTH', month = (v: AskValues) => v['how'] === 'MONTH';
  const from = day || dayFrom(o.bookLeadDays), last = `${dayFrom(o.bookAheadDays)}T${s.closes}`;
  const ask = (v: any) => ({ spaceCode: s.code, purpose: v.purpose, sharePercent: Number(v.sharePercent), ...whenOf(v) });
  return {
    te, heading: L(`Book ${s.name}`, `${s.name} బుక్ చేయండి`), saveText: L('Send the request', 'అభ్యర్థన పంపండి'), path: '/bookings',
    intro: L(`Open ${openText(s.opens, s.closes)}, for up to ${s.capacity} people. You pay once the request is agreed.`, `${openText(s.opens, s.closes, true)}, ${s.capacity} మంది వరకు. అభ్యర్థన అంగీకరించాక చెల్లించండి.`),
    fields: [
      { key: 'purpose', label: L('What it is for', 'దేని కోసం'), kind: 'select', options: optionsOf(s.purposes, te) },
      { key: 'title', label: L('Name of the event', 'కార్యక్రమం పేరు'), kind: 'text', min: 3 },
      ...(group ? [{ key: 'how', label: L('How often', 'ఎంత తరచుగా'), kind: 'choice', value: 'ONCE', options: [
        { value: 'ONCE', text: L('Once', 'ఒకసారి') }, { value: 'MONTH', text: L('The same hours every week, for a month', 'ఒక నెల పాటు ప్రతి వారం ఒకే సమయం'), help: L(`For a yoga or fitness group, ${rupees(s.groupMonth)} a month`, `యోగా లేదా వ్యాయామ బృందానికి, నెలకు ${rupees(s.groupMonth)}`) }] } as AskField] : []),
      { key: 'startsAt', label: L('Starts', 'ప్రారంభం'), kind: 'moment', cityTime: true, value: `${from}T${s.opens}`, min: `${dayFrom(o.bookLeadDays)}T00:00`, max: last, when: once },
      { key: 'endsAt', label: L('Ends', 'ముగింపు'), kind: 'moment', cityTime: true, value: `${from}T${s.closes}`, max: last, when: once },
      { key: 'passMonth', label: L('Month', 'నెల'), kind: 'select', options: monthOptions(0, 3, true), when: month },
      { key: 'weekdays', label: L('Days of the week', 'వారంలో రోజులు'), kind: 'many', options: DAYS.map(([en, t], i) => ({ value: String(i + 1), text: L(en, t) })), when: month },
      { key: 'fromTime', label: L('From', 'నుండి'), kind: 'time', value: s.opens, when: month },
      { key: 'toTime', label: L('To', 'వరకు'), kind: 'time', when: month },
      { key: 'sharePercent', label: L('How much of it', 'ఎంత భాగం'), kind: 'select', value: '100', options: [{ value: '100', text: L('All of it', 'మొత్తం') }, { value: '50', text: L('Half', 'సగం') }, { value: '25', text: L('A quarter', 'నాలుగో వంతు') }] },
      { key: 'guests', label: L('People expected', 'వచ్చే వారి సంఖ్య'), kind: 'number', min: 1, max: s.capacity },
      { key: 'organiser', label: L('Organiser’s name', 'నిర్వాహకుని పేరు'), kind: 'text', min: 2 },
      { key: 'mobile', label: L('Mobile number', 'మొబైల్ సంఖ్య'), kind: 'mobile' },
      { key: 'policeNo', label: L('Police permission number', 'పోలీసు అనుమతి సంఖ్య'), kind: 'text', optional: true, hint: L(`Needed for more than ${o.policeOver} people. You can add it later.`, `${o.policeOver} మంది కంటే ఎక్కువైతే అవసరం. తర్వాత కూడా జోడించవచ్చు.`), when: (v) => Number(v['guests']) > o.policeOver },
      { key: 'files', label: L('Papers', 'పత్రాలు'), kind: 'files', optional: true },
      { key: 'agrees', label: L('I agree to the conditions of this place', 'ఈ స్థలం నిబంధనలకు నేను అంగీకరిస్తున్నాను'), kind: 'tick', hint: s.conditions.join('. ') },
    ],
    preview: {
      ready: (v) => !!v['purpose'] && (month(v) ? !!v['passMonth'] && v['weekdays'].length > 0 && !!v['fromTime'] && v['toTime'] > v['fromTime'] : !!v['startsAt'] && v['endsAt'] > v['startsAt']),
      load: (b) => api.post('/bookings/price', ask(b)).pipe(map((p: any) => ({
        rows: priceRows([[L('Charge', 'రుసుము'), p.charge], [L('Cleaning', 'శుభ్రత'), p.cleaning], ['GST', p.gst], [L('Deposit, returned if nothing is damaged', 'డిపాజిట్, నష్టం లేకపోతే తిరిగి ఇస్తారు'), p.deposit]], [L('To pay', 'చెల్లించాలి'), p.total]),
        problem: p.problem || undefined, warn: p.warnings, note: p.free ? L('The place is free then.', 'ఆ సమయంలో స్థలం ఖాళీగా ఉంది.') : undefined,
      }))),
    },
    rules: (v) => [[once(v) && !!v['endsAt'] && v['endsAt'] <= v['startsAt'], 'endsAt', L('It must end after it starts', 'ముగింపు ప్రారంభం తర్వాత ఉండాలి')], [month(v) && !!v['toTime'] && v['toTime'] <= v['fromTime'], 'toTime', L('It must end after it starts', 'ముగింపు ప్రారంభం తర్వాత ఉండాలి')]],
    body: (v) => ({ ...ask(v), title: v['title'], organiser: v['organiser'], mobile: v['mobile'], guests: v['guests'], policeNo: v['policeNo'] ?? null, files: v['files'], agrees: v['agrees'] }),
  };
}

/** A permit to use a road: what, where on the map, when; the fee, the departments asked and any clash show as it is filled in. */
export function eventAsk(o: UchOptions, api: UchService, te = false): Ask {
  const L = say(te), route = (v: AskValues) => !!o.eventKinds.find((k) => k.code === v['kind'])?.route, first = `${dayFrom(o.eventLeadDays)}T00:00`;
  return {
    te, heading: L('Ask to use a road', 'రహదారి వాడకానికి అడగండి'), saveText: L('Send the application', 'దరఖాస్తు పంపండి'), path: '/events',
    intro: L(`Ask at least ${o.eventLeadDays} days before. The police and other departments are asked for you.`, `కనీసం ${o.eventLeadDays} రోజుల ముందు అడగండి. పోలీసు, ఇతర శాఖలను మేమే అడుగుతాం.`),
    fields: [
      { key: 'kind', label: L('What it is', 'ఏ కార్యక్రమం'), kind: 'select', options: optionsOf(o.eventKinds, te) },
      { key: 'title', label: L('Name of the event', 'కార్యక్రమం పేరు'), kind: 'text', min: 3 },
      { key: 'startsAt', label: L('Starts', 'ప్రారంభం'), kind: 'moment', cityTime: true, min: first },
      { key: 'endsAt', label: L('Ends', 'ముగింపు'), kind: 'moment', cityTime: true, min: first },
      { key: 'wardId', label: L('Ward', 'వార్డు'), kind: 'select', options: wardOptions(o, te) },
      { key: 'place', label: L('Road and place, in words', 'రహదారి, స్థలం వివరంగా'), kind: 'text', min: 5 },
      { key: 'geometry', label: L('On the map', 'మ్యాప్‌పై'), kind: 'shape', shape: (v) => (route(v) ? 'line' : 'area'), hint: L('A route is drawn along the road; anything that stays in one place is drawn round.', 'మార్గాన్ని రహదారి వెంట గీయండి; ఒకే చోట ఉండేదాన్ని చుట్టూ గీయండి.'), when: (v) => !!v['kind'] },
      { key: 'crowd', label: L('People expected', 'వచ్చే వారి సంఖ్య'), kind: 'number', min: 1 },
      { key: 'organiser', label: L('Organiser’s name', 'నిర్వాహకుని పేరు'), kind: 'text', min: 2 },
      { key: 'mobile', label: L('Mobile number', 'మొబైల్ సంఖ్య'), kind: 'mobile' },
      { key: 'permitNo', label: L('Committee’s permit number', 'కమిటీ అనుమతి సంఖ్య'), kind: 'text', optional: true, hint: L('If your festival committee already has one', 'మీ ఉత్సవ కమిటీకి ఇప్పటికే ఉంటే') },
      { key: 'files', label: L('Papers', 'పత్రాలు'), kind: 'files', optional: true },
      { key: 'agrees', label: L('I agree to the conditions', 'నిబంధనలకు నేను అంగీకరిస్తున్నాను'), kind: 'tick', hint: o.roadConditions.join('. ') },
    ],
    preview: {
      ready: (v) => !!v['kind'] && !!v['wardId'] && !!v['startsAt'] && v['endsAt'] > v['startsAt'] && Number(v['crowd']) > 0 && v['geometry'].length > (route(v) ? 1 : 2),
      load: (b) => api.post('/events/check', { kind: b.kind, wardId: b.wardId, geometry: b.geometry, crowd: b.crowd, startsAt: b.startsAt, endsAt: b.endsAt }).pipe(map((p: any) => {
        const serious = p.clashes.filter((c: any) => c.serious);
        return {
          rows: [{ label: L('Length or size', 'పొడవు లేదా వైశాల్యం'), value: p.lengthM ? `${p.lengthM} m` : `${p.sizeSqm} sq m` }, ...priceRows([[L('Fee', 'రుసుము'), p.fee], [L('Less, for this kind of event', 'ఈ కార్యక్రమానికి తగ్గింపు'), p.concession], ['GST', p.gst], [L('Deposit, returned if nothing is damaged', 'డిపాజిట్, నష్టం లేకపోతే తిరిగి ఇస్తారు'), p.deposit]], [L('To pay if agreed', 'అంగీకరిస్తే చెల్లించాలి'), p.total])],
          problem: serious.length ? serious.map((c: any) => c.text).join('. ') : undefined,
          note: [p.nocs.length ? L(`Asked for you: ${p.nocs.join(', ')}.`, `మీ తరఫున అడిగేవి: ${p.nocs.join(', ')}.`) : '', L(`You will hear by ${dateText(p.decideBy)}.`, `${dateText(p.decideBy, 'te')} లోగా తెలియజేస్తాం.`), p.clashes.length > serious.length ? p.clashes.filter((c: any) => !c.serious).map((c: any) => c.text).join('. ') : ''].filter(Boolean).join(' '),
        };
      })),
    },
    rules: (v) => [[!!v['startsAt'] && !!v['endsAt'] && v['endsAt'] <= v['startsAt'], 'endsAt', L('It must end after it starts', 'ముగింపు ప్రారంభం తర్వాత ఉండాలి')]],
  };
}

export function committeeAsk(o: UchOptions, te = false): Ask {
  const L = say(te), kinds = o.eventKinds.filter((k) => k.yearly);
  return {
    te, heading: L('Standing permit for a festival committee', 'ఉత్సవ కమిటీకి శాశ్వత అనుమతి'), saveText: L('Send the request', 'అభ్యర్థన పంపండి'), path: '/committees',
    intro: L('For a committee that uses the same place every year. The site is checked first; each year’s event is then quicker to ask for.', 'ప్రతి సంవత్సరం అదే స్థలాన్ని వాడే కమిటీకి. ముందు స్థలాన్ని పరిశీలిస్తారు; తర్వాత ప్రతి సంవత్సరం అడగడం సులభం.'),
    fields: [
      { key: 'name', label: L('Name of the committee', 'కమిటీ పేరు'), kind: 'text', min: 3 },
      { key: 'contact', label: L('Who to contact', 'సంప్రదించవలసిన వ్యక్తి'), kind: 'text', min: 2 },
      { key: 'mobile', label: L('Mobile number', 'మొబైల్ సంఖ్య'), kind: 'mobile' },
      { key: 'kind', label: L('What it holds', 'ఏ కార్యక్రమం'), kind: 'select', options: optionsOf(kinds, te) },
      { key: 'wardId', label: L('Ward', 'వార్డు'), kind: 'select', options: wardOptions(o, te) },
      { key: 'years', label: L('For how many years', 'ఎన్ని సంవత్సరాలకు'), kind: 'number', min: 1, max: o.committeeYears, value: o.committeeYears },
      { key: 'place', label: L('Road and place, in words', 'రహదారి, స్థలం వివరంగా'), kind: 'long', min: 5 },
      { key: 'geometry', label: L('On the map', 'మ్యాప్‌పై'), kind: 'shape', shape: (v) => (o.eventKinds.find((k) => k.code === v['kind'])?.route ? 'line' : 'area'), when: (v) => !!v['kind'] },
    ],
  };
}

export function pickupAsk(o: UchOptions, api: UchService, te = false): Ask {
  const L = say(te), kindOf = (code: string) => o.pickupKinds.find((k) => k.code === code);
  return {
    te, heading: L('Ask for a waste pickup', 'చెత్త సేకరణ కోసం అడగండి'), saveText: L('Ask for the pickup', 'సేకరణ కోసం అడగండి'), path: '/pickups',
    fields: [
      { key: 'kind', label: L('What is to be fetched', 'ఏమి తీసుకెళ్లాలి'), kind: 'select', options: o.pickupKinds.map((k) => ({ value: k.code, text: `${(te && k.nameTe) || k.name}` })) },
      { key: 'quantity', label: L('How much', 'ఎంత'), kind: 'number', min: 0.1, max: 100000, hint: o.pickupKinds.map((k) => `${(te && k.nameTe) || k.name}: ${L(`by the ${k.unit}`, k.unit)}`).join(', ') },
      { key: 'pickupOn', label: L('Day', 'రోజు'), kind: 'date', value: dayFrom(Math.max(1, o.pickupLeadDays)), min: dayFrom(o.pickupLeadDays), max: dayFrom(60) },
      { key: 'wardId', label: L('Ward', 'వార్డు'), kind: 'select', options: wardOptions(o, te) },
      { key: 'name', label: L('Name', 'పేరు'), kind: 'text', min: 2 },
      { key: 'mobile', label: L('Mobile number', 'మొబైల్ సంఖ్య'), kind: 'mobile' },
      { key: 'address', label: L('Where it is', 'చిరునామా'), kind: 'long', min: 5 },
      { key: 'note', label: L('Anything the crew should know', 'సిబ్బందికి తెలియాల్సింది'), kind: 'text', optional: true },
    ],
    preview: {
      ready: (v) => !!v['kind'] && Number(v['quantity']) > 0,
      load: (b) => api.get('/pickups/price', { kind: b.kind, quantity: b.quantity }).pipe(map((p: any) => ({ rows: priceRows([[L('Charge', 'రుసుము'), p.charge], ['GST', p.gst]], [L('To pay', 'చెల్లించాలి'), p.total]), note: te ? kindOf(b.kind)?.nameTe : p.working }))),
    },
  };
}

/** A motorist's own ticket, taken by phone; they pay for it online next. `key` stops one tap being counted twice. */
export function parkAsk(api: UchService, p: UchParkPlace, key: string, te = false): Ask {
  const L = say(te), plate = (v: unknown) => String(v || '').replace(/[^A-Za-z0-9]/g, '').toUpperCase();
  const body = (v: AskValues) => ({ placeCode: p.code, vehicleNo: plate(v['vehicleNo']), vehicleClass: v['vehicleClass'], hours: Number(v['hours']), mobile: v['mobile'] || null, idempotencyKey: key });
  return {
    te, heading: L(`Park at ${p.name}`, `${p.name} వద్ద పార్కింగ్`), saveText: L('Take the ticket', 'టికెట్ తీసుకోండి'), path: '/parking/tickets', intro: L('You pay on the next page.', 'తర్వాతి పేజీలో చెల్లిస్తారు.'), body,
    fields: [
      { key: 'vehicleClass', label: L('Vehicle', 'వాహనం'), kind: 'choice', options: p.bays.filter((b) => b.free > 0).map((b) => ({ value: b.code, text: (te && b.nameTe) || b.name })) },
      { key: 'vehicleNo', label: L('Vehicle number', 'వాహన సంఖ్య'), kind: 'text', min: 5, hint: 'TS03AB1234' },
      { key: 'hours', label: L('How many hours', 'ఎన్ని గంటలు'), kind: 'number', min: 1, max: 72, value: 2 },
      { key: 'mobile', label: L('Mobile number', 'మొబైల్ సంఖ్య'), kind: 'mobile', optional: true },
    ],
    preview: {
      ready: (v) => !!v['vehicleClass'] && plate(v['vehicleNo']).length > 7 && Number(v['hours']) >= 1,
      load: (v) => api.post('/parking/price', body(v)).pipe(map((c: any) => ({ rows: priceRows([], [L('To pay', 'చెల్లించాలి'), c.amount]), note: te ? undefined : c.working }))),
    },
  };
}

/** A parking pass: a month's or a year's for anyone, or a resident's permit for a property on that street. */
export function passAsk(o: UchOptions, api: UchService, te = false, place?: UchParkPlace): Ask {
  const L = say(te), resident = (v: AskValues) => v['kind'] === 'RESIDENT';
  return {
    te, heading: L('Get a parking pass', 'పార్కింగ్ పాస్ తీసుకోండి'), saveText: L('Get the pass', 'పాస్ తీసుకోండి'), path: '/parking/passes',
    fields: [
      { key: 'kind', label: L('Which pass', 'ఏ పాస్'), kind: 'choice', value: 'MONTH', options: [{ value: 'MONTH', text: L('Monthly', 'నెలవారీ') }, { value: 'YEAR', text: L('Yearly', 'వార్షిక') }, { value: 'RESIDENT', text: L('Resident’s permit', 'నివాసి అనుమతి'), help: L('For people who live on the street. An officer checks it first.', 'ఆ వీధిలో నివసించేవారికి. ముందు అధికారి పరిశీలిస్తారు.') }] },
      { key: 'placeCode', label: L('Where', 'ఎక్కడ'), kind: 'select', value: place?.code || '', load: () => api.choices<UchParkPlace>('/parking/places', {}, (p) => ({ value: p.code, text: p.name })) },
      { key: 'vehicleClass', label: L('Kind of vehicle', 'వాహన రకం'), kind: 'select', options: optionsOf(o.vehicles, te) },
      { key: 'vehicleNo', label: L('Vehicle number', 'వాహన సంఖ్య'), kind: 'text', min: 4, hint: 'TS03AB1234' },
      { key: 'holder', label: L('Name', 'పేరు'), kind: 'text', min: 2 },
      { key: 'mobile', label: L('Mobile number', 'మొబైల్ సంఖ్య'), kind: 'mobile' },
      { key: 'validFrom', label: L('Starts on', 'ప్రారంభ తేదీ'), kind: 'date', value: dayFrom(0), min: dayFrom(0), max: dayFrom(60) },
      { key: 'months', label: L('For how many months', 'ఎన్ని నెలలకు'), kind: 'number', value: 1, min: 1, max: 12, when: (v) => v['kind'] !== 'YEAR' },
      { key: 'upin', label: L('Property number (UPIN)', 'ఆస్తి సంఖ్య (UPIN)'), kind: 'text', when: resident, hint: L('On your property tax bill', 'మీ ఆస్తి పన్ను బిల్లుపై ఉంటుంది') },
      { key: 'files', label: L('Registration certificate of the vehicle', 'వాహన రిజిస్ట్రేషన్ పత్రం'), kind: 'files', when: resident },
    ],
    body: (v) => ({ ...v, vehicleNo: String(v['vehicleNo'] || '').replace(/[\s-]/g, '').toUpperCase(), months: v['months'] || 12, upin: v['upin'] ?? null, files: v['files'] || [] }),
  };
}

export function concessionAsk(userNo: string, kinds: UchOptions['concessionKinds'], te = false): Ask {
  const L = say(te);
  return {
    te, heading: L('Ask for a concession', 'రాయితీ కోసం అడగండి'), saveText: L('Send the request', 'అభ్యర్థన పంపండి'), path: '/concessions', intro: L(`For account ${userNo}.`, `ఖాతా ${userNo} కోసం.`),
    fields: [
      { key: 'code', label: L('Why', 'కారణం'), kind: 'choice', options: kinds.map((k) => ({ value: k.code, text: (te && k.nameTe) || k.name, help: L(`${k.percent}% off, for up to ${k.maxMonths} months. ${k.proof}.`, `${k.percent}% తగ్గింపు, ${k.maxMonths} నెలల వరకు`) })) },
      { key: 'proofNo', label: L('Number on the proof', 'రుజువుపై సంఖ్య'), kind: 'text', min: 3 },
      { key: 'validFrom', label: L('From', 'నుండి'), kind: 'date', value: dayFrom(0) },
      { key: 'validTo', label: L('To', 'వరకు'), kind: 'date', value: dayFrom(364) },
      { key: 'files', label: L('Copy of the proof', 'రుజువు ప్రతి'), kind: 'files', optional: true },
    ],
    rules: (v) => [[!!v['validTo'] && v['validTo'] <= v['validFrom'], 'validTo', L('Choose a later day', 'తర్వాతి తేదీ ఎంచుకోండి')]],
    body: (v) => ({ ...v, userNo }),
  };
}

export function linkAsk(te = false): Ask {
  const L = say(te);
  return {
    te, heading: L('Add an account to my list', 'నా జాబితాకు ఖాతా జోడించండి'), saveText: L('Add the account', 'ఖాతా జోడించండి'), path: '/mine/link', intro: L('Both are on the bill. The mobile is the one the city has for the account.', 'రెండూ బిల్లుపై ఉంటాయి. మొబైల్ నగరం వద్ద ఉన్నదే ఇవ్వండి.'),
    fields: [{ key: 'userNo', label: L('Account number', 'ఖాతా సంఖ్య'), kind: 'text', min: 3 }, { key: 'mobile', label: L('Mobile number', 'మొబైల్ సంఖ్య'), kind: 'mobile' }],
  };
}

/** Called off by the person who asked or by an officer. */
export function cancelAsk(path: string, what: string, note: string, te = false): Ask {
  const L = say(te);
  return { te, heading: L(`Cancel ${what}`, `${what} రద్దు చేయండి`), intro: note, saveText: L('Cancel it', 'రద్దు చేయండి'), danger: true, path, fields: [{ key: 'reason', label: L('Why', 'కారణం'), kind: 'long', min: 5 }] };
}

export function policeAsk(b: any, te = false): Ask {
  const L = say(te);
  return {
    te, heading: L('Add the police permission', 'పోలీసు అనుమతి జోడించండి'), saveText: L('Save', 'సేవ్ చేయండి'), path: `/bookings/${b.bookingNo}/police`, intro: b.title,
    fields: [{ key: 'policeNo', label: L('Number on the permission', 'అనుమతిపై సంఖ్య'), kind: 'text', min: 3 }, { key: 'files', label: L('Copy of the permission', 'అనుమతి ప్రతి'), kind: 'files', optional: true }],
  };
}


/** Money taken by a person: at a counter, at the door or in the street. `key` stops the same payment being saved twice. */
export function payAsk(o: UchOptions, d: UchDue, key: string): Ask {
  const modes = [...(o.can.includes('payment.collect') ? o.collect.counter : o.collect.door)];
  if (['TICKET', 'PASS', 'ACTION'].includes(d.refType) && !modes.includes('FASTAG')) modes.push('FASTAG');
  const paper = (v: AskValues) => ['CHEQUE', 'DD'].includes(v['mode']), traced = (v: AskValues) => ['UPI', 'CARD', 'FASTAG'].includes(v['mode']), due = Number(d.due);
  return {
    heading: `Take a payment from ${d.name || d.refNo}`, path: '/payments', saveText: 'Take the payment',
    intro: due > 0 ? `${d.kindText} ${d.refNo}: ${rupees(d.due)} to pay.` : `${d.kindText} ${d.refNo}: nothing is owed. What is paid now is kept for the next bill.`,
    fields: [
      ...(d.partAllowed ? [{ key: 'amount', label: 'Amount (₹)', kind: 'money', min: 1, value: due > 0 ? due : '', hint: 'Part of it can be paid' } as AskField] : []),
      { key: 'mode', label: 'Way of paying', kind: 'choice', value: modes[0], options: modeOptions(modes) },
      { key: 'reference', label: 'Reference number', kind: 'text', min: 4, hint: 'From the person’s phone or the machine', when: traced },
      { key: 'chequeNo', label: 'Cheque or draft number', kind: 'text', min: 4, when: paper },
      { key: 'bank', label: 'Bank', kind: 'text', min: 2, when: paper },
      { key: 'instrumentDate', label: 'Date on it', kind: 'date', value: dayFrom(0), when: paper },
      { key: 'payerName', label: 'Paid by', kind: 'text', optional: true, hint: 'If somebody else pays' },
    ],
    body: ({ chequeNo, ...v }) => ({ ...v, reference: chequeNo || v['reference'] || null, amount: d.partAllowed ? v['amount'] : due, refType: d.refType, refNo: d.refNo, idempotencyKey: key }),
  };
}
