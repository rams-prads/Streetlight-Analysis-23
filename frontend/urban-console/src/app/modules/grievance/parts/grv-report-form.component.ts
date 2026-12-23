import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { GrvAccess, GrvAreaIncident, GrvCategory, GrvScan, GrvSimilar, GrvTicket } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { ErrorSummaryComponent, FieldComponent, PjFormError } from '../../../shared/ui';
import {
  channelText, compressPhoto, currentPosition, dataUrlToBlob, distanceText, grvErrorText, grvTag, whenText,
} from '../grv-utils';
import { GrvPetitionFieldsComponent, noPetition, petitionBody } from './grv-petition-fields.component';
import { GrvReferFieldsComponent, noReferral, referBody } from './grv-refer-fields.component';
import { GrvAreaNotesComponent } from './grv-area-notes.component';
import { takeDraft } from '../report-draft';
import { cleanCode, forgetScan, waitingScan } from '../scan-utils';

/** Channels staff log complaints from; the portal and app are the citizen's own. */
const STAFF_CHANNELS = ['WALK_IN', 'CALL_CENTRE', 'LETTER', 'EMAIL', 'WHATSAPP', 'SOCIAL_MEDIA'];

/**
 * A new complaint (GRV-G01..G03, G06, G08): what the problem is (or left for the words to sort), where it is (the ward found
 * from the location, or chosen), an optional photo, and, for staff, who is complaining with their mobile checked by a
 * one-time code. Complaints like it that are already open nearby are shown before sending, so people can see it is known.
 */
@Component({
  selector: 'app-grv-report-form',
  standalone: true,
  imports: [FormsModule, IconComponent, FieldComponent, ErrorSummaryComponent, GrvReferFieldsComponent, GrvPetitionFieldsComponent, GrvAreaNotesComponent],
  templateUrl: './grv-report-form.component.html',
})
export class GrvReportFormComponent implements OnInit {
  readonly access = input.required<GrvAccess>();
  readonly filed = output<GrvTicket>();

  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly L = (en: string, te?: string) => this.i18n.L(en, te);
  readonly channels = STAFF_CHANNELS;
  readonly channelText = (c: string) => channelText(c, this.i18n.lang());
  readonly distanceText = distanceText;
  readonly whenText = whenText;
  readonly tagOf = (s: GrvSimilar) => grvTag({ status: s.status as any, late: false }, this.i18n.lang());

  readonly staff = computed(() => !this.access().isCitizen);
  /** Every kind of complaint the city takes, grouped by department. */
  readonly groups = computed(() =>
    this.access().departments.filter((d) => d.isActive)
      .map((d) => ({ ...d, categories: d.categories.filter((c) => c.isActive && (!this.asset() || this.asset()!.categoryCodes.includes(c.code))) }))
      .filter((d) => d.categories.length),
  );

  /** The thing whose code was scanned or typed: it gives the place and the choices. */
  readonly asset = signal<GrvScan | null>(null);
  readonly codeError = signal('');
  f: any = this.blank();
  readonly tried = signal(false);
  readonly busy = signal(false);
  readonly uploading = signal(false);
  readonly locating = signal(false);
  readonly sendError = signal('');
  /** The problems as listed at the top: set only when sending, so the box does not take focus while the person types. */
  readonly summary = signal<PjFormError[]>([]);
  readonly similar = signal<GrvSimilar[]>([]);
  /** Problems already declared for the area. */
  readonly known = signal<GrvAreaIncident[]>([]);
  /** The one-time code step: '' (not started), 'sent', 'checked'. */
  readonly otp = signal<'' | 'sent' | 'checked'>('');
  readonly otpNote = signal('');

  private blank(): any {
    return {
      channel: 'WALK_IN', categoryCode: '', subcategoryCode: '', subjectNo: '', description: '', complainantName: '', mobile: '', email: '', code: '', verificationToken: '',
      idSeen: false, wardId: '', address: '', landmark: '', latitude: null, longitude: null, photoRef: '', priority: '', isVip: false,
      vipReference: '', codeTyped: '', refer: noReferral(), isPetition: false, petition: noPetition(),
    };
  }

  ngOnInit(): void {
    const code = waitingScan();
    forgetScan();
    if (code) this.useCode(code);
    const draft = takeDraft(); // carried over from the assistant
    if (draft) {
      this.f.description = draft.description;
      this.f.categoryCode = draft.categoryCode;
    }
  }

  useCode(typed: string): void {
    const code = cleanCode(typed);
    this.f.codeTyped = typed;
    this.codeError.set(code ? '' : this.L('A code looks like SL-00012. Check the label.', 'కోడ్ SL-00012 లా ఉంటుంది. లేబుల్ చూడండి.'));
    if (!code) return;
    this.grv.get<GrvScan>(`/assets/scan/${encodeURIComponent(code)}`).subscribe({
      next: (a) => {
        this.asset.set(a);
        const all = this.groups().flatMap((d) => d.categories);
        const kept = all.find((c) => c.code === this.f.categoryCode);
        if (!kept) this.pick(all.length === 1 ? all[0] : null);
        this.similar.set([]);
      },
      error: (e) => this.codeError.set(grvErrorText(e)),
    });
  }

