import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { Page } from '../../../core/models/ptx.model';
import { GrvAccess, RtiDocument, RtiInput } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../property-tax/shared/ptx-register';
import { dayText } from '../grv-utils';
import { rtiInputTag } from '../rti-utils';
import { RtiInputAnswerComponent } from '../parts/rti-input-answer.component';

/**
 * What PIOs asked departments for (SRS GRV-FR-022): a department's officer answers here; the RTI cell follows them all. Who
 * applied is never shown, only the subject and the question.
 */
@Component({
  selector: 'app-rti-inputs-list',
  standalone: true,
  imports: [...PJ_UI, PtxOutcomeComponent, RtiInputAnswerComponent],
  template: `
    @let r = list;
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    <section class="ptx-register" aria-label="Information asked of departments">
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search the questions" placeholder="RTI number, subject or what was asked" [(query)]="r.search"
          (search)="r.reload()" [filters]="r.chips()" (filtersClick)="r.filtersOpen.set(!r.filtersOpen())" (remove)="r.remove($event)"
          [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
      </div>
      @if (r.filtersOpen()) {
        <div class="ptx-filter-panel" role="group" aria-label="Filters">
          <pj-field label="Show">
            <select class="pj-input" (change)="r.setFilter('view', $any($event.target).value)">
              @for (o of views; track o.value) { <option [value]="o.value" [selected]="r.filters()['view'] === o.value">{{ o.label }}</option> }
            </select>
          </pj-field>
          <div class="ptx-filter-panel-actions">
            <button type="button" class="pj-btn pj-btn-secondary" (click)="r.filtersOpen.set(false)">Close filters</button>
          </div>
        </div>
      }
      @if (r.failed()) {
        <pj-error-state heading="We could not load the questions" (retry)="r.load()" />
      } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Information asked of departments, {{ r.total() }} found</caption>
            <thead><tr><th scope="col">What is asked</th><th scope="col" class="pj-col-md">Department</th><th scope="col" class="pj-col-lg">Asked by</th><th scope="col">Answer by</th><th scope="col">Status</th></tr></thead>
            @if (r.loading()) {
              <tbody pjSkeletonRows [rows]="r.limit() > 10 ? 10 : r.limit()" [columns]="5" [hideFrom]="{ md: [1], lg: [2] }"></tbody>
            } @else {
              <tbody>
                @for (i of r.rows(); track i.id) {
                  <tr class="pj-row" [class.selected]="r.panelOpen() && r.panelRow()?.id === i.id">
                    <td><button type="button" class="pj-row-link" (click)="open(i)">{{ i.subject }}</button><span class="pj-cell-sub pj-mono">{{ i.rtiNo }}</span></td>
                    <td class="pj-col-md">{{ i18n.L(i.departmentEn, i.departmentTe) }}<span class="ptx-cell-note">{{ i.askedToName }}</span></td>
                    <td class="pj-col-lg">{{ i.askedByName }}<span class="ptx-cell-note">{{ dayText(i.askedAt) }}</span></td>
                    <td [class.grv-late]="i.late">{{ dayText(i.dueAt) }}</td>
                    <td><pj-tag [tone]="tag(i).tone">{{ tag(i).text }}</pj-tag></td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) {
            <pj-empty-state icon="ri-questionnaire-line" [heading]="r.search() ? 'No questions match' : 'Nothing is waiting'"
              text="When a Public Information Officer needs information from a department to answer an RTI application, it appears here." />
          }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="question" many="questions"
            (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>

    <pj-side-panel [open]="r.panelOpen()" [heading]="r.panelRow()?.subject || ''" (closed)="r.closePanel()">
      @if (r.panelRow(); as i) { <pj-tag pjPanelTag [tone]="tag(i).tone">{{ tag(i).text }}</pj-tag> }
      <pj-summary-list [rows]="facts()" />
      @if (r.panelRow(); as i) {
        @if (i.documents.length) {
          <ul class="rti-docs">@for (d of i.documents; track d.ref) { <li><button type="button" class="pj-btn pj-btn-secondary" (click)="download(d)">{{ d.name }}</button></li> }</ul>
        }
        @if (i.canAnswer) { @for (one of [i]; track one.id) { <app-rti-input-answer [question]="one" (saved)="answered($event)" /> } }
      }
    </pj-side-panel>`,
})
export class RtiInputsListComponent implements OnInit {
  @Input() access!: GrvAccess;
  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly dayText = dayText;
  readonly tag = rtiInputTag;
  readonly notice = signal<PtxOutcome | null>(null);
  readonly views = [{ value: 'open', label: 'Waiting for an answer' }, { value: 'late', label: 'Past the date' }, { value: 'answered', label: 'Answered' }, { value: 'all', label: 'Any' }];
  list = new PtxRegister<RtiInput>((q) => this.grv.get<Page<RtiInput>>('/rti/inputs', q), { view: 'open' }, { view: (v) => this.views.find((o) => o.value === v)?.label || v });

  ngOnInit(): void {
    this.list.load();
  }

  readonly facts = computed<PjSummaryRow[]>(() => {
    const i = this.list.panelRow();
    if (!i) return [];
    const rows: PjSummaryRow[] = [
      { label: 'RTI application', value: i.rtiNo, mono: true },
      { label: 'What is asked', value: i.question },
      { label: 'Department', value: `${this.i18n.L(i.departmentEn, i.departmentTe)}, ${i.askedToName}` },
      { label: 'Asked', value: `${dayText(i.askedAt)} by ${i.askedByName}` },
      { label: 'Answer by', value: dayText(i.dueAt) },
    ];
    if (i.answeredAt) rows.push({ label: 'Answered', value: `${dayText(i.answeredAt)} by ${i.answeredByName}${i.answeredLate ? ', late' : ''}` }, { label: 'The answer', value: i.answer || '–' });
    return rows;
  });

  open(i: RtiInput): void {
    this.notice.set(null);
    this.list.open(i);
  }

  answered(i: RtiInput): void {
    this.list.closePanel();
    this.notice.set({ tone: 'ok', text: `Sent to ${i.askedByName} for application ${i.rtiNo}.` });
    this.list.load();
  }

  download(d: RtiDocument): void {
    this.grv.photo(d.ref).subscribe({
      next: (blob) => {
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = d.name;
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 10000);
      },
      error: () => this.notice.set({ tone: 'error', text: 'The document could not be opened.' }),
    });
  }
}
