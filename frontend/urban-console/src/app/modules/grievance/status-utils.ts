import { GrvThing } from '../../core/models/grv.model';
import { PjItem } from '../../shared/citizen/citizen-ui.components';
import { moneyExact } from '../../shared/format/pj-format';
import { PjTone } from '../../shared/ui';
import { dayText } from './grv-utils';

type Say = (en: string, te?: string) => string;

/** Where a citizen acts on a thing: its own module's page. Complaints open here instead. */
const PAGES: { [module: string]: string } = {
  PTX: '/modules/ptx', WTR: '/modules/wtr', TRL: '/modules/trl', UCH: '/modules/uch', BPM: '/modules/bpm', FNC: '/modules/fnc', TPL: '/modules/tpl', GRV: '/modules/grv/citizen/rti',
};

/** The page of a service, from its module code. */
export function modulePage(code: string): string {
  return PAGES[code] ?? '/dashboard';
}

export function thingPage(x: GrvThing): string {
  return PAGES[x.moduleCode] ?? '/dashboard';
}

/** The state of a thing as one word and a tone. */
export function thingTag(x: GrvThing, L: Say): { tone: PjTone; text: string } {
  if (x.overdue) return { tone: 'problem', text: L('Late', 'ఆలస్యం') };
  if (x.amountDue) return { tone: 'pending', text: L('To pay', 'చెల్లించాలి') };
  if (x.needsYou) return { tone: 'pending', text: L('Needs you', 'మీ కోసం') };
  if (x.finished) return { tone: 'neutral', text: L('Finished', 'పూర్తయింది') };
  if (x.kind === 'DUES' || x.kind === 'LICENCE') return { tone: 'done', text: L('Nothing to do', 'చేయాల్సింది లేదు') };
  return { tone: 'info', text: L('In progress', 'పనిలో ఉంది') };
}

/** "₹1,890.00, was due 31 Mar 2026"; empty when nothing is owed. */
export function thingMoney(x: GrvThing, L: Say): string {
  if (!x.amountDue) return '';
  if (!x.dueOn) return moneyExact(x.amountDue);
  return `${moneyExact(x.amountDue)}, ${x.overdue ? L('was due', 'గడువు ముగిసింది') : L('by', 'గడువు')} ${dayText(x.dueOn)}`;
}

export function thingItem(x: GrvThing, L: Say): PjItem {
  const tag = thingTag(x, L);
  return { id: x.number, title: x.title, sub: `${x.number} · ${x.text}`, value: thingMoney(x, L), tag: tag.text, tone: tag.tone };
}
