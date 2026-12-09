import { Component, OnInit, computed, inject, input, signal } from '@angular/core';
import { TrlAccess, TrlCategory, TrlClass } from '../../../core/models/trl.model';
import { TrlService } from '../../../core/services/trl.service';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonRowsComponent,
  TagComponent,
} from '../../../shared/ui';
import { TrlCategoryFormComponent } from '../dialogs/category-form/trl-category-form.component';
import { TrlClassFormComponent } from '../dialogs/class-form/trl-class-form.component';
import { RISK_TEXT, decideText } from '../trl-utils';

type Tab = 'trades' | 'classes';

/**
 * Trades and classes (TRL-T05): the trades a licence can be issued for, each in a fee class, and the classes themselves with
 * how they are charged. Officers with fees.manage add and change them; everyone else reads.
 */
@Component({
  selector: 'app-trl-classes',
  standalone: true,
  imports: [
    EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent, TagComponent,
    TrlCategoryFormComponent, TrlClassFormComponent,
  ],
  templateUrl: './trl-classes.component.html',
})
export class TrlClassesComponent implements OnInit {
  readonly access = input.required<TrlAccess>();
  private trl = inject(TrlService);

  readonly tab = signal<Tab>('trades');
  readonly allClasses = signal<TrlClass[]>([]);
  readonly canManage = computed(() => this.access().permissions.includes('fees.manage'));
  readonly riskText = RISK_TEXT;
  readonly decideText = decideText;
  readonly done = signal('');

  readonly trades = new PjRegister<TrlCategory, { classCode: string; risk: string }>(
    (q) => this.trl.get<PjPage<TrlCategory>>('/categories', q),
    { classCode: '', risk: '' },
    { classCode: (v) => this.allClasses().find((c) => c.code === v)?.name || `Class ${v}`, risk: (v) => RISK_TEXT[v as keyof typeof RISK_TEXT] || v },
  );
  readonly classes = new PjRegister<TrlClass>((q) => this.trl.get<PjPage<TrlClass>>('/classes', q), {});

  readonly classOpen = signal(false);
  readonly classRow = signal<TrlClass | null>(null);
  readonly tradeOpen = signal(false);
  readonly tradeRow = signal<TrlCategory | null>(null);

  ngOnInit(): void {
    this.trades.load();
    this.classes.load();
    this.loadAllClasses();
  }

  private loadAllClasses(): void {
    this.trl.classes().subscribe((c) => this.allClasses.set(c));
  }

  setTab(t: Tab): void {
    this.tab.set(t);
    this.done.set('');
  }

  /** Arrow keys move between the two tabs, as a tab list should. */
  tabKey(event: KeyboardEvent): void {
    if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return;
    event.preventDefault();
    const next: Tab = this.tab() === 'trades' ? 'classes' : 'trades';
    this.setTab(next);
    document.getElementById(`trl-tab-${next}`)?.focus();
  }

  editClass(c: TrlClass | null): void {
    this.done.set('');
    this.classRow.set(c);
    this.classOpen.set(true);
  }

  editTrade(t: TrlCategory | null): void {
    this.done.set('');
    this.tradeRow.set(t);
    this.tradeOpen.set(true);
  }

  classSaved(c: TrlClass, isNew: boolean): void {
    this.classOpen.set(false);
    this.done.set(isNew ? `Class ${c.code}, ${c.name}, is added. Give it a rate under Fee schedule before trades in it are licensed.` : `Class ${c.code} is saved.`);
    this.classes.load();
    this.trades.load();
    this.loadAllClasses();
  }

  tradeSaved(t: TrlCategory, isNew: boolean): void {
    this.tradeOpen.set(false);
    this.done.set(isNew ? `${t.name} is added to class ${t.classCode}.` : `${t.name} is saved.`);
    this.trades.load();
    this.classes.load();
  }

  basisText(c: TrlClass): string {
    return c.basis === 'PER_UNIT' ? `${c.basisText}, a ${c.unit || 'unit'}` : c.basisText;
  }
}
