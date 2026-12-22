import { RtiAppeal, RtiApplication, RtiInput, RtiPenalty, RtiThirdParty } from '../../core/models/grv.model';
import { PjTone } from '../../shared/ui';
import { dayText } from './grv-utils';

type Lang = 'en' | 'te';
const L = (lang: Lang, en: string, te: string) => (lang === 'te' ? te : en);

/** Where an RTI application stands, as one or two words and a tone. */
export function rtiTag(a: Pick<RtiApplication, 'status' | 'late' | 'decision'>, lang: Lang = 'en'): { tone: PjTone; text: string } {
  if (a.status === 'WITH_PIO' && a.late) return { tone: 'problem', text: L(lang, 'Late', 'ఆలస్యం') };
  switch (a.status) {
    case 'FEE_DUE': return { tone: 'pending', text: L(lang, 'Fee to pay', 'రుసుము చెల్లించాలి') };
    case 'WITH_PIO': return { tone: 'info', text: L(lang, 'With the PIO', 'PIO వద్ద') };
    case 'COPY_FEE_DUE': return { tone: 'pending', text: L(lang, 'Copy fee to pay', 'ప్రతుల రుసుము') };
    case 'REPLIED':
      if (a.decision === 'REFUSED') return { tone: 'neutral', text: L(lang, 'Refused', 'నిరాకరించారు') };
      if (a.decision === 'PARTLY') return { tone: 'done', text: L(lang, 'Answered in part', 'పాక్షికంగా ఇచ్చారు') };
      return { tone: 'done', text: L(lang, 'Answered', 'సమాధానం ఇచ్చారు') };
    case 'TRANSFERRED': return { tone: 'neutral', text: L(lang, 'Transferred', 'బదిలీ చేశారు') };
    default: return { tone: 'neutral', text: a.status };
  }
}

/** "Reply due in 12 days", "3 days late", "Answered in time". */
export function rtiDueText(a: RtiApplication, lang: Lang = 'en'): string {
  if (a.status === 'REPLIED') return a.repliedInTime ? L(lang, 'Answered in time', 'సమయానికి సమాధానం') : L(lang, 'Answered late', 'ఆలస్యంగా సమాధానం');
  if (a.status === 'TRANSFERRED') return L(lang, 'Sent to another office', 'మరో కార్యాలయానికి పంపారు');
  if (a.status === 'FEE_DUE') return L(lang, 'Starts when the fee is paid', 'రుసుము చెల్లించాక మొదలవుతుంది');
  if (a.status === 'COPY_FEE_DUE') return L(lang, 'Paused until the copy fee is paid', 'ప్రతుల రుసుము వరకు ఆగింది');
  const d = a.daysLeft ?? 0;
  if (d < 0) { const n = Math.ceil(-d); return L(lang, `${n} day${n === 1 ? '' : 's'} late`, `${n} రోజులు ఆలస్యం`); }
  if (d < 1) { const h = Math.max(1, Math.round(d * 24)); return L(lang, `Due in ${h} hour${h === 1 ? '' : 's'}`, `${h} గంటల్లో`); }
  const n = Math.floor(d);
  return L(lang, `Due in ${n} day${n === 1 ? '' : 's'}`, `${n} రోజుల్లో`);
}

export function rtiAppealTag(p: Pick<RtiAppeal, 'status' | 'late' | 'decision' | 'level'>, lang: Lang = 'en'): { tone: PjTone; text: string } {
  if (p.status === 'DECIDED') {
    if (p.decision === 'DISMISSED') return { tone: 'neutral', text: L(lang, 'Dismissed', 'కొట్టివేశారు') };
    return { tone: 'done', text: p.decision === 'PARTLY' ? L(lang, 'Allowed in part', 'పాక్షికంగా అనుమతి') : L(lang, 'Allowed', 'అనుమతించారు') };
  }
  if (p.late) return { tone: 'problem', text: L(lang, 'Late', 'ఆలస్యం') };
  if (p.status === 'HEARING') return { tone: 'info', text: L(lang, 'Hearing set', 'విచారణ నిర్ణయం') };
  if (p.status === 'WITH_SIC') return { tone: 'info', text: L(lang, 'With the Commission', 'కమిషన్ వద్ద') };
  return { tone: 'pending', text: L(lang, 'Filed', 'దాఖలైంది') };
}

