import { Component, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ShowCause } from '../../../../../core/models/ptx-more.model';
import { PtxI18nService } from '../../../../../core/services/ptx-i18n.service';
import { PtxService } from '../../../../../core/services/ptx.service';
import { dateText, moneyExact } from '../../../../../shared/format/pj-format';
import { ErrorSummaryComponent, FieldComponent, PjFormError, PjSummaryRow, SummaryListComponent, TagComponent } from '../../../../../shared/ui';
import { errorText } from '../../../ptx-utils';

/** The show-cause notices sent to the owner: what is proposed, by when to answer, the answer itself and what was decided. */
@Component({
  selector: 'app-ptx-citizen-notices',
  standalone: true,
  imports: [FormsModule, ErrorSummaryComponent, FieldComponent, SummaryListComponent, TagComponent],
  host: { class: 'pj-citizen-section' },
  template: `
    @for (n of notices(); track n.caseNo) {
      <section class="pj-citizen-card" [attr.aria-label]="n.caseNo">
        <div class="ptx-card-head"><h2>{{ L(n.purposeName, n.purposeNameTe) }}</h2><pj-tag [tone]="tag(n).tone">{{ tag(n).text }}</pj-tag></div>
        <p>{{ n.grounds }}</p>
        <p><b>{{ n.proposed }}</b></p>
        <pj-summary-list [rows]="facts(n)" />
        @if (n.actions.includes('REPLY')) {
          <form (submit)="$event.preventDefault(); send(n)" novalidate>
            @if (open() === n.caseNo) { <pj-error-summary [errors]="errors()" /> }
            <pj-field [label]="L('Your answer', 'మీ సమాధానం')" [hint]="L('Say why this should not be done. You can also ask to be heard.', 'ఇది ఎందుకు చేయకూడదో చెప్పండి. మీ వాదన వినమని కూడా అడగవచ్చు.')"
              [error]="open() === n.caseNo ? err('sc-text') : ''">
              <textarea [id]="open() === n.caseNo ? 'sc-text' : 'sc-text-' + n.caseNo" class="pj-input" rows="4" [name]="'text-' + n.caseNo" [ngModel]="text[n.caseNo] || ''" (ngModelChange)="text[n.caseNo] = $event"></textarea>
            </pj-field>
            <pj-field [label]="L('Papers that support it', 'ఆధార పత్రాలు')" [optional]="true" [hint]="L('PDF or photo, up to 5 MB each', 'PDF లేదా ఫోటో, ఒక్కొక్కటి 5 MB వరకు')">
              <input class="pj-input" type="file" accept="image/*,application/pdf" (change)="attach($event, n.caseNo)" [disabled]="busy()" />
            </pj-field>
            @for (d of papers()[n.caseNo] || []; track d.ref) {
              <p>{{ d.name }} <button type="button" class="pj-link" (click)="detach(n.caseNo, d.ref)">{{ L('Remove', 'తొలగించు') }}</button></p>
            }
            <div class="pj-btn-row"><button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()">{{ L('Send your answer', 'మీ సమాధానం పంపండి') }}</button></div>
          </form>
        }
      </section>
    }
  `,
})
export class PtxCitizenNoticesComponent {
  readonly items = input.required<ShowCause[]>();
  readonly mobile = input.required<string>();
  /** An answer was received. */
  readonly sent = output<void>();
  private ptx = inject(PtxService);
  private i18n = inject(PtxI18nService);
  /** Those waiting for an answer come first. */
  readonly notices = computed(() => [...this.items()].sort((a, b) => Number(b.actions.includes('REPLY')) - Number(a.actions.includes('REPLY'))));
  readonly errors = signal<PjFormError[]>([]);
  readonly open = signal('');
  readonly busy = signal(false);
  readonly papers = signal<Record<string, { ref: string; name: string }[]>>({});
  text: Record<string, string> = {};

  L(en: string, te: string): string {
    return this.i18n.lang() === 'te' ? te : en;
  }

  err(id: string): string {
    return this.errors().find((e) => e.fieldId === id)?.text || '';
  }

  tag(n: ShowCause): { text: string; tone: 'pending' | 'info' | 'neutral' } {
    if (n.actions.includes('REPLY')) return { text: this.L('Needs your answer', 'మీ సమాధానం కావాలి'), tone: 'pending' };
    if (n.status === 'DECIDED') return { text: this.L('Decided', 'నిర్ణయించబడింది'), tone: 'neutral' };
    return { text: this.L('Being looked into', 'పరిశీలనలో'), tone: 'info' };
  }

  facts(n: ShowCause): PjSummaryRow[] {
    const rows: PjSummaryRow[] = [{ label: this.L('Notice', 'నోటీసు'), value: n.caseNo, mono: true }];
    const add = (en: string, te: string, value: string | null | undefined) => value && rows.push({ label: this.L(en, te), value });
    add('Amount proposed', 'ప్రతిపాదిత మొత్తం', n.proposedAmount ? moneyExact(n.proposedAmount) : '');
    if (n.actions.includes('REPLY')) add('Answer by', 'సమాధానం ఇవ్వాల్సిన తేదీ', n.replyUntil && dateText(n.replyUntil));
    add('Your answer', 'మీ సమాధానం', n.replyText);
    add('Hearing', 'విచారణ', n.hearingAt && !n.heardAt ? `${dateText(n.hearingAt)}${n.hearingPlace ? `, ${n.hearingPlace}` : ''}` : '');
    add('Order', 'ఆదేశం', n.orderText);
    add('Amount decided', 'నిర్ణయించిన మొత్తం', n.finalAmount ? moneyExact(n.finalAmount) : '');
    return rows;
  }

  attach(ev: Event, caseNo: string): void {
    const box = ev.target as HTMLInputElement;
    const file = box.files?.[0];
    if (!file) return;
    this.busy.set(true);
    this.ptx.upload(file, file.name).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.papers.update((p) => ({ ...p, [caseNo]: [...(p[caseNo] || []), { ref: r.ref, name: file.name }] }));
        box.value = '';
      },
      error: (e) => this.refuse(caseNo, `${this.L('The file was not attached', 'ఫైల్ జతచేయబడలేదు')}: ${errorText(e)}`),
    });
  }

  detach(caseNo: string, ref: string): void {
    this.papers.update((p) => ({ ...p, [caseNo]: p[caseNo].filter((d) => d.ref !== ref) }));
  }

  private refuse(caseNo: string, text: string): void {
    this.busy.set(false);
    this.open.set(caseNo);
    this.errors.set([{ fieldId: 'sc-text', text }]);
  }

  send(n: ShowCause): void {
    const text = (this.text[n.caseNo] || '').trim();
    if (text.length < 10) return this.refuse(n.caseNo, this.L('Write your answer in at least 10 characters', 'కనీసం 10 అక్షరాల్లో మీ సమాధానం రాయండి'));
    this.errors.set([]);
    this.busy.set(true);
    this.ptx.post<ShowCause>(`/citizen/show-causes/${encodeURIComponent(n.caseNo)}/reply`, { text, documents: (this.papers()[n.caseNo] || []).map((d) => d.ref), mobileNumber: this.mobile() }).subscribe({
      next: () => {
        this.busy.set(false);
        this.sent.emit();
      },
      error: (e) => this.refuse(n.caseNo, `${this.L('Your answer was not sent', 'మీ సమాధానం పంపబడలేదు')}: ${errorText(e)}`),
    });
  }
}
