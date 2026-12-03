import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinReconAccount, FinStatement } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText, todayIso } from '../../fin-utils';

function nextDay(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number);
  const next = new Date(Date.UTC(y, m - 1, d + 1));
  return next.toISOString().slice(0, 10);
}

/** Loads a bank statement: its dates and balances as printed, and the bank's file. The server proves it before saving. */
@Component({
  selector: 'app-fin-statement-load',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent],
  template: `
    <pj-side-panel [open]="open()" heading="Load a bank statement" (closed)="closed.emit()">
      <form class="pj-form-stack" id="fin-statement" (submit)="$event.preventDefault(); save()" novalidate>
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        <p class="fin-note">{{ account()?.label }}</p>
        <pj-field label="From"><input class="pj-input" type="date" name="from" [max]="today" [(ngModel)]="from" [readonly]="follows" /></pj-field>
        <pj-field label="To"><input class="pj-input" type="date" name="to" [max]="today" [(ngModel)]="to" /></pj-field>
        <pj-field label="Opening balance (₹)" [hint]="follows ? 'What the last statement closed with' : 'As the statement prints it'">
          <input class="pj-input fin-amount" type="number" step="0.01" name="opening" [(ngModel)]="opening" [readonly]="follows" /></pj-field>
        <pj-field label="Closing balance (₹)"><input class="pj-input fin-amount" type="number" step="0.01" name="closing" [(ngModel)]="closing" /></pj-field>
        <pj-field label="Statement file (CSV)" hint="First line: date,description,reference,withdrawal,deposit">
          <input class="pj-input" type="file" accept=".csv,text/csv" (change)="read($any($event.target))" />
        </pj-field>
        @if (rows()) { <p>{{ rows() }} rows read from {{ fileName }}.</p> }
        <p class="fin-note">There is no direct bank connection: download the statement from the bank and load it here.</p>
      </form>
      <div pjPanelFoot class="fin-foot">
        <button type="submit" form="fin-statement" class="pj-btn pj-btn-main" [disabled]="busy()">{{ busy() ? 'Checking the file…' : 'Load the statement' }}</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinStatementLoadComponent {
  readonly account = input<FinReconAccount | null>(null);
  readonly open = input(false);
  readonly closed = output<void>();
  readonly saved = output<FinStatement>();

  private fin = inject(FinService);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly rows = signal(0);
  readonly today = todayIso();
  follows = false;
  from = '';
  to = '';
  opening: number | null = null;
  closing: number | null = null;
  csv = '';
  fileName = '';

  constructor() {
    effect(() => {
      const open = this.open();
      untracked(() => {
        if (!open) return;
        const a = this.account();
        this.follows = !!a?.statementsTo;
        this.from = a?.statementsTo ? nextDay(a.statementsTo) : '';
        this.opening = a?.statementsTo ? a.statementBalance : null;
        this.to = '';
        this.closing = null;
        this.csv = this.fileName = '';
        this.rows.set(0);
        this.problem.set('');
      });
    });
  }

  read(box: HTMLInputElement): void {
    const file = box.files?.[0];
    if (!file) return;
    file.text().then((text) => {
      this.csv = text;
      this.fileName = file.name;
      this.rows.set(Math.max(0, text.split(/\r?\n/).filter((l) => l.trim()).length - 1));
    });
  }

  save(): void {
    if (!this.from || !this.to || this.opening === null || this.closing === null) {
      this.problem.set('Give the dates and both balances.');
      return;
    }
    this.busy.set(true);
    this.problem.set('');
    this.fin.post<FinStatement>('/recon/statements', {
      bankAccountId: this.account()!.id, from: this.from, to: this.to, openingBalance: this.opening, closingBalance: this.closing,
      csv: this.csv, fileName: this.fileName || null,
    }).subscribe({
      next: (s) => {
        this.busy.set(false);
        this.saved.emit(s);
        this.closed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