/** Where a third party stands: asked, answered, and what was decided. */
export function thirdPartyTag(t: Pick<RtiThirdParty, 'waiting' | 'response' | 'outcome'>): { tone: PjTone; text: string } {
  if (t.outcome === 'GIVEN') return { tone: 'done', text: t.response === 'OBJECTS' ? 'Given over their objection' : 'Information given' };
  if (t.outcome === 'WITHHELD') return { tone: 'neutral', text: 'Not given' };
  if (t.response) return t.response === 'AGREES' ? { tone: 'done', text: 'Agrees' } : { tone: 'problem', text: 'Objects' };
  return t.waiting ? { tone: 'pending', text: 'Waiting for their answer' } : { tone: 'neutral', text: 'No answer in time' };
}

/** Where a PIO's question to a department stands. */
export function rtiInputTag(i: Pick<RtiInput, 'status' | 'late'>): { tone: PjTone; text: string } {
  switch (i.status) {
    case 'ANSWERED': return { tone: 'done', text: 'Answered' };
    case 'NOT_HELD': return { tone: 'neutral', text: 'Not held there' };
    case 'CLOSED': return { tone: 'neutral', text: 'No longer needed' };
    default: return i.late ? { tone: 'problem', text: 'Late' } : { tone: 'pending', text: 'Waiting for an answer' };
  }
}

/** What became of a penalty from the Information Commission. */
export function penaltyTag(n: Pick<RtiPenalty, 'status' | 'amount'>): { tone: PjTone; text: string } {
  if (!n.amount) return { tone: 'pending', text: 'Action recommended' };
  switch (n.status) {
    case 'RECOVERED': return { tone: 'done', text: 'Recovered' };
    case 'STAYED': return { tone: 'neutral', text: 'Stayed' };
    case 'SET_ASIDE': return { tone: 'neutral', text: 'Set aside' };
    default: return { tone: 'problem', text: 'To be recovered' };
  }
}

/** Today's date in India as a date field holds it, whatever the computer's clock is set to. */
export function todayInIndia(): string {
  return new Date(Date.now() + 5.5 * 3600 * 1000).toISOString().slice(0, 10);
}

const DECISION: { [k: string]: [string, string] } = {
  GRANTED: ['Information given', 'సమాచారం ఇచ్చారు'], PARTLY: ['Information given in part', 'పాక్షికంగా ఇచ్చారు'],
  REFUSED: ['Information refused', 'సమాచారం నిరాకరించారు'], ALLOWED: ['Appeal allowed', 'అప్పీలు అనుమతించారు'],
  DISMISSED: ['Appeal dismissed', 'అప్పీలు కొట్టివేశారు'],
};

export function decisionText(d: string | null | undefined, lang: Lang = 'en', appeal = false): string {
  if (!d) return '–';
  if (appeal && d === 'PARTLY') return L(lang, 'Appeal allowed in part', 'అప్పీలు పాక్షికంగా అనుమతి');
  const x = DECISION[d];
  return x ? L(lang, x[0], x[1]) : d;
}