  dropCode(): void {
    this.asset.set(null);
    this.f.codeTyped = '';
    this.checkSimilar();
  }

  pick(c: GrvCategory | null): void {
    this.f.categoryCode = c?.code || '';
    this.f.subcategoryCode = '';
    this.f.subjectNo = '';
    this.checkSimilar();
  }

  /** The chosen kind, with its sub-categories. */
  chosen(): GrvCategory | undefined {
    return this.access().departments.flatMap((d) => d.categories).find((c) => c.code === this.f.categoryCode);
  }

  /** The number the module that does this work goes by; asked for, never required. */
  numberLabel(): string {
    const module = this.chosen()?.moduleCode;
    return module === 'PTX' ? this.L('Property number', 'ఆస్తి సంఖ్య') : module === 'WTR' ? this.L('Water connection number', 'నీటి కనెక్షన్ సంఖ్య') : module === 'UCH' ? this.L('Account, bill or fine number', 'ఖాతా, బిల్లు లేదా జరిమానా సంఖ్య') : '';
  }

  /** Name for the chosen kind of complaint. */
  chosenName(): string {
    for (const d of this.access().departments) {
      const c = d.categories.find((x) => x.code === this.f.categoryCode);
      if (c) return `${this.i18n.name(c)} · ${this.i18n.name(d)}`;
    }
    return '';
  }

  wardName(): string {
    const w = this.access().wards.find((x) => x.wardId === this.f.wardId);
    return w ? `${w.wardNumber} · ${w.wardName}` : '';
  }

  async locate(): Promise<void> {
    this.locating.set(true);
    try {
      const p = await currentPosition();
      this.f.latitude = p.lat;
      this.f.longitude = p.lng;
      this.checkSimilar();
    } catch (e: any) {
      this.sendError.set(e?.message || this.L('The location could not be read.', 'స్థానం తెలియలేదు.'));
    } finally {
      this.locating.set(false);
    }
  }

  async attach(ev: Event): Promise<void> {
    const input = ev.target as HTMLInputElement;
    const file = input.files?.[0];
    if (!file) return;
    this.uploading.set(true);
    try {
      const blob = dataUrlToBlob(await compressPhoto(file));
      this.grv.upload(blob, 'photo.jpg').subscribe({
        next: (r) => {
          this.f.photoRef = r.ref;
          this.uploading.set(false);
        },
        error: (e) => {
          this.uploading.set(false);
          input.value = '';
          this.sendError.set(`${this.L('The photo was not added', 'ఫోటో జత కాలేదు')}: ${grvErrorText(e)}`);
        },
      });
    } catch (e: any) {
      this.uploading.set(false);
      input.value = '';
      this.sendError.set(e?.message || 'The photo could not be read.');
    }
  }

  /** Open complaints of the same kind nearby, without anyone's details. */
  checkSimilar(): void {
    const f = this.f;
    if (f.categoryCode && (f.wardId || f.latitude != null)) {
      this.grv.get<GrvAreaIncident[]>('/area-incidents', { categoryCode: f.categoryCode, wardId: f.wardId, latitude: f.latitude, longitude: f.longitude })
        .subscribe({ next: (k) => this.known.set(k), error: () => this.known.set([]) });
    } else this.known.set([]);
    if (this.asset() || !f.categoryCode || (!f.wardId && f.latitude == null)) {
      this.similar.set([]);
      return;
    }
    this.grv.get<GrvSimilar[]>('/tickets/similar', {
      categoryCode: f.categoryCode, wardId: f.wardId, latitude: f.latitude, longitude: f.longitude, text: f.description,
    }).subscribe({ next: (s) => this.similar.set(s), error: () => this.similar.set([]) });
  }

  // ---- the mobile number check (staff) ----
  mobileOk(): boolean {
    return /^[6-9]\d{9}$/.test(`${this.f.mobile || ''}`.trim());
  }

  sendCode(): void {
    if (!this.mobileOk()) {
      this.otpNote.set('Enter a 10-digit mobile number first.');
      return;
    }
    this.grv.post<any>('/verify/send', { mobile: this.f.mobile.trim() }).subscribe({
      next: (r) => {
        this.otp.set('sent');
        this.f.code = '';
        // no SMS gateway yet: in development the server shows the code so the check can be tried
        this.otpNote.set(r.devCode ? `Code sent. Test system: the code is ${r.devCode}.` : `Code sent. It works for ${r.expiresInMinutes} minutes.`);
      },
      error: (e) => this.otpNote.set(grvErrorText(e)),
    });
  }

