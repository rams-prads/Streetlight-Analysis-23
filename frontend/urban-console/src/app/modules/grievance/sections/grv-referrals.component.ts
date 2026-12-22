import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { Page } from '../../../core/models/ptx.model';
import { GrvAccess, GrvReferredTicket, GrvRepresentative, GrvSentLetter, GrvStatusLetter } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../property-tax/shared/ptx-register';
import { dayText, dueText, grvTag, plural } from '../grv-utils';
import { OFFICES, SENT_BY } from '../referral-utils';
import { GrvRepresentativeEditComponent } from '../parts/grv-representative-edit.component';
import { GrvStatusLetterComponent } from '../parts/grv-status-letter.component';
import { GrvTicketDrawerComponent } from '../parts/grv-ticket-drawer.component';

type Tab = 'sent' | 'people' | 'letters';

/** Complaints sent by public representatives (SRS GRV-FR-008): the complaints, who sent them, and the status letters back. */
@Component({
  selector: 'app-grv-referrals',
  standalone: true,
  imports: [...PJ_UI, IconComponent, PtxOutcomeComponent, GrvRepresentativeEditComponent, GrvStatusLetterComponent, GrvTicketDrawerComponent],
  templateUrl: './grv-referrals.component.html',
})
export class GrvReferralsComponent implements OnInit {
  @Input() access!: GrvAccess;
  /** "due": straight to the representatives a letter is due to. */
  @Input() part = '';
  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly dayText = dayText;
  readonly plural = plural;
  readonly offices = OFFICES;
  readonly sentBy = SENT_BY;
  readonly tag = (t: GrvReferredTicket) => grvTag(t, this.i18n.lang());
  readonly due = (t: GrvReferredTicket) => dueText(t, this.i18n.lang());
  readonly tab = signal<Tab>('sent');
  readonly notice = signal<PtxOutcome | null>(null);
  readonly opened = signal('');
  readonly adding = signal(false);
  readonly editing = signal(false);
  /** The letter on screen: to a representative, or one already sent. */
  readonly letter = signal<{ rep?: string; no?: string } | null>(null);
  readonly states = [{ value: 'open', label: 'Still open' }, { value: 'late', label: 'Past the time limit' }, { value: 'done', label: 'Finished' }];
  private names = new Map<string, string>();

  private readonly officeName = (v: string) => OFFICES.find((o) => o.code === v)?.text || v;
  readonly sent = new PtxRegister<GrvReferredTicket>((q) => this.grv.get<Page<GrvReferredTicket>>('/referrals', q), { state: '', office: '', representativeId: '' }, {
    state: (v) => this.states.find((s) => s.value === v)?.label || v, office: this.officeName, representativeId: (v) => this.names.get(v) || 'One representative',
  });
  readonly people = new PtxRegister<GrvRepresentative>((q) => this.grv.get<Page<GrvRepresentative>>('/referrals/representatives', q), { office: '', letterDue: '' }, {
    office: this.officeName, letterDue: () => 'Letter due',
  });
  readonly letters = new PtxRegister<GrvSentLetter>((q) => this.grv.get<Page<GrvSentLetter>>('/referrals/letters', q), {});

  readonly facts = computed<PjSummaryRow[]>(() => {
    const p = this.people.panelRow();
    if (!p) return [];
    return [
      { label: 'Office', value: `${p.officeText}${p.area ? `, ${p.area}` : ''}` },
      { label: 'Complaints they sent', value: p.all ? `${p.open} open${p.late ? ` (${p.late} late)` : ''}, ${p.all} in all` : 'None so far' },
      { label: 'Last status letter', value: p.lastLetterAt ? dayText(p.lastLetterAt) : 'None sent yet' },
      ...(p.letterDueAt ? [{ label: 'Next one due', value: dayText(p.letterDueAt) }] : []),
      { label: 'Address for letters', value: p.address || '–' },
      { label: 'Contact', value: [p.mobile, p.email].filter(Boolean).join(', ') || '–' },
    ];
  });

  ngOnInit(): void {
    this.show(this.part === 'due' ? 'people' : 'sent', this.part === 'due');
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  show(tab: Tab, onlyDue = false): void {
    this.tab.set(tab);
    this.letter.set(null);
    if (tab === 'people' && onlyDue) this.people.setFilter('letterDue', 'true');
    else (tab === 'sent' ? this.sent : tab === 'people' ? this.people : this.letters).load();
  }

  open(p: GrvRepresentative): void {
    this.editing.set(false);
    this.people.open(p);
  }

  theirs(p: GrvRepresentative): void {
    this.names.set(p.id, p.name);
    this.people.closePanel();
    this.tab.set('sent');
    this.sent.setFilter('representativeId', p.id);
  }

  write(p: GrvRepresentative): void {
    this.people.closePanel();
    this.letter.set({ rep: p.id });
  }

  saved(p: GrvRepresentative, isNew: boolean): void {
    this.adding.set(false);
    this.editing.set(false);
    this.people.closePanel();
    this.notice.set({ tone: 'ok', text: isNew ? `${p.title} added. They can now be chosen when a complaint is logged.` : `${p.name}: saved.` });
    this.people.load();
  }

  issued(l: GrvStatusLetter): void {
    this.notice.set({ tone: 'ok', text: `${l.letterNo} issued to ${l.to.name}. Print it from here.` });
  }

  closeLetter(): void {
    this.letter.set(null);
    this.show(this.tab());
  }
}