const ACTIONS: { [k: string]: [string, string] } = {
  RECEIVED: ['Received', 'అందింది'], FEE_PAID: ['Fee paid', 'రుసుము చెల్లించారు'], FEE_EXEMPT: ['No fee', 'రుసుము లేదు'],
  ROUTED: ['Sent to the PIO', 'PIOకి పంపారు'], TRANSFERRED_OUT: ['Transferred', 'బదిలీ చేశారు'],
  COPY_FEE_ASKED: ['Fee for copies asked', 'ప్రతుల రుసుము కోరారు'], COPY_FEE_PAID: ['Fee for copies paid', 'ప్రతుల రుసుము చెల్లించారు'],
  COPY_FEE_EXEMPT: ['Copies free', 'ప్రతులు ఉచితం'], REPLIED: ['Reply given', 'సమాధానం ఇచ్చారు'], NOTE: ['Note', 'గమనిక'],
  DEEMED_REFUSAL: ['No reply in time', 'గడువులో సమాధానం లేదు'], FIRST_APPEAL: ['First appeal', 'మొదటి అప్పీలు'],
  SECOND_APPEAL: ['Second appeal', 'రెండవ అప్పీలు'], HEARING: ['Hearing set', 'విచారణ నిర్ణయం'],
  APPEAL_EXTENDED: ['More time to decide', 'నిర్ణయానికి అదనపు సమయం'], APPEAL_DECIDED: ['Appeal decided', 'అప్పీలుపై నిర్ణయం'],
  APPEAL_ORDER: ['Back with the PIO', 'తిరిగి PIOకి'], SIC_UPDATE: ['Information Commission', 'సమాచార కమిషన్'],
  PENALTY: ['Penalty from the Commission', 'కమిషన్ జరిమానా'],
  INPUT_ASKED: ['Department asked', 'విభాగాన్ని అడిగారు'], INPUT_ANSWERED: ['Department answered', 'విభాగం సమాధానం'],
  THIRD_PARTY_NOTICE: ['Third party written to', 'మూడవ పక్షానికి నోటీసు'], THIRD_PARTY_TIME: ['More time to reply', 'సమాధానానికి అదనపు సమయం'],
  THIRD_PARTY_ANSWER: ['Third party answered', 'మూడవ పక్షం సమాధానం'], THIRD_PARTY_DECIDED: ['Third party told', 'మూడవ పక్షానికి తెలిపారు'],
};

export function rtiActionText(a: string, lang: Lang = 'en'): string {
  const x = ACTIONS[a];
  return x ? L(lang, x[0], x[1]) : a;
}

const MODES: { [k: string]: string } = {
  ONLINE: 'Online', CASH: 'Cash', DEMAND_DRAFT: 'Demand draft', POSTAL_ORDER: 'Indian postal order', COURT_FEE_STAMP: 'Court-fee stamp',
};
export const FEE_MODES = Object.keys(MODES);
export function feeModeText(m: string | null | undefined): string {
  return m ? MODES[m] || m : '–';
}

const RTI_CHANNELS: { [k: string]: [string, string] } = {
  PORTAL: ['Online', 'ఆన్‌లైన్'], WALK_IN: ['At the counter', 'కౌంటర్ వద్ద'], POST: ['By post', 'పోస్టు ద్వారా'], EMAIL: ['By e-mail', 'ఇ-మెయిల్'],
  STATE_PORTAL: ['State RTI portal', 'రాష్ట్ర RTI పోర్టల్'],
};
export const RTI_STAFF_CHANNELS = ['WALK_IN', 'POST', 'EMAIL', 'STATE_PORTAL'];
export function rtiChannelText(c: string, lang: Lang = 'en'): string {
  const x = RTI_CHANNELS[c];
  return x ? L(lang, x[0], x[1]) : c;
}

/** "Rs 10" or "Rs 2.50". */
export function rupees(n: number | null | undefined): string {
  if (n == null) return '–';
  return `Rs ${n.toLocaleString('en-IN', { minimumFractionDigits: Number.isInteger(n) ? 0 : 2, maximumFractionDigits: 2 })}`;
}

/** The fee line: "Rs 10, paid online (SIM-PG-…)" or "None: below the poverty line". */
export function feeText(a: RtiApplication, lang: Lang = 'en'): string {
  if (a.feeStatus === 'EXEMPT') return L(lang, 'None: below the poverty line', 'లేదు: దారిద్ర్యరేఖకు దిగువ');
  if (a.feeStatus === 'DUE') return L(lang, `${rupees(a.feeAmount)}, not paid yet`, `${rupees(a.feeAmount)}, ఇంకా చెల్లించలేదు`);
  const how = a.feeMode === 'ONLINE' ? 'online' : a.feeMode === 'CASH' ? 'in cash' : `by ${feeModeText(a.feeMode).toLowerCase()}`;
  const when = a.feePaidAt ? ` on ${dayText(a.feePaidAt)}` : '';
  return L(lang, `${rupees(a.feeAmount)}, paid ${how}${when}`, `${rupees(a.feeAmount)}, చెల్లించారు${a.feePaidAt ? ` ${dayText(a.feePaidAt)}` : ''}`);
}