  checkCode(): void {
    this.grv.post<any>('/verify/check', { mobile: this.f.mobile.trim(), code: `${this.f.code || ''}`.trim() }).subscribe({
      next: (r) => {
        this.f.verificationToken = r.verificationToken;
        this.otp.set('checked');
        this.otpNote.set('Mobile number checked.');
      },
      error: (e) => this.otpNote.set(grvErrorText(e)),
    });
  }

  mobileChanged(): void {
    this.otp.set('');
    this.f.verificationToken = '';
    this.otpNote.set('');
  }

  // ---- checking and sending ----
  /** Every problem, in the order the fields appear on the page. */
  problems(): PjFormError[] {
    const f = this.f;
    const list: PjFormError[] = [];
    if (this.staff()) {
      if (['WALK_IN', 'CALL_CENTRE'].includes(f.channel) && !(f.complainantName || '').trim()) list.push({ fieldId: 'grv-name', text: 'Enter the name of the person complaining' });
      if (['WALK_IN', 'CALL_CENTRE', 'WHATSAPP'].includes(f.channel) && !f.mobile) list.push({ fieldId: 'grv-mobile', text: 'Enter their mobile number, so they are told how it goes' });
      else if (f.mobile && !this.mobileOk()) list.push({ fieldId: 'grv-mobile', text: 'Enter a 10-digit mobile number that starts with 6, 7, 8 or 9' });
    }
    if (this.staff() && f.isPetition && !f.petition.letterRef) list.push({ fieldId: 'grv-letter', text: 'Add the scanned petition' });
    if ((f.description || '').trim().length < 10) {
      list.push({ fieldId: 'grv-desc', text: this.L('Say what the problem is in a sentence (10 letters or more)', 'సమస్యను ఒక వాక్యంలో రాయండి (10 అక్షరాలు లేదా ఎక్కువ)') });
    }
    if (this.asset() && !f.categoryCode) list.unshift({ fieldId: 'grv-kinds', text: this.L('Choose what is wrong with it', 'దానికి ఏమైందో ఎంచుకోండి') });
    if (!this.asset() && !f.wardId && f.latitude == null) {
      list.push({ fieldId: 'grv-ward', text: this.L('Share the location, or choose the ward', 'స్థానం పంచుకోండి, లేదా వార్డు ఎంచుకోండి') });
    }
    if (this.staff() && f.isVip && !f.refer.representativeId && !(f.vipReference || '').trim()) list.push({ fieldId: 'grv-vip', text: 'Say who referred it, for example the ward councillor' });
    return list;
  }

  err(id: string): string {
    return this.tried() ? this.problems().find((p) => p.fieldId === id)?.text || '' : '';
  }

  send(): void {
    this.tried.set(true);
    this.sendError.set('');
    this.summary.set(this.problems());
    if (this.summary().length) return;
    const f = this.f;
    const body: any = {
      categoryCode: f.categoryCode || null, subcategoryCode: f.subcategoryCode || null, subjectNo: (this.numberLabel() && f.subjectNo.trim()) || null, description: f.description.trim(), wardId: f.wardId || null, address: f.address.trim() || null,
      landmark: f.landmark.trim() || null, latitude: f.latitude, longitude: f.longitude, photoRef: f.photoRef || null,
    };
    if (this.asset()) Object.assign(body, { assetCode: this.asset()!.code, wardId: null, address: null, landmark: null, latitude: null, longitude: null });
    if (this.staff()) {
      Object.assign(body, {
        channel: f.channel, complainantName: f.complainantName.trim() || null, mobile: f.mobile.trim() || null, email: f.email.trim() || null,
        verificationToken: f.verificationToken || null, idSeen: f.idSeen, priority: f.priority || null, isVip: f.isVip,
        vipReference: f.isVip && !f.refer.representativeId ? f.vipReference.trim() : null,
        petition: f.isPetition ? petitionBody(f.petition) : null,
        referral: f.isVip && f.refer.representativeId ? referBody(f.refer) : null,
      });
    } else {
      body.channel = 'PORTAL';
    }
    this.busy.set(true);
    this.grv.post<GrvTicket>('/tickets', body).subscribe({
      next: (t) => {
        this.busy.set(false);
        this.filed.emit(t);
      },
      error: (e) => {
        this.busy.set(false);
        this.sendError.set(`${this.L('The complaint was not sent', 'ఫిర్యాదు పంపబడలేదు')}: ${grvErrorText(e)}`);
      },
    });
  }

  reset(): void {
    this.asset.set(null);
    this.codeError.set('');
    this.f = this.blank();
    this.tried.set(false);
    this.summary.set([]);
    this.similar.set([]);
    this.known.set([]);
    this.otp.set('');
    this.otpNote.set('');
    this.sendError.set('');
  }
}
