import { Component, computed, inject, input, output, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { WaterI18nService } from '../../../core/services/water-i18n.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjTone, TagComponent } from '../../../shared/ui';
import { dateText } from '../../../shared/format/pj-format';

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
 * Water use and bills over time, on the citizen's "Bills and receipts" page: how much water each month took and what each
 * bill is made of. Choosing a month (pointer, touch or arrow keys) moves the tank and the breakdown together.
 */
@Component({
  selector: 'app-water-citizen-dashboard',
  standalone: true,
  imports: [CommonModule, IconComponent, TagComponent],
  templateUrl: './water-citizen-dashboard.component.html',
})
export class WaterCitizenDashboardComponent {
  account = input.required<any>();
  openBill = output<any>();

  i18n = inject(WaterI18nService);
  dmy = dateText;
  readonly kl = kl1;

  mode = signal<'usage' | 'amount'>('usage');
  private picked = signal<string>('');

  L(en: string, te: string): string {
    return this.i18n.lang() === 'te' ? te : en;
  }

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
    return this.showing() === 'usage' ? `${kl1(v)} kL` : `₹${Math.round(v).toLocaleString('en-IN')}`;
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
  tone(s: Status): PjTone {
    return s === 'paid' ? 'done' : s === 'overdue' ? 'problem' : 'pending';
  }
  icon(s: Status): string {
    return s === 'paid' ? 'ri-check-line' : s === 'overdue' ? 'ri-error-warning-line' : 'ri-time-line';
  }
  colLabel(m: Month): string {
    const usage = this.metered() ? `${kl1(m.kl)} kL, ` : '';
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
        : d > 0 ? this.L(`${kl1(d)} kL more than ${p.short}.`, `${p.short} కంటే ${kl1(d)} kL ఎక్కువ.`)
        : this.L(`${kl1(-d)} kL less than ${p.short}.`, `${p.short} కంటే ${kl1(-d)} kL తక్కువ.`));
    }
    const slabs = this.slabs(m);
    const limit = this.slabLimit();
    if (limit !== null) {
      const over = round(slabs.slice(1).reduce((n: number, s: any) => n + s.units, 0));
      out.push(over > 0
        ? this.L(`${kl1(over)} kL went past ${trim(limit)} kL and cost a higher rate.`, `${kl1(over)} kL, ${trim(limit)} kL దాటి ఎక్కువ రేటుతో లెక్కించబడింది.`)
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
    for (const l of b.lines || []) {
      if (l.amount > CENT) raw.push({ key: l.component, color: 'other', label: this.L(l.labelEn, l.labelTe), note: '', amount: l.amount });
    }
    // a concession comes off the water, so the parts still add up to the bill
    const less = (b.lines || []).reduce((n: number, l: { amount: number }) => n + Math.min(0, l.amount), 0);
    const water = raw.find((p) => p.color === 'water');
    if (less < 0 && water) Object.assign(water, { amount: Math.max(0, round(water.amount + less)), note: this.L('After your concession', 'మీ రాయితీ తర్వాత') });
    const total = raw.reduce((n, p) => n + p.amount, 0) || 1;
    return raw.map((p) => ({ ...p, share: (p.amount / total) * 100 }));
  });
  hot = signal('');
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
/** Water use as people read it: one decimal. */
function kl1(n: number): string {
  return String(Math.round(n * 10) / 10);
}
function trim(n: number): string {
  return String(Math.round(n * 100) / 100);
}
