import { Component, OnInit, inject, input, output, signal } from '@angular/core';
import { tap } from 'rxjs/operators';
import { FinAccess } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjPage, PjRegister } from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { HEAD_TYPE, errorText, saveBlob } from '../fin-utils';
import { FinColumn, FinTableComponent } from './fin-table.component';

interface Use { module: string; moduleName: string; what: string; }
interface CodeRow { id: string; code: string; name: string; headType: keyof typeof HEAD_TYPE; inBudget: boolean; uses: Use[]; }
interface ModuleGap { code: string; name: string; codes: number; missing: number; }

/** What each module uses an account for: "Water: water charges, meter rent". The module's own code for it is left to the download. */
export function usesText(uses: Use[]): string {
  const by = new Map<string, string[]>();
  for (const u of uses) by.set(u.moduleName, [...(by.get(u.moduleName) ?? []), u.what.replace(/\s*\([A-Z]+-[A-Z0-9-]+\)$/, '')]);
  return [...by].map(([name, what]) => `${name}: ${what.slice(0, 3).join(', ')}${what.length > 3 ? ` and ${what.length - 3} more` : ''}`).join(' · ');
}

/** The account codes the other modules use, in one list every department can read (FIN-FR-001, I-24). */
@Component({
  selector: 'app-fin-account-codes',
  standalone: true,
  imports: [IconComponent, PtxOutcomeComponent, FinTableComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    <div class="fb-kinds" role="group" aria-label="Which module">
      <button type="button" [attr.aria-pressed]="!module()" (click)="pick('')"><b>All accounts</b><small>Whichever module uses them</small></button>
      @for (m of modules(); track m.code) {
        <button type="button" [attr.aria-pressed]="module() === m.code" (click)="pick(m.code)"><b>{{ m.name }}</b>
          <small>{{ m.missing ? m.missing + ' of ' + m.codes + ' have no account' : 'All ' + m.codes + ' have an account' }}</small></button>
      }
    </div>
    <div class="fin-switches">
      <label class="fin-check"><input type="checkbox" [checked]="budgetOnly()" (change)="onlyBudget($any($event.target).checked)" /> Only accounts in this year’s budget</label>
      <div class="pj-btn-row">
        @if (access().permissions.includes('postings.view')) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="navigate.emit('posting-setup')">Change which account is used</button> }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="download()"><app-icon name="ri-download-2-line" [size]="18"></app-icon> Download</button>
      </div>
    </div>
    <app-fin-table [register]="list" [columns]="columns" label="Account codes" placeholder="Account, code or what it is for" one="account" many="accounts" icon="ri-price-tag-3-line" [clickable]="false"
      emptyHeading="No accounts yet" emptyText="Accounts appear here once the chart is loaded." />
  `,
})
export class FinAccountCodesComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  readonly navigate = output<string>();
  private fin = inject(FinService);
  readonly module = signal('');
  readonly budgetOnly = signal(false);
  readonly modules = signal<ModuleGap[]>([]);
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly list = new PjRegister<CodeRow>((q) => this.fin.get<PjPage<CodeRow> & { modules: ModuleGap[] }>('/account-codes', { ...q, module: this.module(), budgetOnly: this.budgetOnly() || '' })
    .pipe(tap((p) => this.modules.set(p.modules))), {});
  readonly columns: FinColumn[] = [
    { head: 'Account', text: (r) => r.name, sub: (r) => r.code },
    { head: 'Kind', hide: 'lg', text: (r) => HEAD_TYPE[r.headType as keyof typeof HEAD_TYPE] },
    { head: 'Used for', text: (r) => usesText(r.uses) || 'No module uses it' },
    { head: 'This year’s budget', hide: 'md', tag: (r) => (r.inBudget ? { tone: 'done', text: 'In the budget' } : { tone: 'neutral', text: 'Not in it' }) },
  ];

  ngOnInit(): void {
    this.list.limit.set(20);
    this.list.load();
  }

  pick(code: string): void {
    this.module.set(code);
    this.list.reload();
  }

  onlyBudget(on: boolean): void {
    this.budgetOnly.set(on);
    this.list.reload();
  }

  download(): void {
    this.fin.download('/account-codes/export', { module: this.module() }).subscribe({
      next: (b) => saveBlob(b, `account-codes${this.module() ? '-' + this.module().toLowerCase() : ''}.csv`),
      error: (e) => this.outcome.set({ tone: 'error', text: errorText(e) }),
    });
  }
}
