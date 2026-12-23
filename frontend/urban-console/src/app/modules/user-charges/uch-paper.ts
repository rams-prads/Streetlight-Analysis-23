import { dateText } from '../../shared/format/pj-format';
import { MODE_TEXT, cityWhen, num, rupees } from './uch-utils';

export type UchPaperKind = 'bill' | 'receipt' | 'notice' | 'permit' | 'ticket';

/** A printed paper, ready to draw: both languages on every line, as each paper goes to people who read one or the other. */
export interface UchPaper {
  heading: string;
  te: string;
  facts: { en: string; te: string; value: string }[];
  lead?: { en: string; te: string };
  sums: { text: string; value: string; tone?: 'em' | 'total' | 'due' }[];
  list?: { heading: string; items: string[] };
  void?: string;
  /** For the page that checks it is genuine. */
  check?: { no: string; code: string };
}

export const PAPER_PATH: Record<UchPaperKind, string> = { bill: '/bills/', receipt: '/receipts/', notice: '/notices/', permit: '/events/', ticket: '/parking/tickets/' };

type Fact = [string, string, string | number | null | undefined];
const facts = (rows: Fact[]) => rows.filter(([, , v]) => v !== null && v !== undefined && v !== '').map(([en, te, v]) => ({ en, te, value: String(v) }));
const PARTS: Record<string, [string, string]> = {
  CURRENT: ['This bill', 'ఈ బిల్లు'], ARREAR: ['Older dues', 'పాత బకాయి'], PENALTY: ['Late fee', 'ఆలస్య రుసుము'], FEE: ['Charge', 'రుసుము'], ADVANCE: ['Paid in advance', 'ముందస్తు చెల్లింపు'], GST: ['GST', 'జీఎస్టీ'], DAMAGE: ['Damage', 'నష్టం'], CHEQUE_RETURN: ['Charge for a returned cheque', 'చెక్కు తిరిగి వచ్చినందుకు రుసుము'], DEPOSIT: ['Deposit, to be returned', 'డిపాజిట్, తిరిగి ఇవ్వబడుతుంది'],
};

/** The words for a receipt's line, kept as "part:head": a fee is named by its head where that says more, a bill by its part. */
function partOf(key: string): [string, string] {
  const [part, head] = key.split(':');
  return (part === 'FEE' && PARTS[head]) || PARTS[part] || ['Charge', 'రుసుము'];
}

