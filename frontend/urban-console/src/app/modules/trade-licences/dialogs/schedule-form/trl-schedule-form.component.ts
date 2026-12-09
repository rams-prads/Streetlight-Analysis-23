import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TrlClass, TrlRules, TrlSchedule } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { dateText } from '../../../../shared/format/pj-format';
import { errorText } from '../../trl-utils';

/** Licence-year months, April first, for the late-fee steps. */
const MONTHS = [
  { n: 4, name: 'April' }, { n: 5, name: 'May' }, { n: 6, name: 'June' }, { n: 7, name: 'July' }, { n: 8, name: 'August' },
  { n: 9, name: 'September' }, { n: 10, name: 'October' }, { n: 11, name: 'November' }, { n: 12, name: 'December' },
  { n: 1, name: 'January' }, { n: 2, name: 'February' }, { n: 3, name: 'March' },
];

interface Step { day: number; month: number; percent: number | null }
interface Draft {
  effectiveFrom: string;
  reference: string;
  note: string;
  bands: (number | null)[];
  scales: { name: string; upTo: number | null }[];
  rates: Record<string, (number | null)[]>;
  minimumFee: number | null;
  temporaryPerDay: number | null;
  msmePercent: number | null;
  msmeYears: number | null;
  steps: Step[];
}

/**
 * Adds a fee schedule, or changes one before it starts (TRL-T05). It starts from the rates in force, so the officer changes
 * only what the council's resolution changed. Each class gets one rate per road band, per size, or per unit.
 */
@Component({
  selector: 'app-trl-schedule-form',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent],
  templateUrl: './trl-schedule-form.component.html',
})
export class TrlScheduleFormComponent {
  readonly open = input(false);
  /** The schedule being changed; empty for new rates. */
  readonly row = input<TrlSchedule | null>(null);
  /** The rates in force, that new rates start from. */
  readonly base = input<TrlSchedule | null>(null);
  readonly classes = input<TrlClass[]>([]);
  readonly closed = output<void>();
  readonly saved = output<TrlSchedule>();

  private trl = inject(TrlService);
  readonly months = MONTHS;
  readonly days = Array.from({ length: 31 }, (_, i) => i + 1);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly tomorrow = signal('');
  draft: Draft = this.empty();

  readonly heading = computed(() => (this.row() ? `Change the rates from ${dateText(this.row()!.effectiveFrom)}` : 'Add new rates'));

  /** The classes the schedule charges: every class in use, and any the schedule already rates. */
  readonly charged = computed(() => {
    const rated = new Set(Object.keys(this.row()?.rules.rates ?? {}));
    return this.classes().filter((c) => c.isActive || rated.has(c.code));
  });

  constructor() {
    effect(() => {
      const open = this.open();
      const row = this.row();
      const base = this.base();
      untracked(() => {
        if (!open) return;
        this.problem.set('');
        const t = new Date();
        t.setDate(t.getDate() + 1);
        this.tomorrow.set(this.iso(t));
        this.draft = this.fromRules(row?.rules ?? base?.rules ?? null, row);
      });
    });
  }

  private iso(d: Date): string {
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  }

  private empty(): Draft {
    return {
      effectiveFrom: '', reference: '', note: '', bands: [20, 30, null], scales: [{ name: 'Small', upTo: 5000 }, { name: 'Medium', upTo: 20000 }, { name: 'Large', upTo: null }],
      rates: {}, minimumFee: null, temporaryPerDay: null, msmePercent: 0, msmeYears: 0, steps: [],
    };
  }

