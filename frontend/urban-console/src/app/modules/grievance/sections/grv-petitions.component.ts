import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { Page } from '../../../core/models/ptx.model';
import { GrvAccess, GrvGrievanceDay, GrvPetitionTicket } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { FrameContextService } from '../../../shared/frame/frame-context.service';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../property-tax/shared/ptx-register';
import { printArea } from '../../property-tax/ptx-utils';
import { dayText, plural, whenText } from '../grv-utils';
import { clockText, hearingText, petitionTag } from '../petition-utils';
import { GrvDayEditComponent } from '../parts/grv-day-edit.component';
import { GrvPetitionWorkComponent, PetitionStep, STEP_TEXT } from '../parts/grv-petition-work.component';
import { downloadStored } from '../parts/grv-scan-file.component';
import { GrvTicketDrawerComponent } from '../parts/grv-ticket-drawer.component';

/** Lists the home page opens. */
const STARTING: { [part: string]: string } = { reports: 'report_due', review: 'to_review', hearings: 'to_hear' };

/** Written petitions and grievance days (SRS GRV-FR-003): who is to be heard when, what was said, and the action-taken reports. */
@Component({
  selector: 'app-grv-petitions',
  standalone: true,
  imports: [...PJ_UI, IconComponent, PtxOutcomeComponent, GrvDayEditComponent, GrvPetitionWorkComponent, GrvTicketDrawerComponent],
  templateUrl: './grv-petitions.component.html',
})
export class GrvPetitionsComponent implements OnInit {
  @Input() access!: GrvAccess;
  @Input() part = '';
  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly ctx = inject(FrameContextService);
  readonly dayText = dayText;
  readonly whenText = whenText;
  readonly clockText = clockText;
  readonly hearingText = hearingText;
  readonly plural = plural;
  readonly tag = petitionTag;
  readonly stepText = STEP_TEXT;
  readonly today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  readonly tab = signal<'petitions' | 'days'>('petitions');
  readonly notice = signal<PtxOutcome | null>(null);
  readonly opened = signal('');
  readonly step = signal<PetitionStep | ''>('');
  /** A day being added, changed or cancelled. */
  readonly dayForm = signal<'' | 'add' | 'edit' | 'cancel'>('');
  /** The day whose hearing list is on screen. */
  readonly hearingDay = signal<GrvGrievanceDay | null>(null);
  readonly hearingList = signal<GrvPetitionTicket[] | null>(null);
  readonly hearingFailed = signal(false);
  readonly views = [
    { value: 'unscheduled', label: 'Waiting for a turn' }, { value: 'to_hear', label: 'To be heard' }, { value: 'report_due', label: 'Report asked for' },
    { value: 'to_review', label: 'Report to review' }, { value: 'accepted', label: 'Report accepted' },
  ];

  readonly list = new PtxRegister<GrvPetitionTicket>((q) => this.grv.get<Page<GrvPetitionTicket>>('/petitions', q), { view: '' }, { view: (v) => this.views.find((o) => o.value === v)?.label || v });
  readonly days = new PtxRegister<GrvGrievanceDay>((q) => this.grv.get<Page<GrvGrievanceDay>>('/petitions/days', q), { when: 'coming' }, { when: (v) => (v === 'coming' ? 'Still to come' : 'Already held') });

  readonly facts = computed<PjSummaryRow[]>(() => {
    const t = this.list.panelRow();
    if (!t) return [];
    const p = t.petition;
    return [
      { label: 'Petition', value: p.petitionNo, mono: true },
      { label: 'Complaint', value: `${this.i18n.L(t.categoryEn, t.categoryTe)} (${t.ticketNo})` },
      { label: 'From', value: t.complainantName || 'Name not given' },
      { label: 'What it says', value: t.description },
      { label: 'With', value: t.assignedToName || 'Not yet given to anyone' },
      { label: 'Hearing', value: hearingText(p) },
      ...(p.hearing ? [{ label: p.hearing === 'HEARD' ? 'Heard by' : 'Marked absent by', value: `${p.heardByName}, ${whenText(p.heardAt)}` }] : []),
      ...(p.direction ? [{ label: 'To be done', value: p.direction }] : []),
      ...(p.reportDue && p.reportStatus !== 'ACCEPTED' ? [{ label: 'Report due', value: `${dayText(p.reportDue)}${p.reportLate ? ' (late)' : ''}` }] : []),
    ];
  });

  /** What this person can do to the open petition, the next thing first. */
  readonly steps = computed<PetitionStep[]>(() => {
    const can = this.list.panelRow()?.petition.can;
    return can ? (['review', 'report', 'hear', 'schedule', 'ask'] as PetitionStep[]).filter((s) => can[s]) : [];
  });

  readonly panelTitle = computed(() => {
    const s = this.step();
    return s ? STEP_TEXT[s] : this.list.panelRow()?.complainantName || 'Petition';
  });

  ngOnInit(): void {
    const view = STARTING[this.part];
    if (view) this.list.setFilter('view', view);
    else this.list.load();
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  show(tab: 'petitions' | 'days'): void {
    this.tab.set(tab);
    this.hearingDay.set(null);
    (tab === 'days' ? this.days : this.list).load();
  }

  open(t: GrvPetitionTicket): void {
    this.step.set('');
    this.list.open(t);
  }

  letter(ref: string, name: string): void {
    downloadStored(this.grv, ref, name, (text) => this.notice.set({ tone: 'error', text }));
  }

  worked(t: GrvPetitionTicket): void {
    const did: { [k: string]: string } = {
      schedule: `${t.petition.petitionNo}: to be heard on ${hearingText(t.petition)}. They are told by SMS.`, hear: `${t.petition.petitionNo}: hearing recorded.`,
      ask: `${t.petition.petitionNo}: report asked for by ${dayText(t.petition.reportDue)}.`, report: `${t.petition.petitionNo}: report sent for review.`,
      review: t.petition.reportStatus === 'ACCEPTED' ? `${t.petition.petitionNo}: report accepted. The petitioner is told.` : `${t.petition.petitionNo}: report sent back.`,
    };
    this.notice.set({ tone: 'ok', text: did[this.step()] });
    this.step.set('');
    this.list.closePanel();
    if (this.hearingDay()) this.openHearing(this.hearingDay()!);
    else this.list.load();
  }

  openDay(d: GrvGrievanceDay): void {
    this.dayForm.set('');
    this.days.open(d);
  }

  daySaved(d: GrvGrievanceDay): void {
    const was = this.dayForm();
    this.dayForm.set('');
    this.days.closePanel();
    this.notice.set({ tone: 'ok', text: was === 'cancel' ? `The grievance day on ${dayText(d.heldOn)} is cancelled.` : was === 'add' ? `Grievance day added for ${dayText(d.heldOn)}. Turns can be given from now.` : `Grievance day on ${dayText(d.heldOn)}: saved.` });
    this.days.load();
  }

  openHearing(d: GrvGrievanceDay): void {
    this.days.closePanel();
    this.hearingDay.set(d);
    this.hearingList.set(null);
    this.hearingFailed.set(false);
    this.grv.get<Page<GrvPetitionTicket>>('/petitions', { dayId: d.id, limit: 100 }).subscribe({ next: (p) => this.hearingList.set(p.items), error: () => this.hearingFailed.set(true) });
  }

  closeHearing(): void {
    this.hearingDay.set(null);
    this.days.load();
  }

  print(): void {
    printArea();
  }
}
