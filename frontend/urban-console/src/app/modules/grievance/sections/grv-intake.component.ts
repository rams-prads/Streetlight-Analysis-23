import { Component, Input, inject, output, signal, viewChild } from '@angular/core';
import { GrvAccess, GrvTicket } from '../../../core/models/grv.model';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { PJ_UI } from '../../../shared/ui';
import { whenText } from '../grv-utils';
import { hearingText } from '../petition-utils';
import { GrvReportFormComponent } from '../parts/grv-report-form.component';
import { GrvTicketDrawerComponent } from '../parts/grv-ticket-drawer.component';

/**
 * Logging a complaint for someone (GRV-G01, G02): a walk-in at the counter, a phone call, a letter, an e-mail or a message.
 * After sending, the number to give them, who has it and by when, and whether it looks like a repeat.
 */
@Component({
  selector: 'app-grv-intake',
  standalone: true,
  imports: [...PJ_UI, GrvReportFormComponent, GrvTicketDrawerComponent],
  template: `
    @if (done(); as t) {
      <pj-confirmation heading="Complaint logged" refLabel="Give them this number" [reference]="t.ticketNo">
        <p>It is with <b>{{ i18n.L(t.departmentEn, t.departmentTe) }}</b>@if (t.assignedToName) {, given to {{ t.assignedToName }}}, to be fixed by <b>{{ whenText(t.slaDueAt) }}</b>.
          @if (t.mobileMasked) { They are told by SMS on {{ t.mobileMasked }} at each step. }</p>
        @if (t.autoClassified) { <p class="ptx-muted">Sorted as “{{ i18n.L(t.categoryEn, t.categoryTe) }}” from the words used. The department can send it on if that is wrong.</p> }
        @if (t.possibleDuplicates?.length) {
          <p class="pj-citizen-note warn">It looks like {{ t.possibleDuplicates![0].ticketNo }}, which is still open. The department can join them.</p>
        }
        @if (t.petition; as p) { <p>Petition <b class="pj-mono">{{ p.petitionNo }}</b>{{ p.day ? ': to be heard on ' + hearingText(p) + '. They are told by SMS.' : '.' }}</p> }
        <div class="pj-btn-row">
          <button type="button" class="pj-btn pj-btn-main" (click)="another()">Log another complaint</button>
          <button type="button" class="pj-btn pj-btn-secondary" (click)="opened.set(t.ticketNo)">Open the complaint</button>
        </div>
      </pj-confirmation>
    } @else {
      <app-grv-report-form [access]="access" (filed)="done.set($event)" />
    }
    @if (opened()) { <app-grv-ticket-drawer [ticketNo]="opened()" [access]="access" (closed)="opened.set('')" /> }
  `,
})
export class GrvIntakeComponent {
  @Input() access!: GrvAccess;
  readonly navigate = output<string>();
  i18n = inject(GrvI18nService);
  readonly whenText = whenText;
  readonly hearingText = hearingText;
  readonly done = signal<GrvTicket | null>(null);
  readonly opened = signal('');
  private form = viewChild(GrvReportFormComponent);

  another(): void {
    this.done.set(null);
    this.form()?.reset();
    document.querySelector('.ptx-main')?.scrollTo({ top: 0 });
  }
}
