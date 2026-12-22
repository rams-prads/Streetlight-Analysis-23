import { Component, ElementRef, OnInit, afterRenderEffect, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { GrvAccess, GrvEvidence, GrvExtension, GrvSubcategory, GrvTicketDetail } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { FieldComponent, MiniMapComponent, TagComponent } from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import {
  actionText, channelText, compressPhoto, currentPosition, dataUrlToBlob, distanceText, dueText, grvErrorText, grvTag, HAPPINESS, happinessText, metresBetween,
  priorityText, whenText, plural, dayText,
} from '../grv-utils';
import { rupees } from '../rti-utils';
import { limitText, requestTypeText } from '../kind-utils';
import { GrvFacesComponent } from './grv-faces.component';
import { GrvPhotoComponent } from './grv-photo.component';
import { GrvPetitionFieldsComponent, noPetition, petitionBody } from './grv-petition-fields.component';
import { hearingText, petitionTag } from '../petition-utils';
import { GrvReferFieldsComponent, noReferral, referBody } from './grv-refer-fields.component';
import { GrvAreaNotesComponent } from './grv-area-notes.component';
import { downloadStored } from './grv-scan-file.component';

/** One thing the person can do to the complaint now. */
type Kind =
  | 'START' | 'RESOLVE' | 'ASSIGN' | 'TRANSFER' | 'SET_PRIORITY' | 'MERGE' | 'REJECT' | 'NOTE' | 'REOPEN' | 'SET_PLACE' | 'SET_TOPIC'
  | 'HAND_OVER' | 'REFER' | 'PETITION' | 'EXTEND' | 'DECIDE' | 'AUDIT' | 'RATE' | 'CITIZEN_REOPEN';

interface Choice {
  kind: Kind;
  en: string;
  te: string;
  icon: string;
  main?: boolean;
}

/**
 * The full complaint, opened from a register row or the citizen's list: what was reported, the photos, the repeats and the
 * extra time asked, what happened step by step, and the actions this person may take now. The server decides which
 * (`can`), so field staff, officers, the grievance cell and the citizen each see only theirs. Outcomes stay on the page.
 */
@Component({
  selector: 'app-grv-ticket-drawer',
  standalone: true,
  imports: [FormsModule, IconComponent, FieldComponent, MiniMapComponent, TagComponent, PtxOutcomeComponent, GrvPhotoComponent, GrvFacesComponent, GrvReferFieldsComponent, GrvPetitionFieldsComponent, GrvAreaNotesComponent],
  templateUrl: './grv-ticket-drawer.component.html',
})
export class GrvTicketDrawerComponent implements OnInit {
  readonly ticketNo = input.required<string>();
  readonly access = input.required<GrvAccess>();
  readonly closed = output<void>();
  /** Something was changed: the list behind should reload. */
  readonly changed = output<void>();

  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly L = (en: string, te?: string) => this.i18n.L(en, te);
  readonly whenText = whenText;
  readonly first = /^./;
  readonly upper = (c: string) => c.toUpperCase();
  readonly dayText = dayText;
  readonly plural = plural;
  readonly hearingText = hearingText;
  readonly petitionTag = petitionTag;
  readonly rupees = rupees;
  readonly limitText = limitText;
  readonly typeText = (v: string) => requestTypeText(v, this.i18n.lang());
  readonly distanceText = distanceText;
  readonly actionText = (a: string) => actionText(a, this.i18n.lang());
  readonly channelText = (c: string) => channelText(c, this.i18n.lang());
  readonly priorityText = (p: string) => priorityText(p, this.i18n.lang());

  readonly t = signal<GrvTicketDetail | null>(null);
  readonly failed = signal('');
  readonly notice = signal<PtxOutcome | null>(null);
  private host = inject<ElementRef<HTMLElement>>(ElementRef);
  /** The buttons sit far below the top of the panel, so the result is brought into view when it appears. */
  private showNotice = afterRenderEffect(() => {
    if (this.notice()) this.host.nativeElement.querySelector('app-ptx-outcome')?.scrollIntoView({ block: 'center' });
  });
  readonly busy = signal(false);
  readonly chosen = signal<Kind | ''>('');
  readonly uploading = signal(false);
  readonly locating = signal(false);
  f: any = {};
  readonly happinessText = happinessText;
  readonly moodIcon = (level: string) => HAPPINESS.find((h) => h.level === level)?.icon || 'ri-emotion-line';

  readonly tag = computed(() => (this.t() ? grvTag(this.t()!, this.i18n.lang()) : null));
  readonly due = computed(() => (this.t() ? dueText(this.t()!, this.i18n.lang()) : ''));
  readonly staff = computed(() => !this.access().isCitizen);
  readonly pendingExtension = computed<GrvExtension | null>(() => this.t()?.extensions?.find((e) => e.status === 'PENDING') ?? null);
  readonly transferCategories = computed(() => this.access().departments.find((d) => d.code === this.f.departmentCode)?.categories.filter((c) => c.isActive) ?? []);

  /** The actions on offer, the main one first. */
  readonly choices = computed<Choice[]>(() => {
    const c = this.t()?.can;
    if (!c) return [];
    const list: Choice[] = [];
    if (c.handOver) {
      const h = this.t()!.handoff!;
      const needs = h.status === 'NEEDS_NUMBER';
      list.push({ kind: 'HAND_OVER', icon: 'ri-share-forward-line', main: needs, te: 'పని చేసే బృందానికి పంపండి', en: needs ? `Add the ${h.numberName} and send it on` : `Send it to ${h.moduleName}${h.status === 'RETURNED' ? ' again' : ''}` });
    }
    if (c.resolve) list.push({ kind: 'RESOLVE', en: 'Mark it fixed', te: 'పరిష్కరించినట్లు గుర్తించండి', icon: 'ri-checkbox-circle-line', main: true });
    if (c.start) {
      list.push(this.t()!.status === 'IN_PROGRESS'
        ? { kind: 'START', en: 'Add the photo from before the work', te: 'పనికి ముందు ఫోటో జత చేయండి', icon: 'ri-camera-line', main: true }
        : { kind: 'START', en: 'Start the work', te: 'పని ప్రారంభించండి', icon: 'ri-play-circle-line', main: !c.resolve });
    }
    if (c.assign) list.push({ kind: 'ASSIGN', en: 'Give it to someone', te: 'ఒకరికి ఇవ్వండి', icon: 'ri-user-shared-line' });
    if (c.requestExtension) list.push({ kind: 'EXTEND', en: 'Ask for more time', te: 'అదనపు సమయం కోరండి', icon: 'ri-time-line' });
    if (c.decideExtension) list.push({ kind: 'DECIDE', en: 'Decide on more time', te: 'అదనపు సమయంపై నిర్ణయం', icon: 'ri-scales-3-line', main: true });
    if (c.audit) list.push({ kind: 'AUDIT', en: 'Check the work', te: 'పనిని తనిఖీ చేయండి', icon: 'ri-shield-check-line', main: true });
    if (c.rate) {
      list.push(this.staff() ? { kind: 'RATE', en: 'Record the citizen’s answer', te: 'పౌరుడి సమాధానం నమోదు చేయండి', icon: 'ri-emotion-line', main: true }
        : { kind: 'RATE', en: 'Yes, it is fixed', te: 'అవును, పరిష్కారమైంది', icon: 'ri-checkbox-circle-line', main: true });
    }
    if (c.reopen) {
      list.push({ kind: 'CITIZEN_REOPEN', icon: 'ri-restart-line', ...(c.rate && !this.staff()
        ? { en: 'No, reopen it', te: 'లేదు, మళ్లీ తెరవండి' }
        : this.t()!.status === 'REJECTED' ? { en: 'Ask a senior officer to look again', te: 'సీనియర్ అధికారిని మళ్లీ చూడమని అడగండి' } : { en: 'It is not fixed: reopen', te: 'పరిష్కారం కాలేదు: మళ్లీ తెరవండి' }) });
    }
    if (c.transfer) list.push({ kind: 'TRANSFER', en: 'Send to another department', te: 'మరో విభాగానికి పంపండి', icon: 'ri-arrow-left-right-line' });
    if (c.setTopic && this.subs(this.t()!.categoryCode).length) list.push({ kind: 'SET_TOPIC', en: 'Say what it is, more closely', te: 'మరింత స్పష్టంగా వర్గీకరించండి', icon: 'ri-node-tree' });
    if (c.priority) list.push({ kind: 'SET_PRIORITY', en: 'Priority or VIP', te: 'ప్రాధాన్యత / VIP', icon: 'ri-flag-line' });
    if (this.t()!.canRefer) list.push({ kind: 'REFER', en: this.t()!.referral ? 'Change who sent it' : 'Sent by a councillor, MLA or MP', te: 'ప్రజాప్రతినిధి పంపినది', icon: 'ri-user-star-line' });
    if (this.t()!.canPetition) list.push({ kind: 'PETITION', en: 'They brought a petition', te: 'అర్జీ తెచ్చారు', icon: 'ri-file-text-line' });
    if (c.setPlace) list.push({ kind: 'SET_PLACE', en: 'Correct the place', te: 'స్థలం సరిచేయండి', icon: 'ri-map-pin-line' });
    if (c.merge) list.push({ kind: 'MERGE', en: 'Join to a repeat', te: 'పునరావృతంతో కలపండి', icon: 'ri-git-merge-line' });
    if (c.reopenAsStaff && !c.reopen) list.push({ kind: 'REOPEN', en: 'Reopen', te: 'మళ్లీ తెరవండి', icon: 'ri-restart-line' });
    if (c.reject) list.push({ kind: 'REJECT', en: 'Close without action', te: 'చర్య లేకుండా మూసివేయండి', icon: 'ri-close-circle-line' });
    if (c.note) list.push({ kind: 'NOTE', en: 'Add a note for staff', te: 'సిబ్బందికి గమనిక', icon: 'ri-sticky-note-line' });
    return list;
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set('');
    this.grv.get<GrvTicketDetail>(`/tickets/${encodeURIComponent(this.ticketNo())}`).subscribe({
      next: (d) => {
        this.t.set(d);
        // only one action at a time: open it straight away when there is just one, as for most citizens
        const list = this.choices();
        this.choose(list.length === 1 && !this.staff() ? list[0].kind : '');
      },
      error: (e) => this.failed.set(grvErrorText(e)),
    });
  }

  choose(kind: Kind | ''): void {
    const t = this.t();
    this.chosen.set(kind);
    this.f = {
      remark: '', photoRef: '', photoTakenAt: null, latitude: null, longitude: null, assignTo: '', departmentCode: t?.departmentCode || '',
      categoryCode: '', subcategoryCode: '', priority: t?.priority || 'NORMAL', isVip: !!t?.isVip, vipReference: t?.vipReference || '', intoTicketNo: '', subjectNo: t?.handoff?.subjectNo || '',
      hours: 24, decision: 'APPROVE', result: '', method: '', level: '', tried: false, refer: noReferral(), petition: noPetition(),
    };
    if (kind === 'REFER' && t?.referral) {
      const r = t.referral;
      this.f.refer = { representativeId: r.representativeId, letterNo: r.letterNo || '', letterDate: r.letterDate || '', letterRef: r.letterRef || '' };
    }
    if (kind === 'MERGE' && t?.possibleDuplicateOf) this.f.intoTicketNo = t.possibleDuplicateOf;
  }

  /** What is missing before this action can be sent, and which field it belongs to; null when nothing is. */
  problem(): { field: string; text: string } | null {
    const f = this.f;
    const r = (f.remark || '').trim();
    const no = (field: string, text: string) => ({ field, text });
    switch (this.chosen()) {
      case 'RESOLVE':
        if (r.length < 5) return no('remark', this.L('Say what was done (5 letters or more). The citizen reads it.', 'ఏమి చేశారో రాయండి (5 అక్షరాలు లేదా ఎక్కువ).'));
        if (!f.photoRef) return no('photo', this.L('Attach a photo of the work done. It is the proof the citizen and the checker see.', 'చేసిన పని ఫోటో జత చేయండి.'));
        return this.placeProblem();
      case 'START':
        if (this.asksPhoto() && !f.photoRef) return no('photo', 'Take a photo of the problem before the work starts.');
        return this.asksPhoto() ? this.placeProblem() : null;
      case 'SET_PLACE':
        if (f.latitude == null) return no('place', 'Mark the right place on the map.');
        return r.length < 5 ? no('remark', 'Say why the place is changed (5 letters or more).') : null;
      case 'ASSIGN':
        if (!f.assignTo) return no('who', 'Choose who to give it to.');
        return this.t()?.assignedTo && r.length < 5 ? no('remark', 'Say why it moves to someone else (5 letters or more).') : null;
      case 'TRANSFER':
        if (!f.departmentCode || (f.departmentCode === this.t()?.departmentCode && !f.categoryCode)) return no('dept', 'Choose another department, or another kind of complaint.');
        return r.length < 5 ? no('remark', 'Say why it belongs there (5 letters or more).') : null;
      case 'HAND_OVER': return this.t()?.handoff?.status !== 'NEEDS_NUMBER' || f.subjectNo.trim() ? null : no('subject', `Enter the ${this.t()?.handoff?.numberName}. Ask the person for it if you do not know it.`);
      case 'SET_TOPIC': return f.subcategoryCode ? null : no('sub', 'Choose one from the list.');
      case 'SET_PRIORITY': return f.isVip && !(f.vipReference || '').trim() ? no('vip', 'Say who referred it, for example the ward councillor.') : null;
      case 'REFER': return f.refer.representativeId ? null : no('rep', 'Choose who sent it. Add them under “Sent by representatives” if they are not listed.');
      case 'PETITION': return f.petition.letterRef ? null : no('letter', 'Add the scanned petition.');
      case 'MERGE': return (f.intoTicketNo || '').trim() ? null : no('into', 'Enter the number of the complaint about the same problem.');
      case 'REJECT': return r.length < 10 ? no('remark', 'Say why the city cannot act on it (10 letters or more). The citizen reads it.') : null;
      case 'NOTE': return r.length < 3 ? no('remark', 'Write the note (3 letters or more).') : null;
      case 'REOPEN': return r.length < 5 ? no('remark', 'Say why it is reopened (5 letters or more).') : null;
      case 'EXTEND': {
        const max = this.access().extension?.maxHours ?? 168;
        if (!(Number(f.hours) > 0) || Number(f.hours) > max) return no('hours', `Ask for between 1 and ${max} hours.`);
        return r.length < 5 ? no('remark', 'Say why more time is needed (5 letters or more).') : null;
      }
      case 'DECIDE': return f.decision === 'REJECT' && r.length < 3 ? no('remark', 'Say why the extra time is not given.') : null;
      case 'AUDIT':
        if (!f.method) return no('method', 'Say how you checked.');
        if (!f.result) return no('result', 'Choose one.');
        return f.result !== 'NO_ANSWER' && r.length < 3 ? no('remark', 'Write what you found (3 letters or more).') : null;
      case 'RATE': return f.level ? null : no('level', this.L('Choose one of the three.', 'మూడింటిలో ఒకటి ఎంచుకోండి.'));
      case 'CITIZEN_REOPEN': return r.length < 5 ? no('remark', this.L('Say what is still wrong (5 letters or more).', 'ఇంకా ఏమి సరిగా లేదో రాయండి (5 అక్షరాలు లేదా ఎక్కువ).')) : null;
      default: return null;
    }
  }

  /** The sub-categories in use under a kind of complaint. */
  subs(categoryCode: string): GrvSubcategory[] {
    return this.access().departments.flatMap((d) => d.categories).find((c) => c.code === categoryCode)?.subcategories ?? [];
  }

  /** Does the chosen action need a photo as proof? */
  asksPhoto(): boolean {
    return this.chosen() === 'RESOLVE' || (this.chosen() === 'START' && !!this.t()?.proof?.needsBefore);
  }

  /** Metres from the complaint's place (or, when it has none, from the photo before the work); null when there is nothing to compare. */
  private offBy(): number | null {
    const t = this.t();
    if (!t || this.f.latitude == null) return null;
    const before = this.chosen() === 'RESOLVE' ? t.evidence.find((e) => e.stage === 'BEFORE' && e.round === t.reopenCount) : undefined;
    const at = t.latitude != null && t.longitude != null ? t : before;
    return at?.latitude != null && at.longitude != null ? metresBetween(this.f.latitude, this.f.longitude, at.latitude, at.longitude) : null;
  }

  private placeProblem(): { field: string; text: string } | null {
    const p = this.t()?.proof;
    if (!p?.onSite) return null;
    if (this.f.latitude == null) return { field: 'place', text: 'Share this device’s location, so the photo shows where it was taken.' };
    const d = this.offBy();
    return d != null && d > p.radiusM
      ? { field: 'place', text: `You are ${this.metres(d)} from the complaint’s place. Go within ${p.radiusM} m of it, or ask the officer to correct the place.` }
      : null;
  }

  /** Under the location button: how far this device is from the complaint's place. */
  placeHint(): string {
    const p = this.t()?.proof;
    if (this.f.latitude == null) return `Needed: within ${p?.radiusM} m of the complaint’s place`;
    const d = this.offBy();
    return d == null ? 'Location added. This complaint has no place on the map to compare it with.' : `${this.metres(d)} from the complaint’s place`;
  }

  metres(m: number): string {
    return m < 1000 ? `${Math.round(m)} m` : `${(m / 1000).toFixed(1)} km`;
  }

  readonly round6 = (v: number) => Math.round(v * 1e6) / 1e6;

  /** "Before the work", and for a complaint that came back, which attempt it was. */
  stageText(e: GrvEvidence): string {
    const text = e.stage === 'BEFORE' ? this.L('Before the work', 'పనికి ముందు') : this.L('After the work', 'పని తర్వాత');
    const latest = this.t()?.evidence[0]?.round ?? 0;
    return latest && e.round < latest ? `${text} (${this.L('earlier attempt', 'మునుపటి ప్రయత్నం')})` : text;
  }

  /** The error to show under one field, once the person has tried to send. */
  err(field: string): string {
    const p = this.f.tried ? this.problem() : null;
    return p && p.field === field ? p.text : '';
  }

  /** The words above the note box for the chosen action. */
  remarkLabel(): string {
    switch (this.chosen()) {
      case 'RATE': return this.L('Anything to add?', 'ఇంకా ఏమైనా?');
      case 'CITIZEN_REOPEN': return this.t()?.status === 'REJECTED' ? this.L('Why should it be taken up?', 'దీన్ని ఎందుకు స్వీకరించాలి?') : this.L('What is still wrong?', 'ఇంకా ఏమి సరిగా లేదు?');
      case 'EXTEND': return 'Why more time is needed';
      case 'RESOLVE': return 'What was done';
      case 'NOTE': return 'Note (staff only)';
      case 'SET_PLACE': return 'Why the place is changed (staff only)';
      case 'REJECT': return 'Why the city cannot act on it';
      case 'AUDIT': return 'What you found';
      case 'ASSIGN': return this.t()?.assignedTo ? 'Why it moves to someone else (staff only)' : 'Note';
      default: return 'Note';
    }
  }

  remarkOptional(): boolean {
    if (this.chosen() === 'ASSIGN') return !this.t()?.assignedTo;
    if (this.chosen() === 'AUDIT') return this.f.result === 'NO_ANSWER';
    return ['HAND_OVER', 'RATE', 'REFER', 'PETITION', 'SET_TOPIC', 'SET_PRIORITY', 'MERGE', 'DECIDE', 'START'].includes(this.chosen());
  }

  async attach(ev: Event): Promise<void> {
    const input = ev.target as HTMLInputElement;
    const file = input.files?.[0];
    if (!file) return;
    this.uploading.set(true);
    try {
      const blob = file.type.startsWith('image/') ? dataUrlToBlob(await compressPhoto(file)) : file;
      this.grv.upload(blob, file.type.startsWith('image/') ? 'photo.jpg' : file.name).subscribe({
        next: (r) => {
          this.f.photoRef = r.ref;
          this.f.photoTakenAt = new Date(file.lastModified).toISOString();
          this.uploading.set(false);
          if (this.t()?.proof?.onSite && this.f.latitude == null) this.locate(); // the photo and the place go together
        },
        error: (e) => {
          this.uploading.set(false);
          input.value = '';
          this.notice.set({ tone: 'error', text: `The photo was not added: ${grvErrorText(e)}` });
        },
      });
    } catch (e: any) {
      this.uploading.set(false);
      this.notice.set({ tone: 'error', text: e?.message || 'The photo could not be read.' });
    }
  }

  async locate(map?: MiniMapComponent): Promise<void> {
    this.locating.set(true);
    try {
      const p = await currentPosition();
      this.f.latitude = p.lat;
      this.f.longitude = p.lng;
      map?.placeDraft(p.lng, p.lat);
    } catch (e: any) {
      this.notice.set({ tone: 'warn', text: e?.message || 'The location could not be read.' });
    } finally {
      this.locating.set(false);
    }
  }

  submit(): void {
    const t = this.t()!;
    const kind = this.chosen() as Kind;
    this.f.tried = true;
    if (this.problem()) return;
    const f = this.f;
    const no = encodeURIComponent(t.ticketNo);
    const remark = (f.remark || '').trim() || null;
    let call;
    switch (kind) {
      case 'EXTEND': call = this.grv.post(`/tickets/${no}/extensions`, { hours: Number(f.hours), reason: remark }); break;
      case 'REFER': call = this.grv.post(`/referrals/tickets/${no}`, referBody(f.refer)); break;
      case 'PETITION': call = this.grv.post(`/petitions/tickets/${no}`, petitionBody(f.petition)); break;
      case 'DECIDE': call = this.grv.post(`/extensions/${this.pendingExtension()!.id}/decide`, { decision: f.decision, remark }); break;
      case 'AUDIT': call = this.grv.post(`/tickets/${no}/audit`, { method: f.method, result: f.result, remark }); break;
      case 'RATE': call = this.grv.post(`/tickets/${no}/feedback`, { level: f.level, comment: remark }); break;
      case 'CITIZEN_REOPEN': call = this.grv.post(`/tickets/${no}/reopen`, { reason: remark }); break;
      default:
        call = this.grv.post(`/tickets/${no}/actions`, {
          action: kind, remark, assignTo: f.assignTo || null, departmentCode: kind === 'TRANSFER' ? f.departmentCode : null,
          categoryCode: kind === 'TRANSFER' ? f.categoryCode || null : null,
          subcategoryCode: kind === 'TRANSFER' || kind === 'SET_TOPIC' ? f.subcategoryCode || null : null, priority: kind === 'SET_PRIORITY' ? f.priority : null,
          isVip: kind === 'SET_PRIORITY' ? f.isVip : null, vipReference: f.isVip ? (f.vipReference || '').trim() || null : null,
          subjectNo: kind === 'HAND_OVER' ? f.subjectNo.trim() || null : null, intoTicketNo: kind === 'MERGE' ? f.intoTicketNo.trim().toUpperCase() : null, photoRef: f.photoRef || null, photoTakenAt: f.photoRef ? f.photoTakenAt : null,
          latitude: f.latitude, longitude: f.longitude,
        });
    }
    this.busy.set(true);
    call.subscribe({
      next: (r: any) => {
        this.busy.set(false);
        this.notice.set({ tone: 'ok', text: this.doneText(kind, r) });
        this.changed.emit();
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
      case 'RESOLVE': return 'Marked fixed. The citizen is told and asked if it really is.';
      case 'START': return r?.message === 'Work started' ? 'Work started. The citizen is told.' : 'Photo added. Mark it fixed when the work is done.';
      case 'SET_PLACE': return 'Place corrected. The photo check now uses it.';
      case 'ASSIGN': return `${r?.message || 'Given'}. They are told by SMS.`;
      case 'TRANSFER': return `${r?.message || 'Sent'}. The new team and the citizen are told; the time limit is now theirs.`;
      case 'EXTEND': return 'More time asked. The grievance cell decides.';
      case 'DECIDE': return r?.status === 'APPROVED' ? `More time given: now due ${whenText(r.slaDueAt)}. The citizen is told.` : 'More time refused.';
      case 'AUDIT': return r?.message ? `${r.message}.` : 'Check recorded.';
      case 'RATE': return this.L('Thank you for telling us. The complaint is closed.', 'చెప్పినందుకు ధన్యవాదాలు. ఫిర్యాదు మూసివేయబడింది.');
      case 'CITIZEN_REOPEN': return this.L('Reopened. It is now with a senior officer, with a new time limit.', 'మళ్లీ తెరవబడింది. కొత్త గడువుతో సీనియర్ అధికారికి వెళ్లింది.');
      case 'PETITION': return `Petition ${r.petition.petitionNo} registered.${r.petition.day ? ` To be heard on ${hearingText(r.petition)}. They are told by SMS.` : ''}`;
      default: return r?.message ? `${r.message}.` : 'Saved.';
    }
  }

  openLetter(ref: string): void {
    downloadStored(this.grv, ref, `letter-${this.ticketNo()}`, (text) => this.notice.set({ tone: 'error', text }));
  }

  close(): void {
    if (!this.busy()) this.closed.emit();
  }
}
