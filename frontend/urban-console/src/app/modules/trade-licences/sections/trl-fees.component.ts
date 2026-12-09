import { Component, OnDestroy, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TrlAccess, TrlBasis, TrlCategory, TrlClass, TrlSchedule, TrlWorkOut } from '../../../core/models/trl.model';
import { TrlService } from '../../../core/services/trl.service';
import { dateText, moneyWhole } from '../../../shared/format/pj-format';
import {
  ConfirmDialogComponent, EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister,
  SkeletonRowsComponent, TagComponent,
} from '../../../shared/ui';
import { TrlScheduleFormComponent } from '../dialogs/schedule-form/trl-schedule-form.component';
import { TrlSumComponent } from '../shared/trl-sum.component';
import { errorText, rateText } from '../trl-utils';

/** A table of rates for the classes charged one way: by area and road, by size of premises, or by unit. */
interface RateTable { basis: TrlBasis; heading: string; columns: string[]; rows: { cls: TrlClass; rates: number[] }[]; top: number }

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** "05-01" as "1 May". */
export function dayText(mmdd: string): string {
  const [m, d] = mmdd.split('-').map(Number);
  return `${d} ${MONTHS[m - 1] ?? ''}`;
}

/** The day before "MM-DD", as "31 Mar": the last day to renew with no late fee. */
export function dayBefore(mmdd: string): string {
  const [m, d] = mmdd.split('-').map(Number);
  const day = new Date(2025, m - 1, d - 1);
  return `${day.getDate()} ${MONTHS[day.getMonth()]}`;
}

/** Fee schedule (TRL-T05): the rates in force, the other rules, any trade's fee worked out, and every schedule with its dates. */
@Component({
  selector: 'app-trl-fees',
  standalone: true,
  imports: [
    FormsModule, ConfirmDialogComponent, EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent,
    SkeletonRowsComponent, TagComponent, TrlSumComponent, TrlScheduleFormComponent,
  ],
  templateUrl: './trl-fees.component.html',
})
export class TrlFeesComponent implements OnInit, OnDestroy {
  readonly access = input.required<TrlAccess>();
  readonly navigate = output<string>();
  private trl = inject(TrlService);

  readonly current = signal<TrlSchedule | null>(null);
  /** The schedule whose rates are shown: the one in force unless another is picked from the list. */
  readonly shown = signal<TrlSchedule | null>(null);
  readonly failed = signal('');
  readonly categories = signal<TrlCategory[]>([]);
  readonly classes = signal<TrlClass[]>([]);
  readonly money = moneyWhole;
  readonly date = dateText;
  readonly dayText = dayText;
  readonly dayBefore = dayBefore;

  readonly canManage = computed(() => this.access().permissions.includes('fees.manage'));

  readonly list = new PjRegister<TrlSchedule>((q) => this.trl.get<PjPage<TrlSchedule>>('/schedules', q), {});

  // the calculator
  calc = { categoryId: '', area: null as number | null, width: null as number | null, units: null as number | null, msme: false, on: '' };
  readonly result = signal<TrlWorkOut | null>(null);
  readonly calcProblem = signal('');
  private calcTimer?: ReturnType<typeof setTimeout>;
  private calcRequest = 0;
  readonly picked = signal<TrlCategory | null>(null);

  // schedule form and withdraw
  readonly formOpen = signal(false);
  readonly formRow = signal<TrlSchedule | null>(null);
  readonly withdrawing = signal<TrlSchedule | null>(null);
  readonly withdrawProblem = signal('');
  readonly done = signal('');

  readonly answer = computed(() => {
    const c = this.current();
    if (!c) return '';
    const s = `Licence fees follow ${c.reference}, in force since ${dateText(c.effectiveFrom)}.`;
    return c.next ? `${s} New rates start on ${dateText(c.next.effectiveFrom)}.` : s;
  });

  readonly tables = computed<RateTable[]>(() => {
    const s = this.shown();
    if (!s) return [];
    const classes = (s.classes ?? this.classes()).filter((c) => s.rules.rates[c.code]);
    const make = (basis: TrlBasis, heading: string, columns: string[]): RateTable => {
      const rows = classes.filter((c) => c.basis === basis).map((cls) => ({ cls, rates: s.rules.rates[cls.code] }));
      return { basis, heading, columns, rows, top: Math.max(1, ...rows.flatMap((r) => r.rates)) };
    };
    return [
      make('AREA_ROAD', 'By area and the road in front (rate a sq ft)', s.bandLabels ?? []),
      make('AREA_SCALE', 'By size of the premises (rate a sq ft)', s.scaleLabels ?? []),
      make('PER_UNIT', 'By unit', ['Rate']),
    ].filter((t) => t.rows.length);
  });

  /** The other rules as label and value rows. */
  readonly otherRules = computed(() => {
    const r = this.shown()?.rules;
    if (!r) return [];
    const rows = [
      { label: 'Smallest fee', value: `${moneyWhole(r.minimumFee)} a year, whatever the sum comes to` },
      { label: 'Temporary licence', value: `${moneyWhole(r.temporaryPerDay)} a day, for fairs and seasonal stalls` },
      {
        label: 'Small and micro units (MSME)',
        value: r.msmePercent ? `${r.msmePercent}% off for the first ${r.msmeYears} ${r.msmeYears === 1 ? 'year' : 'years'}, never below the smallest fee` : 'No concession',
      },
    ];
    return rows;
  });

