import { Component, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { CaseType, PtxCase } from '../../../../../core/models/ptx.model';
import { PtxService } from '../../../../../core/services/ptx.service';
import { moneyExact, dateText } from '../../../../../shared/format/pj-format';
import {
  ConfirmationComponent, ErrorSummaryComponent, FieldComponent, PjFormError, PjSummaryRow, StepHeadComponent, SummaryListComponent,
} from '../../../../../shared/ui';
import { CaseFormDialogComponent } from '../../../cases/dialogs/case-form-dialog/case-form-dialog.component';
import { PtxCalcSheetComponent } from '../../../shared/ptx-calc-sheet.component';
import { PtxFloorsEditorComponent } from '../../../shared/ptx-floors-editor.component';
import { PtxOutcome, PtxOutcomeComponent } from '../../../shared/ptx-register';
import { errorText } from '../../../ptx-utils';

type StepId = 'type' | 'details' | 'owners' | 'documents' | 'check';

/**
 * The owner's application, one group of questions at a time (spec section 5, step-by-step form): what to do, the details,
 * the new owners for a change of owner, documents, then "Check your answers" with the tax it leads to, and the application
 * number. It asks the same things and sends the same request as the counter's form, which it builds on; only the screens
 * differ.
 */
@Component({
  selector: 'app-ptx-citizen-apply',
  standalone: true,
  imports: [CommonModule, FormsModule, ConfirmationComponent, ErrorSummaryComponent, FieldComponent, StepHeadComponent, SummaryListComponent,
    PtxCalcSheetComponent, PtxFloorsEditorComponent, PtxOutcomeComponent],
  host: { class: 'pj-citizen-section' },
  templateUrl: './ptx-citizen-apply.component.html',
})
export class PtxCitizenApplyComponent extends CaseFormDialogComponent {
  private api = inject(PtxService);
  readonly money = moneyExact;

  picked: CaseType | '' = '';
  readonly at = signal(0);
  readonly errors = signal<PjFormError[]>([]);
  readonly notice = signal<PtxOutcome | null>(null);
  readonly filed = signal<PtxCase | null>(null);
  /** Set after a Change link, so Continue goes straight back to the answers. */
  private returning = false;

  L(en: string, te: string): string {
    return this.i18n.lang() === 'te' ? te : en;
  }

  steps(): StepId[] {
    const t = this.type();
    const list: StepId[] = ['type'];
    if (t !== 'DEMOLITION') list.push('details');
    if (t === 'MUTATION') list.push('owners');
    list.push('documents', 'check');
    return list;
  }

  current(): StepId {
    return this.steps()[this.at()] || 'type';
  }

  count(): string {
    return this.L(`Step ${this.at() + 1} of ${this.steps().length}`, `దశ ${this.at() + 1} / ${this.steps().length}`);
  }

  /** A step's short name, for the list beside the form. */
  stepName(id: StepId): string {
    return {
      type: this.L('What you want to do', 'మీరు చేయాలనుకునేది'), details: this.L('Details', 'వివరాలు'), owners: this.L('New owner', 'కొత్త యజమాని'),
      documents: this.L('Documents and dates', 'పత్రాలు, తేదీలు'), check: this.L('Check your answers', 'మీ సమాధానాలు సరిచూడండి'),
    }[id];
  }

  heading(): string {
    const id = this.current();
    if (id === 'type') return this.L('What do you want to do?', 'మీరు ఏమి చేయాలనుకుంటున్నారు?');
    if (id === 'owners') return this.L('Who is the new owner?', 'కొత్త యజమాని ఎవరు?');
    if (id === 'documents') return this.L('Documents and dates', 'పత్రాలు, తేదీలు');
    if (id === 'check') return this.L('Check your answers', 'మీ సమాధానాలు సరిచూడండి');
    const t = this.type();
    if (t === 'MUTATION') return this.L('Why is the owner changing?', 'యజమాని ఎందుకు మారుతున్నారు?');
    if (t === 'EXEMPTION') return this.L('Which exemption?', 'ఏ మినహాయింపు?');
    if (t === 'USE_CHANGE') return this.L('How is each floor used now?', 'ప్రతి అంతస్తు ఇప్పుడు ఎలా వాడుతున్నారు?');
    return this.L('What changed?', 'ఏమి మారింది?');
  }

  typeLabel(): string {
    const t = this.info();
    return t ? (this.i18n.lang() === 'te' ? t.labelTe : t.label) : '';
  }

  /** True for the applications whose date is needed. */
  needsDate(): boolean {
    return this.dateLabel().includes('*');
  }

  dateText(): string {
    return this.dateLabel().replace('*', '').replace('(optional)', '').trim();
  }

  err(id: string): string {
    return this.errors().find((e) => e.fieldId === id)?.text || '';
  }

  private check(id: StepId): PjFormError[] {
    const list: PjFormError[] = [];
    const t = this.type();
    if (id === 'type' && !this.picked) list.push({ fieldId: 'apply-type', text: this.L('Choose what you want to do', 'మీరు ఏమి చేయాలో ఎంచుకోండి') });
    if (id === 'details') {
      if (t === 'MUTATION' && !this.transfer.reason) list.push({ fieldId: 'apply-reason', text: this.L('Choose the reason', 'కారణం ఎంచుకోండి') });
      if (t === 'EXEMPTION' && !this.form.exemptionCode) list.push({ fieldId: 'apply-exemption', text: this.L('Choose the exemption', 'మినహాయింపు ఎంచుకోండి') });
      if (t === 'REASSESSMENT' && !(Number(this.form.siteAreaSqyd) > 0)) list.push({ fieldId: 'apply-area', text: this.L('Enter the site area', 'స్థల విస్తీర్ణం నమోదు చేయండి') });
    }
    if (id === 'owners') {
      if (!this.owners[0]?.fullName.trim()) list.push({ fieldId: 'apply-owner-0', text: this.L('Enter the new owner\'s full name', 'కొత్త యజమాని పూర్తి పేరు నమోదు చేయండి') });
      this.owners.forEach((o, i) => {
        if (o.mobileNumber && !/^\d{10}$/.test(o.mobileNumber)) list.push({ fieldId: `apply-owner-mobile-${i}`, text: this.L('A mobile number has 10 digits', 'మొబైల్ సంఖ్యలో 10 అంకెలు ఉంటాయి') });
      });
    }
    if (id === 'documents' && this.needsDate() && !this.effectiveFrom) list.push({ fieldId: 'apply-date', text: this.L('Enter the date', 'తేదీ నమోదు చేయండి') });
    return list;
  }

  next(): void {
    const id = this.current();
    const list = this.check(id);
    this.errors.set(list);
    if (list.length) return;
    this.notice.set(null);
    if (id === 'type') {
      if (this.picked !== this.type()) {
        this.choose(this.types().find((t) => t.code === this.picked)!);
        this.returning = false;
      }
      this.at.set(1);
      return;
    }
    // the tax is worked out again whenever the answers are about to be shown
    if (id === 'documents' || this.returning) this.review();
    else this.at.update((i) => i + 1);
  }

  protected override reviewed(): void {
    this.returning = false;
    this.at.set(this.steps().length - 1);
  }

  protected override say(text: string, tone: 'success' | 'error' | 'warning' | 'info'): void {
    this.notice.set({ tone: tone === 'error' ? 'error' : tone === 'success' ? 'ok' : 'warn', text });
  }

  back(): void {
    this.errors.set([]);
    this.notice.set(null);
    this.returning = false;
    if (this.at() === 0) this.close();
    else this.at.update((i) => i - 1);
  }

  changeStep(id: string): void {
    this.errors.set([]);
    this.returning = true;
    this.at.set(Math.max(0, this.steps().indexOf(id as StepId)));
  }

  answers(): PjSummaryRow[] {
    const t = this.type();
    const rows: PjSummaryRow[] = [
      { label: this.L('Application for', 'దరఖాస్తు'), value: this.typeLabel(), changeId: 'type' },
      { label: this.i18n.t('upin'), value: this.upin, mono: true },
    ];
    if (t === 'MUTATION') {
      const reason = this.transferReason();
      rows.push({ label: this.L('Reason', 'కారణం'), value: reason ? this.i18n.name(reason) : '', changeId: 'details' });
      rows.push({ label: this.L('New owner', 'కొత్త యజమాని'), value: this.owners.map((o) => o.fullName.trim()).filter((n) => n).join(', '), changeId: 'owners' });
      rows.push({ label: this.L('Fee', 'రుసుము'), value: moneyExact(this.fee()) });
    }
    if (t === 'EXEMPTION') {
      const ex = this.exemption();
      rows.push({ label: this.L('Exemption', 'మినహాయింపు'), value: ex ? this.i18n.name(ex) : '', changeId: 'details' });
    }
    if (t === 'REASSESSMENT') rows.push({ label: this.i18n.t('siteArea'), value: String(this.form.siteAreaSqyd ?? ''), changeId: 'details' });
    if (t === 'REASSESSMENT' || t === 'USE_CHANGE') {
      const n = this.floors.length;
      rows.push({ label: this.i18n.t('floors'), value: this.L(n === 1 ? '1 row' : `${n} rows`, `${n} వరుసలు`), changeId: 'details' });
    }
    if (this.effectiveFrom) rows.push({ label: this.dateText(), value: dateText(this.effectiveFrom), changeId: 'documents' });
    if (this.reason) rows.push({ label: this.i18n.t('reason'), value: this.reason, changeId: 'documents' });
    rows.push({ label: this.L('Documents', 'పత్రాలు'), value: this.documents().map((d) => d.name).join(', ') || this.L('None attached', 'ఏదీ జతచేయలేదు'), changeId: 'documents' });
    return rows;
  }

  addOwner(): void {
    this.owners.push({ fullName: '', mobileNumber: '', aadhaarNumber: '', sharePercent: null });
  }

  override submit(): void {
    if (!this.consent) {
      this.errors.set([{ fieldId: 'apply-consent', text: this.L('Tick the box to agree before sending', 'పంపే ముందు అంగీకార పెట్టె టిక్ చేయండి') }]);
      return;
    }
    this.errors.set([]);
    this.notice.set(null);
    this.busy.set(true);
    this.api.post<PtxCase>('/cases', this.body()).subscribe({
      next: (c) => {
        this.busy.set(false);
        this.filed.set(c);
      },
      error: (e) => {
        this.busy.set(false);
        this.notice.set({ tone: 'error', text: `The application was not sent: ${errorText(e)}` });
      },
    });
  }

  warnings(): string {
    return ((this.filed()?.details as any)?.warnings || []).map((w: any) => w.upin).join(', ');
  }

  chargedFee(): number {
    return (this.filed()?.details as any)?.fee || 0;
  }
}