export function uchPaper(kind: UchPaperKind, x: any): UchPaper {
  const line = (en: string, te: string, v: any, less = false, tone?: 'em' | 'total' | 'due') => (tone || num(v) ? [{ text: `${te} / ${en}`, value: `${less ? '– ' : ''}${rupees(v)}`, tone }] : []);
  if (kind === 'bill') {
    const t = x.together;
    return {
      heading: 'Waste charge bill', te: 'చెత్త సేకరణ రుసుము బిల్లు',
      facts: facts([['Bill number', 'బిల్లు సంఖ్య', x.billNo], ['Account', 'ఖాతా', x.userNo], ['Name', 'పేరు', x.name], ['Address', 'చిరునామా', x.address], ['Ward', 'వార్డు', x.wardNumber], ['Property', 'ఆస్తి సంఖ్య', x.upin],
        ['Billed as', 'వర్గం', `${x.categoryNameTe ? `${x.categoryNameTe} / ` : ''}${x.categoryName}`], ['For', 'కాలం', x.periodText], ['Bill date', 'బిల్లు తేదీ', dateText(x.createdAt)]]),
      lead: x.working ? { en: x.working, te: '' } : undefined,
      sums: [
        ...line('Charge', 'రుసుము', x.gross, false, 'em'), ...line(`Off, for ${x.missedDays} days not collected`, `సేకరించని ${x.missedDays} రోజులకు తగ్గింపు`, x.rebate, true), ...line('Off, concession', 'రాయితీ', x.concession, true), ...line('GST', 'జీఎస్టీ', x.gst),
        ...line('Older dues', 'పాత బకాయి', x.arrears), ...line('Late fee', 'ఆలస్య రుసుము', x.penalty), ...line('Paid in advance', 'ముందస్తు చెల్లింపు', x.advance, true), ...line('To pay', 'చెల్లించాల్సినది', x.total, false, 'total'),
        { text: 'చివరి తేదీ / Pay by', value: dateText(x.dueDate), tone: 'due' },
      ],
      list: t ? { heading: 'ఈ ఆస్తిపై మొత్తం బకాయి / Everything due on this property today', items: [
        ...(num(t.propertyTax) ? [`Property tax: ${rupees(t.propertyTax)}`] : []), ...(t.water || []).filter((w: any) => num(w.due)).map((w: any) => `Water, ${w.consumerNo}: ${rupees(w.due)}`),
        ...(t.userCharges || []).filter((c: any) => num(c.due)).map((c: any) => `${c.categoryName}, ${c.userNo}: ${rupees(c.due)}`), `Total: ${rupees(t.total)}`] } : undefined,
    };
  }
  if (kind === 'receipt') {
    return {
      heading: 'Receipt', te: 'రసీదు', void: x.status === 'VALID' ? undefined : `This receipt no longer stands. ${x.statusReason || ''}`.trim(),
      facts: facts([['Receipt number', 'రసీదు సంఖ్య', x.receiptNo], ['Date', 'తేదీ', dateText(x.receiptDate)], ['Received from', 'చెల్లించినవారు', x.payerName || x.name], ['For', 'దేనికి', `${x.kindText}, ${x.refNo}`],
        ['Way of paying', 'చెల్లింపు విధానం', MODE_TEXT[x.paymentMode] || x.paymentMode], ['Reference', 'లావాదేవీ సంఖ్య', x.instrumentNo || x.gatewayTxnId], ['Taken by', 'స్వీకరించినవారు', x.channel === 'PORTAL' ? '' : x.collectedBy]]),
      sums: [...Object.entries(x.allocation || {}).flatMap(([k, v]) => line(partOf(k)[0], partOf(k)[1], v)), ...line('Received', 'అందిన మొత్తం', x.amount, false, 'total'), ...line('Still to pay', 'ఇంకా చెల్లించాల్సినది', x.leftToPay)],
      check: { no: x.receiptNo, code: x.verificationCode },
    };
  }
  if (kind === 'notice') {
    return {
      heading: x.stepText, te: 'చెల్లింపు నోటీసు',
      facts: facts([['Notice number', 'నోటీసు సంఖ్య', x.noticeNo], ['Date', 'తేదీ', dateText(x.sentAt)], ['To', 'వీరికి', x.name], ['Address', 'చిరునామా', x.address], ['Account', 'ఖాతా', x.userNo], ['Ward', 'వార్డు', x.wardNumber]]),
      lead: { en: `${rupees(x.amount)} is owed on this account for waste collection. Pay it by ${dateText(x.answerBy)}, or tell the city by then if you think it is wrong. After that day the city may take the next step to recover it.`,
        te: `చెత్త సేకరణకు ఈ ఖాతాపై ${rupees(x.amount)} బకాయి ఉంది. ${dateText(x.answerBy, 'te')} లోగా చెల్లించండి, లేదా తప్పు అనిపిస్తే అప్పటిలోగా తెలియజేయండి. ఆ తర్వాత వసూలుకు తదుపరి చర్య తీసుకోవచ్చు.` },
      sums: [...line('Owed', 'బకాయి', x.amount, false, 'total'), { text: 'చివరి తేదీ / Pay by', value: dateText(x.answerBy), tone: 'due' }],
    };
  }
  if (kind === 'permit') {
    return {
      heading: 'Permit to use a road', te: 'రహదారి వినియోగ అనుమతి', void: x.state === 'CANCELLED' ? 'This permit was cancelled.' : undefined,
      facts: facts([['Permit number', 'అనుమతి సంఖ్య', x.eventNo], ['Event', 'కార్యక్రమం', x.title], ['Kind', 'రకం', `${x.kindTextTe ? `${x.kindTextTe} / ` : ''}${x.kindText}`], ['Organiser', 'నిర్వాహకులు', x.organiser], ['Mobile', 'మొబైల్', x.mobile],
        ['When', 'ఎప్పుడు', x.whenText], ['Where', 'ఎక్కడ', x.place], ['Ward', 'వార్డు', x.wardNumber], ['Length or size', 'పొడవు లేదా వైశాల్యం', x.lengthM ? `${x.lengthM} m` : x.sizeSqm ? `${x.sizeSqm} sq m` : ''], ['People', 'జనం', x.crowd],
        ['Agreed by', 'అంగీకరించిన శాఖలు', (x.nocs || []).filter((n: any) => n.state === 'GIVEN').map((n: any) => `${n.name}${n.no ? ` (${n.no})` : ''}`).join(', ')]]),
      sums: [], list: { heading: 'నిబంధనలు / Conditions', items: x.conditions || [] }, check: x.permitCode ? { no: x.eventNo, code: x.permitCode } : undefined,
    };
  }
  return {
    heading: 'Parking ticket', te: 'పార్కింగ్ టికెట్',
    facts: facts([['Ticket', 'టికెట్', x.ticketNo], ['Vehicle', 'వాహనం', x.vehicleNo], ['Where', 'ఎక్కడ', x.placeName], ['Came in', 'వచ్చిన సమయం', cityWhen(x.enteredAt)], ['Paid until', 'ఇంతవరకు చెల్లించారు', x.passNo ? `Pass ${x.passNo}` : cityWhen(x.paidUntil)]]),
    sums: x.passNo ? [] : line('Charge', 'రుసుము', x.charge, false, 'total'),
  };
}
