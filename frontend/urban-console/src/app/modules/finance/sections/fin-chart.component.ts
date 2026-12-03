import { Component, OnInit, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinAccess, FinHead } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { DialogService } from '../../../core/services/dialog.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonRowsComponent,
  TagComponent,
} from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinCsvLoadComponent } from '../dialogs/csv-load/fin-csv-load.component';
import { FinHeadFormComponent } from '../dialogs/head-form/fin-head-form.component';
import { HEAD_KIND, HEAD_TYPE, errorText, saveBlob } from '../fin-utils';

/** Chart of accounts (FIN-F01): search it, add or change accounts, load a chart from a file and download it. */
@Component({
  selector: 'app-fin-chart',
  standalone: true,
  imports: [FormsModule, IconComponent, FilterBarComponent, FieldComponent, PaginationComponent, SkeletonRowsComponent, EmptyStateComponent,
    ErrorStateComponent, TagComponent, PtxOutcomeComponent, FinHeadFormComponent, FinCsvLoadComponent],
  templateUrl: './fin-chart.component.html',
})
export class FinChartComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  /** The chart's source changed (sample or official), so the page frame should ask again. */
  readonly changed = output<void>();

  private fin = inject(FinService);
  private dialog = inject(DialogService);

  readonly types = Object.entries(HEAD_TYPE).map(([value, label]) => ({ value, label }));
  readonly list = new PjRegister<FinHead, { headType: string; postingOnly: string }>((q) => this.fin.get<PjPage<FinHead>>('/heads', q), { headType: '', postingOnly: '' }, {
    headType: (v) => HEAD_TYPE[v as keyof typeof HEAD_TYPE] || v,
    postingOnly: () => 'Accounts that take entries',
  });

  readonly editing = signal<FinHead | null>(null);
  readonly formOpen = signal(false);
  readonly loadOpen = signal(false);
  readonly loadBusy = signal(false);
  readonly loadProblem = signal('');
  readonly outcome = signal<PtxOutcome | null>(null);
  official = false;
  reason = '';

  typeName = HEAD_TYPE;
  kindName = HEAD_KIND;

  ngOnInit(): void {
    this.list.limit.set(50);
    this.list.load();
  }

  can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  add(): void {
    this.editing.set(null);
    this.formOpen.set(true);
  }

  show(h: FinHead): void {
    this.editing.set(h);
    this.formOpen.set(true);
  }

  saved(h: FinHead): void {
    this.formOpen.set(false);
    this.outcome.set({ tone: 'ok', text: `Account ${h.code} ${h.name} is saved.` });
    this.list.load();
  }

  startLoad(): void {
    this.official = false;
    this.reason = '';
    this.loadProblem.set('');
    this.loadOpen.set(true);
  }

  load(csv: string): void {
    if (this.reason.trim().length < 5) {
      this.loadProblem.set('Say why the file is being loaded (at least 5 letters).');
      return;
    }
    this.loadBusy.set(true);
    this.loadProblem.set('');
    this.fin.post('/heads/import', { csv, official: this.official, reason: this.reason.trim() }).subscribe({
      next: (r) => {
        this.loadBusy.set(false);
        this.loadOpen.set(false);
        this.outcome.set({ tone: 'ok', text: `Chart loaded: ${r.created} added, ${r.updated} updated, ${r.retired} sample accounts closed.` });
        this.list.reload();
        if (this.official) this.changed.emit();
      },
      error: (e) => {
        this.loadBusy.set(false);
        this.loadProblem.set(errorText(e));
      },
    });
  }

  download(): void {
    this.fin.download('/heads/export').subscribe({
      next: (b) => saveBlob(b, 'chart-of-accounts.csv'),
      error: (e) => this.dialog.showToast(errorText(e), 'error'),
    });
  }
}
