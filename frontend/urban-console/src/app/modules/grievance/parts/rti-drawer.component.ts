import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { GrvAccess, RtiAppeal, RtiApplicationDetail, RtiDocument, RtiSetup } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { FieldComponent, TagComponent } from '../../../shared/ui';
import { RtiInputsComponent } from './rti-inputs.component';
import { RtiPenaltiesComponent } from './rti-penalties.component';
import { RtiThirdPartiesComponent } from './rti-third-parties.component';
import { PtxOutcome, PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { dayText, grvErrorText, whenText } from '../grv-utils';
import {
  FEE_MODES, decisionText, feeModeText, feeText, rtiActionText, rtiAppealTag, rtiChannelText, rtiDueText, rtiTag, rupees, thirdPartyTag,
} from '../rti-utils';

/** One thing the person can do to the application, or to one of its appeals, now. */
type Kind =
  | 'PAY' | 'RECORD_FEE' | 'REPLY' | 'ASK_COPY_FEE' | 'ROUTE' | 'TRANSFER_OUT' | 'NOTE' | 'FIRST_APPEAL' | 'SECOND_APPEAL'
  | 'HEARING' | 'EXTEND' | 'DECIDE' | 'SIC_UPDATE';

interface Choice {
  kind: Kind;
  en: string;
  te: string;
  icon: string;
  appeal?: RtiAppeal;
}

/**
 * The full RTI application (GRV-G20..G24): what was asked, the fee, the PIO and the time limit, the reply and its documents,
 * the appeals, what happened step by step, and what this person may do now. The server decides which (`can`), so the
 * applicant, the counter, the PIO, the appellate authority and the RTI cell each see only theirs.
 */
@Component({
  selector: 'app-rti-drawer',
  standalone: true,
  imports: [FormsModule, NgTemplateOutlet, IconComponent, FieldComponent, TagComponent, PtxOutcomeComponent, RtiInputsComponent, RtiPenaltiesComponent, RtiThirdPartiesComponent],
  templateUrl: './rti-drawer.component.html',
})
export class RtiDrawerComponent implements OnInit {
  readonly rtiNo = input.required<string>();
  readonly access = input.required<GrvAccess>();
  readonly closed = output<void>();
  readonly changed = output<void>();

  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly L = (en: string, te?: string) => this.i18n.L(en, te);
  readonly whenText = whenText;
  readonly dayText = dayText;
  readonly rupees = rupees;
  readonly feeModes = FEE_MODES;
  readonly feeModeText = feeModeText;
  readonly decisionText = (d: string | null, appeal = false) => decisionText(d, this.i18n.lang(), appeal);
  readonly actionText = (a: string) => rtiActionText(a, this.i18n.lang());
  readonly channelText = (c: string) => rtiChannelText(c, this.i18n.lang());
  readonly partyTag = thirdPartyTag;
  /** When it reached the office: the day alone where staff entered an earlier date than the day they registered it. */
  readonly receivedText = (a: RtiApplicationDetail) =>
    (a.receivedAt && Date.parse(a.createdAt) - Date.parse(a.receivedAt) > 3600000 ? dayText(a.receivedAt) : whenText(a.createdAt));
  readonly appealTag = (p: RtiAppeal) => rtiAppealTag(p, this.i18n.lang());

  readonly a = signal<RtiApplicationDetail | null>(null);
  readonly setup = signal<RtiSetup | null>(null);
  readonly failed = signal('');
  readonly notice = signal<PtxOutcome | null>(null);
  readonly busy = signal(false);
  readonly uploading = signal(false);
  readonly chosen = signal<Choice | null>(null);
  f: any = {};

  readonly staff = computed(() => !this.access().isCitizen);
  readonly tag = computed(() => (this.a() ? rtiTag(this.a()!, this.i18n.lang()) : null));
  readonly due = computed(() => (this.a() ? rtiDueText(this.a()!, this.i18n.lang()) : ''));
  readonly fee = computed(() => (this.a() ? feeText(this.a()!, this.i18n.lang()) : ''));
  readonly otherUnits = computed(() => (this.setup()?.units ?? []).filter((u) => u.isActive && u.code !== this.a()?.unitCode));
  /** Third parties whose information has not been given yet: a part reply says whose is. */
  readonly openParties = computed(() => (this.a()?.thirdParties ?? []).filter((t) => t.outcome !== 'GIVEN'));
  /** Documents departments sent, which the reply can pass on. */
  readonly departmentDocs = computed(() => (this.a()?.inputs ?? []).flatMap((i) => i.documents));
  readonly groundName = (code: string) => this.setup()?.refusalGrounds.find((g) => g.code === code)?.en || '';

  /** The actions on the application, the main one first; appeal actions sit with each appeal. */
  readonly choices = computed<Choice[]>(() => {
    const c = this.a()?.can;
    const a = this.a();
    if (!c || !a) return [];
    const list: Choice[] = [];
    if (c.pay) list.push({ kind: 'PAY', icon: 'ri-bank-card-line', ...(a.status === 'COPY_FEE_DUE'
      ? { en: `Pay ${rupees(a.copyFee)} for the copies`, te: `ప్రతులకు ${rupees(a.copyFee)} చెల్లించండి` }
      : { en: `Pay the fee of ${rupees(a.feeAmount)}`, te: `${rupees(a.feeAmount)} రుసుము చెల్లించండి` }) });
    if (c.reply) list.push({ kind: 'REPLY', en: 'Reply', te: 'సమాధానం', icon: 'ri-reply-line' });
    if (c.recordFee && !c.pay) list.push({ kind: 'RECORD_FEE', en: 'Record the fee taken', te: 'రుసుము నమోదు', icon: 'ri-money-rupee-circle-line' });
    if (c.askCopyFee) list.push({ kind: 'ASK_COPY_FEE', en: 'Ask a fee for copies', te: 'ప్రతుల రుసుము కోరండి', icon: 'ri-file-copy-line' });
    if (c.firstAppeal) list.push({ kind: 'FIRST_APPEAL', en: 'File a first appeal', te: 'మొదటి అప్పీలు చేయండి', icon: 'ri-scales-3-line' });
    if (c.secondAppeal) list.push({ kind: 'SECOND_APPEAL', en: 'File a second appeal', te: 'రెండవ అప్పీలు చేయండి', icon: 'ri-government-line' });
    if (c.route) list.push({ kind: 'ROUTE', en: 'Send to another unit', te: 'మరో విభాగానికి పంపండి', icon: 'ri-arrow-left-right-line' });
    if (c.transferOut) list.push({ kind: 'TRANSFER_OUT', en: 'Transfer to another office', te: 'మరో కార్యాలయానికి బదిలీ', icon: 'ri-share-forward-line' });
    if (c.note) list.push({ kind: 'NOTE', en: 'Add a note for staff', te: 'సిబ్బందికి గమనిక', icon: 'ri-sticky-note-line' });
    return list;
  });

  appealChoices(p: RtiAppeal): Choice[] {
    const c = p.can;
    if (!c) return [];
    const list: Choice[] = [];
    if (c.decide) list.push({ kind: 'DECIDE', en: 'Decide the appeal', te: 'అప్పీలుపై నిర్ణయం', icon: 'ri-auction-line', appeal: p });
    if (c.hearing) list.push({ kind: 'HEARING', en: p.hearingAt ? 'Change the hearing' : 'Set a hearing', te: 'విచారణ తేదీ', icon: 'ri-calendar-event-line', appeal: p });
    if (c.extend) list.push({ kind: 'EXTEND', en: 'Take more time (up to 45 days)', te: 'అదనపు సమయం', icon: 'ri-time-line', appeal: p });
    if (c.sicUpdate) list.push({ kind: 'SIC_UPDATE', en: 'Record the Commission’s update', te: 'కమిషన్ సమాచారం నమోదు', icon: 'ri-government-line', appeal: p });
    return list;
  }

  ngOnInit(): void {
    this.grv.get<RtiSetup>('/rti/setup').subscribe({ next: (s) => this.setup.set(s), error: () => this.setup.set(null) });
    this.load();
  }

  load(): void {
    this.failed.set('');
    this.grv.get<RtiApplicationDetail>(`/rti/applications/${encodeURIComponent(this.rtiNo())}`).subscribe({
      next: (d) => {
        this.a.set(d);
        const list = this.choices();
        this.choose(list.length === 1 && !this.staff() ? list[0] : null);
      },
      error: (e) => this.failed.set(grvErrorText(e)),
    });
  }

  /** A change made in one of the drawer's own sections: show the application as it now stands. */
  updated(r: { app: RtiApplicationDetail; notice: PtxOutcome }): void {
    this.a.set(r.app);
    this.choose(null);
    this.notice.set(r.notice);
    this.changed.emit();
  }

  isChosen(c: Choice): boolean {
    const x = this.chosen();
    return !!x && x.kind === c.kind && x.appeal?.id === c.appeal?.id;
  }

  toggle(c: Choice): void {
    this.choose(this.isChosen(c) ? null : c);
  }

  choose(c: Choice | null): void {
    this.chosen.set(c);
    this.f = {
      remark: '', mode: 'CASH', reference: '', decision: c?.appeal ? 'ALLOWED' : 'GRANTED', grounds: {} as { [code: string]: boolean },
      documents: [] as RtiDocument[], pages: null, unitCode: '', transferTo: '', delayReason: '', hearingAt: '', sicStatus: '',
      orderRef: '', given: {} as { [id: string]: boolean }, tried: false,
    };
  }

  kind(): Kind | '' {
    return this.chosen()?.kind || '';
  }

  lateAppeal(): boolean {
    const a = this.a();
    if (!a) return false;
    return (this.kind() === 'FIRST_APPEAL' && a.can.firstAppealLate) || (this.kind() === 'SECOND_APPEAL' && a.can.secondAppealLate);
  }

  pickedGrounds(): string[] {
    return Object.entries(this.f.grounds || {}).filter(([, on]) => on).map(([code]) => code);
  }

  /** The third parties whose information this reply gives. */
  givenParties(): string[] {
    const all = this.openParties();
    return (this.f.decision === 'GRANTED' ? all : this.f.decision === 'PARTLY' ? all.filter((t) => this.f.given[t.id]) : []).map((t) => t.id);
  }

  copyFee(): number {
    const pages = Number(this.f.pages) || 0;
    return pages * (this.setup()?.fees.perPage ?? 0);
  }

  /** What is missing before this can be sent, and which field it belongs to. */
  problem(): { field: string; text: string } | null {
    const f = this.f;
    const r = (f.remark || '').trim();
    const no = (field: string, text: string) => ({ field, text });
    switch (this.kind()) {
      case 'RECORD_FEE': return f.mode !== 'CASH' && !(f.reference || '').trim() ? no('reference', 'Enter the draft, postal order or stamp number.') : null;
      case 'REPLY':
        if (f.decision !== 'GRANTED' && !this.pickedGrounds().length) return no('grounds', 'Choose the section the information is withheld under.');
        {
          const given = this.givenParties();
          const early = this.openParties().find((t) => t.waiting && given.includes(t.id));
          if (early) return no('parties', `${early.name} has until ${dayText(early.respondBy)} to answer. Their information cannot be given before then.`);
        }
        return r.length < 10 ? no('remark', 'Write the reply to the applicant (10 letters or more).') : null;
      case 'ASK_COPY_FEE': return Number(f.pages) >= 1 ? null : no('pages', 'Enter how many pages will be copied.');
      case 'ROUTE': return f.unitCode ? null : no('unit', 'Choose the unit that holds the information.');
      case 'TRANSFER_OUT': return (f.transferTo || '').trim().length >= 3 ? null : no('transferTo', 'Name the office that holds the information.');
      case 'NOTE': return r.length < 3 ? no('remark', 'Write the note.') : null;
      case 'FIRST_APPEAL':
      case 'SECOND_APPEAL':
        if (r.length < 10) return no('remark', this.L('Say why you are not satisfied (10 letters or more).', 'ఎందుకు సంతృప్తి లేదో రాయండి (10 అక్షరాలు లేదా ఎక్కువ).'));
        return this.lateAppeal() && (f.delayReason || '').trim().length < 3 ? no('delay', this.L('Say why the appeal is late.', 'అప్పీలు ఆలస్యానికి కారణం రాయండి.')) : null;
      case 'HEARING': return f.hearingAt ? null : no('hearing', 'Choose the date and time of the hearing.');
      case 'EXTEND': return r.length < 10 ? no('remark', 'Write the reasons for taking longer (10 letters or more).') : null;
      case 'DECIDE': return r.length < 10 ? no('remark', 'Write the order (10 letters or more).') : null;
      case 'SIC_UPDATE':
        if (!(f.sicStatus || '').trim()) return no('sic', 'Say what the Commission did, for example “Hearing listed”.');
        return f.decision && f.decision !== 'NONE' && r.length < 10 ? no('remark', 'Write what the Commission ordered.') : null;
      default: return null;
    }
  }

  err(field: string): string {
    const p = this.f.tried ? this.problem() : null;
    return p && p.field === field ? p.text : '';
  }

  remarkLabel(): string {
    switch (this.kind()) {
      case 'REPLY': return 'Reply to the applicant';
      case 'NOTE': return 'Note (staff only)';
      case 'FIRST_APPEAL': case 'SECOND_APPEAL': return this.L('Why you are appealing', 'అప్పీలుకు కారణం');
      case 'EXTEND': return 'Reasons for taking longer';
      case 'DECIDE': return 'The order';
      case 'SIC_UPDATE': return 'What the Commission ordered';
      default: return 'Remarks';
    }
  }

  remarkShown(): boolean {
    return !['PAY', 'RECORD_FEE', 'HEARING'].includes(this.kind());
  }

  remarkOptional(): boolean {
    return ['ASK_COPY_FEE', 'ROUTE', 'TRANSFER_OUT'].includes(this.kind()) || (this.kind() === 'SIC_UPDATE' && (!this.f.decision || this.f.decision === 'NONE'));
  }

  /** Adds a reply document or an appeal order (PDF or photo). */
  attach(ev: Event, into: 'documents' | 'order'): void {
    const input = ev.target as HTMLInputElement;
    const file = input.files?.[0];
    if (!file) return;
    this.uploading.set(true);
    this.grv.upload(file, file.name).subscribe({
      next: (r) => {
        this.uploading.set(false);
        input.value = '';
        if (into === 'order') this.f.orderRef = r.ref;
        else this.f.documents = [...this.f.documents, { ref: r.ref, name: file.name.slice(0, 150) }];
      },
      error: (e) => {
        this.uploading.set(false);
        input.value = '';
        this.notice.set({ tone: 'error', text: `The file was not added: ${grvErrorText(e)}` });
      },
    });
  }

  hasDoc(d: RtiDocument): boolean {
    return this.f.documents.some((x: RtiDocument) => x.ref === d.ref);
  }

  /** Puts a department's document into the reply, or takes it out. */
  toggleDoc(d: RtiDocument): void {
    this.f.documents = this.hasDoc(d) ? this.f.documents.filter((x: RtiDocument) => x.ref !== d.ref) : [...this.f.documents, { ref: d.ref, name: d.name }];
  }

  removeDoc(d: RtiDocument): void {
    this.f.documents = this.f.documents.filter((x: RtiDocument) => x !== d);
  }

  /** Downloads a stored document with the sign-in (a plain link cannot send it). */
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
      error: () => this.notice.set({ tone: 'error', text: this.L('The document could not be opened.', 'పత్రం తెరవలేదు.') }),
    });
  }

  submit(): void {
    const a = this.a()!;
    const choice = this.chosen()!;
    this.f.tried = true;
    if (this.problem()) return;
    const f = this.f;
    const no = encodeURIComponent(a.rtiNo);
    const remark = (f.remark || '').trim() || null;
    let call;
    switch (choice.kind) {
      case 'PAY': call = this.grv.post(`/rti/applications/${no}/pay`, { kind: a.status === 'COPY_FEE_DUE' ? 'COPIES' : 'APPLICATION', mode: 'ONLINE' }); break;
      case 'RECORD_FEE':
        call = this.grv.post(`/rti/applications/${no}/pay`, {
          kind: a.status === 'COPY_FEE_DUE' ? 'COPIES' : 'APPLICATION', mode: f.mode, reference: (f.reference || '').trim() || null,
        });
        break;
      case 'FIRST_APPEAL':
      case 'SECOND_APPEAL':
        call = this.grv.post(`/rti/applications/${no}/appeals`, {
          level: choice.kind === 'FIRST_APPEAL' ? 1 : 2, grounds: remark, delayReason: (f.delayReason || '').trim() || null,
        });
        break;
      case 'HEARING': case 'EXTEND': case 'DECIDE': case 'SIC_UPDATE':
        call = this.grv.post(`/rti/appeals/${encodeURIComponent(choice.appeal!.appealNo)}/actions`, {
          action: choice.kind, remark, hearingAt: f.hearingAt || null, orderRef: f.orderRef || null,
          decision: choice.kind === 'DECIDE' || (choice.kind === 'SIC_UPDATE' && f.decision !== 'NONE') ? f.decision : null,
          sicStatus: choice.kind === 'SIC_UPDATE' ? f.sicStatus.trim() : null,
        });
        break;
      default:
        call = this.grv.post(`/rti/applications/${no}/actions`, {
          action: choice.kind, remark, unitCode: f.unitCode || null, transferTo: (f.transferTo || '').trim() || null,
          pages: choice.kind === 'ASK_COPY_FEE' ? Number(f.pages) : null, decision: choice.kind === 'REPLY' ? f.decision : null,
          grounds: choice.kind === 'REPLY' && f.decision !== 'GRANTED' ? this.pickedGrounds() : null,
          documents: choice.kind === 'REPLY' ? f.documents : null, thirdPartiesGiven: choice.kind === 'REPLY' ? this.givenParties() : null,
        });
    }
    this.busy.set(true);
    call.subscribe({
      next: (r: any) => {
        this.busy.set(false);
        this.notice.set({ tone: 'ok', text: this.doneText(choice.kind, r) });
        this.changed.emit();
        if (choice.kind === 'ROUTE' && !r?.can) {
          this.chosen.set(null);
          this.a.set(null);
          this.failed.set(`Sent to ${r?.unitEn || 'the other unit'}. It is now with their PIO.`);
          return;
        }
        this.load();
      },
      error: (e) => {
        this.busy.set(false);
        this.notice.set({ tone: 'error', text: `${this.L('Nothing was changed', 'ఏదీ మారలేదు')}: ${grvErrorText(e)}` });
      },
    });
  }

  private doneText(kind: Kind, r: any): string {
    switch (kind) {
      case 'PAY': return this.L(`Paid (reference ${r?.feeReference || r?.copyFeeReference || ''}). The PIO's time limit is running.`, 'చెల్లింపు పూర్తైంది.');
      case 'RECORD_FEE': return `Fee recorded. The reply is due ${dayText(r?.dueAt)}.`;
      case 'REPLY': return 'Reply sent. The applicant is told by SMS, with how to appeal.';
      case 'ASK_COPY_FEE': return r?.copyFeeStatus === 'EXEMPT' ? 'No fee: the applicant is below the poverty line.' : 'Fee for copies asked. The time limit is paused until it is paid.';
      case 'ROUTE': return `Sent to ${r?.unitEn || 'the other unit'}. Their PIO is told.`;
      case 'TRANSFER_OUT': return 'Transferred. The applicant is told where it went.';
      case 'FIRST_APPEAL': return this.L('First appeal filed. The appellate authority decides within 30 days.', 'మొదటి అప్పీలు దాఖలైంది. 30 రోజుల్లో నిర్ణయం.');
      case 'SECOND_APPEAL': return this.L('Second appeal sent to the Information Commission.', 'రెండవ అప్పీలు సమాచార కమిషన్‌కు పంపబడింది.');
      case 'HEARING': return 'Hearing set. The applicant and the PIO are told.';
      case 'EXTEND': return 'Time to decide extended to 45 days from filing.';
      case 'DECIDE': return 'Order recorded. The applicant is told.';
      case 'SIC_UPDATE': return 'Commission update recorded. The applicant is told.';
      default: return 'Saved.';
    }
  }

  close(): void {
    if (!this.busy()) this.closed.emit();
  }
}