  private fromRules(rules: TrlRules | null, row: TrlSchedule | null): Draft {
    const d = this.empty();
    if (rules) {
      d.bands = rules.roadBands.map((b) => b.upTo);
      d.scales = rules.scales.map((s) => ({ ...s }));
      d.minimumFee = rules.minimumFee;
      d.temporaryPerDay = rules.temporaryPerDay;
      d.msmePercent = rules.msmePercent;
      d.msmeYears = rules.msmeYears;
      d.steps = rules.lateSteps.map((s) => {
        const [m, day] = s.from.split('-').map(Number);
        return { day, month: m, percent: s.percent };
      });
    }
    for (const c of this.charged()) {
      const n = c.basis === 'AREA_ROAD' ? d.bands.length : c.basis === 'AREA_SCALE' ? d.scales.length : 1;
      const had = rules?.rates[c.code] ?? [];
      d.rates[c.code] = Array.from({ length: n }, (_, i) => had[i] ?? null);
    }
    if (row) {
      d.effectiveFrom = row.effectiveFrom;
      d.reference = row.reference;
      d.note = row.note ?? '';
    }
    return d;
  }

  /** "Road up to 20 ft" and so on, from the limits as typed. */
  bandLabel(i: number): string {
    const b = this.draft.bands;
    const prev = i > 0 ? b[i - 1] : null;
    if (i === b.length - 1) return `Road over ${prev ?? '…'} ft`;
    return i === 0 ? `Road up to ${b[i] ?? '…'} ft` : `Road ${prev != null ? prev + 1 : '…'} to ${b[i] ?? '…'} ft`;
  }

  columns(c: TrlClass): string[] {
    if (c.basis === 'AREA_ROAD') return this.draft.bands.map((_, i) => this.bandLabel(i));
    if (c.basis === 'AREA_SCALE') return this.draft.scales.map((s) => s.name || 'Size');
    return [`A ${c.unit || 'unit'}`];
  }

  addStep(): void {
    const last = this.draft.steps[this.draft.steps.length - 1];
    this.draft.steps = [...this.draft.steps, { day: 1, month: last ? Math.min(12, last.month + 1) : 5, percent: last ? (last.percent ?? 0) + 25 : 25 }];
  }

  removeStep(i: number): void {
    this.draft.steps = this.draft.steps.filter((_, j) => j !== i);
  }

  trackIndex(i: number): number {
    return i;
  }

  save(): void {
    const d = this.draft;
    const missing: string[] = [];
    if (!d.effectiveFrom) missing.push('the day the rates start');
    if (d.reference.trim().length < 3) missing.push('the council resolution');
    if (this.charged().some((c) => (d.rates[c.code] ?? []).some((v) => !v || v <= 0))) missing.push('a rate for every class');
    if (!d.minimumFee || d.minimumFee <= 0) missing.push('the smallest fee');
    if (missing.length) {
      this.problem.set(`Give ${missing.join(', ')}.`);
      return;
    }
    const rules: TrlRules = {
      roadBands: d.bands.map((upTo, i) => ({ upTo: i === d.bands.length - 1 ? null : Number(upTo) })),
      scales: d.scales.map((s, i) => ({ name: s.name.trim(), upTo: i === d.scales.length - 1 ? null : Number(s.upTo) })),
      rates: Object.fromEntries(this.charged().map((c) => [c.code, (d.rates[c.code] ?? []).map(Number)])),
      minimumFee: Number(d.minimumFee),
      temporaryPerDay: Number(d.temporaryPerDay ?? 0),
      msmePercent: Number(d.msmePercent ?? 0),
      msmeYears: Number(d.msmeYears ?? 0),
      lateSteps: d.steps.map((s) => ({ from: `${String(s.month).padStart(2, '0')}-${String(s.day).padStart(2, '0')}`, percent: Number(s.percent) })),
    };
    const body = { effectiveFrom: d.effectiveFrom, reference: d.reference.trim(), note: d.note.trim() || null, rules };
    const row = this.row();
    const request = row ? this.trl.put<TrlSchedule>(`/schedules/${row.id}`, body) : this.trl.post<TrlSchedule>('/schedules', body);
    this.busy.set(true);
    this.problem.set('');
    request.subscribe({
      next: (s) => {
        this.busy.set(false);
        this.saved.emit(s);
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
