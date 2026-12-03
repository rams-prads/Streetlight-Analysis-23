import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { forkJoin } from 'rxjs';
import { FinCashFlowSetup, FinHead } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { PjPage, SidePanelComponent, SkeletonComponent } from '../../../../shared/ui';
import { errorText } from '../../fin-utils';

type Part = 'investing' | 'financing' | 'nonCash';

/** Which groups of accounts the cash flow statement treats as investing, as financing, and as charges that move no money. */
@Component({
  selector: 'app-fin-cashflow-setup',
  standalone: true,
  imports: [SidePanelComponent, SkeletonComponent],
  template: `
    <pj-side-panel [open]="open()" heading="Classify accounts for cash flow" (closed)="closed.emit()">
      <div class="fin-panel">
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        <p class="fin-note">Balance sheet groups not ticked count as running the city.</p>
        @if (ready()) {
          @for (p of parts(); track p.key) {
            <fieldset class="fin-choices">
              <legend>{{ p.label }}</legend>
              @for (h of p.heads; track h.code) {
                <label class="fin-check"><input type="checkbox" [checked]="has(p.key, h.code)" (change)="set(p.key, h.code, $any($event.target).checked)" /> {{ h.name }} <span class="pj-mono">{{ h.code }}</span></label>
              }
            </fieldset>
          }
        } @else if (!problem()) { <pj-skeleton shape="block" height="12rem" /> }
      </div>
      <div pjPanelFoot class="fin-foot">
        <button type="button" class="pj-btn pj-btn-main" [disabled]="busy() || !ready()" (click)="save()">Save</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinCashFlowSetupComponent {
  readonly open = input(false);
  readonly closed = output<void>();
  readonly saved = output<void>();

  private fin = inject(FinService);
  readonly groups = signal<FinHead[]>([]);
  readonly chosen = signal<Record<Part, string[]>>({ investing: [], financing: [], nonCash: [] });
  readonly ready = signal(false);
  readonly busy = signal(false);
  readonly problem = signal('');

  readonly parts = computed(() => {
    const g = this.groups();
    const sheet = g.filter((h) => h.headType === 'ASSET' || h.headType === 'LIABILITY');
    return [
      { key: 'investing' as Part, label: 'Assets and investments', heads: sheet.filter((h) => h.headType === 'ASSET') },
      { key: 'financing' as Part, label: 'Grants and borrowing', heads: sheet.filter((h) => h.headType === 'LIABILITY') },
      { key: 'nonCash' as Part, label: 'Charges that move no money, such as depreciation', heads: g.filter((h) => h.headType === 'EXPENSE') },
    ];
  });

  constructor() {
    effect(() => {
      const open = this.open();
      untracked(() => {
        if (!open) return;
        this.ready.set(false);
        this.problem.set('');
        forkJoin({
          setup: this.fin.get<FinCashFlowSetup>('/statements/setup'),
          heads: this.fin.get<PjPage<FinHead>>('/heads', { limit: 100, activeOnly: true }),
          more: this.fin.get<PjPage<FinHead>>('/heads', { limit: 100, skip: 100, activeOnly: true }),
        }).subscribe({
          next: ({ setup, heads, more }) => {
            this.groups.set([...heads.items, ...more.items].filter((h) => !h.isPosting));
            this.chosen.set({ investing: setup.investing.map((x) => x.code), financing: setup.financing.map((x) => x.code), nonCash: setup.nonCash.map((x) => x.code) });
            this.ready.set(true);
          },
          error: (e) => this.problem.set(errorText(e)),
        });
      });
    });
  }

  has(part: Part, code: string): boolean {
    return this.chosen()[part].includes(code);
  }

  set(part: Part, code: string, on: boolean): void {
    this.chosen.update((c) => ({ ...c, [part]: on ? [...c[part], code] : c[part].filter((x) => x !== code) }));
  }

  save(): void {
    this.busy.set(true);
    this.problem.set('');
    this.fin.put('/statements/setup', this.chosen()).subscribe({
      next: () => {
        this.busy.set(false);
        this.closed.emit();
        this.saved.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
