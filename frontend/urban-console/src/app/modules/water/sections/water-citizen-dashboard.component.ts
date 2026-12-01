import { Component, DestroyRef, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { CommonModule } from '@angular/common';
import { WaterI18nService } from '../../../core/services/water-i18n.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dmy } from '../water-utils';

type Status = 'paid' | 'part' | 'due' | 'overdue';

/** One line of a bill: a slab of water, or a charge that does not depend on usage. */
interface Part {
  key: string;
  color: string;
  label: string;
  note: string;
  amount: number;
  share: number;
}

interface Month {
  bill: any;
  key: string;
  short: string;
  long: string;
  year: string;
  kl: number;
  amount: number;
  unpaid: number;
  status: Status;
  days: number;
}

const DAY = 86_400_000;
const CENT = 0.005;

/**
 * The citizen's water account at a glance: what is due, how much water each month took, and what each bill is made of.
 * Choosing a month (pointer, touch or arrow keys) moves the tank, the bill breakdown and the summary together.
 */
@Component({
  selector: 'app-water-citizen-dashboard',
  standalone: true,
  imports: [CommonModule, IconComponent],
  templateUrl: './water-citizen-dashboard.component.html',
})
export class WaterCitizenDashboardComponent {
  account = input.required<any>();
  pay = output<void>();
  openBill = output<any>();
  openComplaints = output<void>();

  i18n = inject(WaterI18nService);
  dmy = dmy;

  mode = signal<'usage' | 'amount'>('usage');
  private picked = signal<string>('');
  /** The amount shown in the hero while it counts up to what is due. */
  shownDue = signal(0);
  private frame = 0;

  constructor() {
    effect(() => {
      const target = this.due();
      untracked(() => this.countTo(target));
    });
    inject(DestroyRef).onDestroy(() => cancelAnimationFrame(this.frame));
  }

  L(en: string, te: string): string {
    return this.i18n.lang() === 'te' ? te : en;
  }

  due = computed<number>(() => Math.max(0, this.account().dues.netPayable));
  /** Usage can be drawn only for a metered connection that has been billed on its readings. */
  metered = computed<boolean>(() => !!this.account().isMetered && (this.account().bills || []).some((b: any) => b.consumptionKl > 0));
  showing = computed(() => (this.metered() ? this.mode() : 'amount'));

  /**
   * The last bills, oldest first. What is unpaid comes from the account's own dues (the ledger), placed on the newest bills
   * first because payments settle the oldest. Receipts are not matched to bills: a cancelled one would show a bill as paid.
   */
  months = computed<Month[]>(() => {
    const a = this.account();
    const locale = this.i18n.lang() === 'te' ? 'te-IN' : 'en-IN';
    const today = startOfDay(new Date());
    let owed = Math.max(0, a.dues.current + a.dues.arrears - (a.dues.advanceHeld || 0));
    const newestFirst = [...(a.bills || [])].sort((x: any, y: any) => y.periodFrom.localeCompare(x.periodFrom));
    const list = newestFirst.map((b: any): Month => {
      const unpaid = Math.min(b.currentDemand, owed);
      owed -= unpaid;
      const from = localDate(b.periodFrom);
      const past = localDate(b.dueDate) < today;
      return {
        bill: b, key: b.billNo, kl: b.consumptionKl, amount: b.currentDemand, unpaid,
        short: from.toLocaleDateString(locale, { month: 'short' }),
        long: from.toLocaleDateString(locale, { month: 'long', year: 'numeric' }),
        year: String(from.getFullYear()),
        days: Math.round((localDate(b.periodTo).getTime() - from.getTime()) / DAY) + 1,
        status: unpaid <= CENT ? 'paid' : past ? 'overdue' : unpaid < b.currentDemand - CENT ? 'part' : 'due',
      };
    });
    return list.reverse();
  });

  selected = computed<Month | null>(() => {
    const list = this.months();
    return list.find((m) => m.key === this.picked()) || list[list.length - 1] || null;
  });
  previous = computed<Month | null>(() => {
    const at = this.months().findIndex((m) => m === this.selected());
    return at > 0 ? this.months()[at - 1] : null;
  });

  /** The oldest bill still unpaid decides what the hero says about the date. */
  private firstUnpaid = computed<Month | null>(() => this.months().find((m) => m.unpaid > CENT) || null);
  unpaidCount = computed(() => this.months().filter((m) => m.unpaid > CENT).length);
  overdue = computed(() => this.firstUnpaid()?.status === 'overdue');
  dueLine = computed(() => {
    const m = this.firstUnpaid();
    if (this.due() <= CENT) return this.L('Everything is paid. Thank you.', 'అన్నీ చెల్లించారు. ధన్యవాదాలు.');
    if (!m) return this.L('Includes charges other than your monthly bills.', 'నెలవారీ బిల్లులు కాకుండా ఇతర ఛార్జీలు ఉన్నాయి.');
    const n = this.unpaidCount();
    const bills = n === 1 ? this.L('1 bill', '1 బిల్లు') : this.L(`${n} bills`, `${n} బిల్లులు`);
    return m.status === 'overdue'
      ? this.L(`${bills} to pay. The oldest was due on ${dmy(m.bill.dueDate)}.`, `${bills} చెల్లించాలి. పాత బిల్లు గడువు ${dmy(m.bill.dueDate)}.`)
      : this.L(`${bills} to pay by ${dmy(m.bill.dueDate)}.`, `${bills} ${dmy(m.bill.dueDate)} లోపు చెల్లించాలి.`);
  });
  /** Late fees and other charges, which belong to the account rather than to a month. */
  extras = computed<number>(() => (this.account().dues.penalty || 0) + (this.account().dues.fees || 0));

  openIssues = computed<any[]>(() => (this.account().complaints || []).filter((c: any) => c.status !== 'CLOSED'));

  // ---- the chart ----
  value(m: Month): number {
    return this.showing() === 'usage' ? m.kl : m.amount;
  }
  average = computed(() => {
    const list = this.months();
    return list.length ? list.reduce((n, m) => n + this.value(m), 0) / list.length : 0;
  });
  /** Room is left above the tallest bar for its label. */
  private top = computed(() => Math.max(1, ...this.months().map((m) => this.value(m))) * 1.15);
  height(m: Month): number {
    return Math.max(0.03, this.value(m) / this.top());
  }
  averageAt = computed(() => this.average() / this.top());
  format(v: number): string {
    return this.showing() === 'usage' ? `${trim(v)} kL` : `₹${Math.round(v).toLocaleString('en-IN')}`;
  }

  pick(m: Month): void {
    this.picked.set(m.key);
  }
  onKey(e: KeyboardEvent): void {
    const list = this.months();
    const at = list.findIndex((m) => m === this.selected());
    const next = e.key === 'ArrowRight' ? Math.min(list.length - 1, at + 1) : e.key === 'ArrowLeft' ? Math.max(0, at - 1)
      : e.key === 'Home' ? 0 : e.key === 'End' ? list.length - 1 : -1;
    if (next < 0) return;
    e.preventDefault();
    this.picked.set(list[next].key);
    (e.currentTarget as HTMLElement).querySelectorAll<HTMLButtonElement>('.wtr-dash-col')[next]?.focus();
  }

  statusText(s: Status): string {
    return s === 'paid' ? this.L('Paid', 'చెల్లించారు') : s === 'overdue' ? this.L('Overdue', 'గడువు దాటింది')
      : s === 'part' ? this.L('Part paid', 'కొంత చెల్లించారు') : this.L('Due', 'బకాయి');
  }
  chip(s: Status): string {
    return s === 'paid' ? 'PAID' : s === 'overdue' ? 'ARREARS' : 'DUE';
  }
  icon(s: Status): string {
    return s === 'paid' ? 'ri-check-line' : s === 'overdue' ? 'ri-error-warning-line' : 'ri-time-line';
  }
  colLabel(m: Month): string {
    const usage = this.metered() ? `${trim(m.kl)} kL, ` : '';
    return `${m.long}: ${usage}₹${m.amount.toFixed(2)}, ${this.statusText(m.status)}`;
  }

  // ---- the tank ----
  private slabs(m: Month | null): any[] {
    return (m?.bill.slabBreakup || []).filter((r: any) => r.label === 'SLAB');
  }
  /** Where the next, dearer slab starts, when the chosen bill shows one. */
  slabLimit = computed<number | null>(() => {
    const slabs = this.slabs(this.selected());
    return slabs.length && slabs[0].toKl ? slabs[0].toKl : null;
  });
  /** One scale for every month, so the level can be compared as the citizen moves between them. */
  private tankTop = computed(() => Math.max(1, this.slabLimit() || 0, ...this.months().map((m) => m.kl)) * 1.2);
  level = computed(() => (this.selected()?.kl || 0) / this.tankTop());
  slabAt = computed(() => (this.slabLimit() || 0) / this.tankTop());
  litresADay = computed(() => {
    const m = this.selected();
    return m && m.days > 0 ? Math.round((m.kl * 1000) / m.days) : 0;
  });

  /** One plain sentence on how this month compares and whether the dearer rate applied. */
  insight = computed<string>(() => {
    const m = this.selected();
    if (!m || !this.metered()) return '';
    const out: string[] = [];
    if (m.bill.basis === 'AVERAGE') out.push(this.L('Estimated from your average, as there was no meter reading.', 'మీటర్ రీడింగ్ లేనందున సగటు ఆధారంగా అంచనా.'));
    const p = this.previous();
    if (p) {
      const d = round(m.kl - p.kl);
      out.push(d === 0 ? this.L(`Same as ${p.short}.`, `${p.short} నెలతో సమానం.`)
        : d > 0 ? this.L(`${trim(d)} kL more than ${p.short}.`, `${p.short} కంటే ${trim(d)} kL ఎక్కువ.`)
        : this.L(`${trim(-d)} kL less than ${p.short}.`, `${p.short} కంటే ${trim(-d)} kL తక్కువ.`));
    }
    const slabs = this.slabs(m);
    const limit = this.slabLimit();
    if (limit !== null) {
      const over = round(slabs.slice(1).reduce((n: number, s: any) => n + s.units, 0));
      out.push(over > 0
        ? this.L(`${trim(over)} kL went past ${trim(limit)} kL and cost a higher rate.`, `${trim(over)} kL, ${trim(limit)} kL దాటి ఎక్కువ రేటుతో లెక్కించబడింది.`)
        : this.L(`All of it was at the lowest rate (up to ${trim(limit)} kL).`, `మొత్తం తక్కువ రేటులోనే (${trim(limit)} kL వరకు).`));
    }
    return out.join(' ');
  });

  // ---- what the bill is made of ----
  parts = computed<Part[]>(() => {
    const b = this.selected()?.bill;
    if (!b) return [];
    const raw: Omit<Part, 'share'>[] = [];
    let slab = 0;
    // the breakup lists slabs beside other rows (top-up, flat rate, free allowance, how an estimate was made)
    for (const r of b.slabBreakup || []) {
      if (r.label === 'SLAB') {
        const first = slab++ === 0;
        if (r.amount > CENT) {
          raw.push({ key: first ? 'water' : `higher${slab}`, color: first ? 'water' : 'higher', amount: r.amount, note: `${trim(r.units)} kL × ₹${trim(r.rate)}`,
            label: first ? this.L('Water', 'నీరు') : this.L('Water at higher rate', 'ఎక్కువ రేటు నీరు') });
        }
      } else if (r.label === 'MINIMUM_CHARGE_TOP_UP' && r.amount > CENT) {
        raw.push({ key: 'topup', color: 'topup', label: this.L('Minimum charge top-up', 'కనీస ఛార్జీ సర్దుబాటు'), amount: r.amount,
          note: this.L('Brings water up to the minimum monthly charge', 'కనీస నెలవారీ ఛార్జీకి సరిచేయడానికి') });
      } else if (r.label === 'FLAT_RATE' && r.amount > CENT) {
        raw.push({ key: 'water', color: 'water', label: this.L('Water, flat rate', 'నీరు, స్థిర రేటు'), amount: r.amount,
          note: this.L('No meter, so the same each month', 'మీటర్ లేదు, ప్రతి నెలా ఒకటే') });
      }
    }
    const rest = round(b.waterCharge - raw.reduce((n, p) => n + p.amount, 0));
    if (rest > CENT) raw.push({ key: 'other', color: 'other', label: this.L('Other water charge', 'ఇతర నీటి ఛార్జీ'), note: '', amount: rest });
    if (b.fixedCharge > CENT) raw.push({ key: 'fixed', color: 'fixed', label: this.L('Fixed charge', 'స్థిర ఛార్జీ'), note: this.L('Same every month', 'ప్రతి నెలా ఒకటే'), amount: b.fixedCharge });
    if (b.cess > CENT) raw.push({ key: 'cess', color: 'other', label: this.L('Cess', 'సెస్'), note: '', amount: b.cess });
    const total = raw.reduce((n, p) => n + p.amount, 0) || 1;
    return raw.map((p) => ({ ...p, share: (p.amount / total) * 100 }));
  });
  hot = signal('');

  private countTo(target: number): void {
    cancelAnimationFrame(this.frame);
    const from = this.shownDue();
    if (matchMedia('(prefers-reduced-motion: reduce)').matches || from === target) {
      this.shownDue.set(target);
      return;
    }
    const started = performance.now();
    const step = (now: number) => {
      const t = Math.min(1, (now - started) / 700);
      this.shownDue.set(t === 1 ? target : from + (target - from) * (1 - Math.pow(1 - t, 3)));
      if (t < 1) this.frame = requestAnimationFrame(step);
    };
    this.frame = requestAnimationFrame(step);
  }
}

/** A date-only value is a calendar day, not midnight UTC. */
function localDate(v: string): Date {
  const [y, m, d] = v.slice(0, 10).split('-').map(Number);
  return new Date(y, m - 1, d);
}
function startOfDay(d: Date): Date {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate());
}
function round(n: number): number {
  return Math.round(n * 100) / 100;
}
function trim(n: number): string {
  return String(Math.round(n * 100) / 100);
}