  readonly lateSteps = computed(() => this.shown()?.rules.lateSteps ?? []);

  /** Trades grouped by class, for the calculator's picker. */
  readonly groups = computed(() => {
    const by = new Map<string, TrlCategory[]>();
    for (const c of this.categories()) by.set(c.classCode, [...(by.get(c.classCode) ?? []), c]);
    return this.classes().filter((c) => by.has(c.code)).map((c) => ({ label: `Class ${c.code}, ${c.name}`, items: by.get(c.code)! }));
  });

  ngOnInit(): void {
    this.loadCurrent();
    this.list.load();
    this.trl.categories().subscribe((c) => this.categories.set(c));
    this.trl.classes().subscribe((c) => this.classes.set(c));
  }

  ngOnDestroy(): void {
    if (this.calcTimer) clearTimeout(this.calcTimer);
  }

  loadCurrent(): void {
    this.failed.set('');
    this.trl.get<TrlSchedule>('/schedules/current').subscribe({
      next: (s) => {
        this.current.set(s);
        this.shown.set(s);
      },
      error: (e) => this.failed.set(errorText(e)),
    });
  }

  /** Shows one schedule's rates in the tables above. */
  show(s: TrlSchedule): void {
    if (this.shown()?.id === s.id) return;
    this.trl.get<TrlSchedule>(`/schedules/${s.id}`).subscribe({
      next: (full) => {
        this.shown.set(full);
        document.getElementById('trl-rates-h')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
      },
    });
  }

  backToCurrent(): void {
    this.shown.set(this.current());
  }

  /** How dark a rate's cell is, 0 to 1, against the dearest rate in its table. */
  shade(rate: number, top: number): number {
    return Math.round((rate / top) * 100) / 100;
  }

  /** A cell of the rates tables: the area tables say "a sq ft" in their heading, so the cell holds the amount alone. */
  rate(rate: number, cls: TrlClass): string {
    return cls.basis === 'PER_UNIT' ? rateText(rate, cls.basis, cls.unit) : `₹${rate.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  }

  stateTone(s: TrlSchedule): 'done' | 'info' | 'neutral' {
    return s.state === 'IN_FORCE' ? 'done' : s.state === 'UPCOMING' ? 'info' : 'neutral';
  }

  stateText(s: TrlSchedule): string {
    return s.state === 'IN_FORCE' ? 'In force' : s.state === 'UPCOMING' ? 'Starts later' : 'Ended';
  }

  // ---- calculator ----

  pickTrade(id: string): void {
    this.calc.categoryId = id;
    this.picked.set(this.categories().find((c) => c.id === id) ?? null);
    this.workOut();
  }

  workOut(): void {
    if (this.calcTimer) clearTimeout(this.calcTimer);
    this.calcTimer = setTimeout(() => this.runWorkOut(), 250);
  }

  private runWorkOut(): void {
    const t = this.picked();
    this.calcProblem.set('');
    if (!t) {
      this.result.set(null);
      return;
    }
    const c = this.calc;
    const needsArea = t.basis !== 'PER_UNIT';
    if ((needsArea && !c.area) || (t.basis === 'AREA_ROAD' && !c.width) || (t.basis === 'PER_UNIT' && !c.units)) {
      this.result.set(null);
      return;
    }
    const id = ++this.calcRequest;
    this.trl
      .get<TrlWorkOut>('/fees/work-out', {
        categoryId: t.id, area: needsArea ? c.area : 0, width: t.basis === 'AREA_ROAD' ? c.width : 0, units: t.basis === 'PER_UNIT' ? c.units : 0,
        msme: c.msme, on: c.on || undefined,
      })
      .subscribe({
        next: (r) => id === this.calcRequest && this.result.set(r),
        error: (e) => {
          if (id !== this.calcRequest) return;
          this.result.set(null);
          this.calcProblem.set(errorText(e));
        },
      });
  }

  // ---- schedules ----

  newSchedule(): void {
    this.done.set('');
    this.formRow.set(null);
    this.formOpen.set(true);
  }

  change(s: TrlSchedule): void {
    this.done.set('');
    this.trl.get<TrlSchedule>(`/schedules/${s.id}`).subscribe((full) => {
      this.formRow.set(full);
      this.formOpen.set(true);
    });
  }

  saved(s: TrlSchedule): void {
    this.formOpen.set(false);
    this.done.set(`The rates are saved. They start on ${dateText(s.effectiveFrom)}.`);
    this.list.load();
    this.loadCurrent();
  }

  withdraw(): void {
    const s = this.withdrawing();
    if (!s) return;
    this.trl.remove(`/schedules/${s.id}`).subscribe({
      next: () => {
        this.withdrawing.set(null);
        this.done.set(`The rates from ${dateText(s.effectiveFrom)} are withdrawn. The rates in force carry on.`);
        this.list.load();
        this.loadCurrent();
      },
      error: (e) => {
        this.withdrawing.set(null);
        this.withdrawProblem.set(errorText(e));
      },
    });
  }
}
