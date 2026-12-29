import { Component, OnInit, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { TrlAccess, TrlSocialAudit, TrlTvcDecision, TrlTvcMakeup, TrlTvcMeeting, TrlTvcMember, TrlVendCharter, TrlVendingSummary, TrlZone } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { dateText, plural } from '../../../../shared/format/pj-format';
import { Ask, AskDialogComponent, RegisterSpec, WorkRegisterComponent, fact } from '../../../../shared/register';
import { PjPage } from '../../../../shared/ui';
import { ROLE, auditAsk, charterAsk, dayFrom, endMemberAsk, findingAsk, heldAsk, meetingAsk, memberAsk } from '../../trl-steps';

/**
 * The Town Vending Committee (TRL-FR-020): its meetings with who came, the minutes and each decision with its reason; the yearly
 * social audits and what was done about each finding; who sits on it and whether vendors and women hold the seats the scheme
 * asks for; and the charter of what the city promises vendors.
 */
@Component({
  selector: 'app-trl-vend-committee',
  standalone: true,
  imports: [AskDialogComponent, IconComponent, WorkRegisterComponent],
  template: `
    @if (said()) { <p class="trl-done" role="status">{{ said() }}</p> }
    <div class="trl-ren">
      <div class="trl-record-main">
        <section aria-labelledby="trl-meet-h">
          <h2 id="trl-meet-h" class="trl-h trl-over">Meetings</h2>
          <ng-template #meeting let-m>
            <h3 class="trl-h3">What it is about</h3>
            <ol class="trl-steps">@for (a of m.agenda; track $index) { <li>{{ a }}</li> }</ol>
            @if (m.minutes) { <h3 class="trl-h3">Minutes</h3><p class="trl-lines">{{ m.minutes }}</p> }
            @if (m.decisions.length) {
              <h3 class="trl-h3">Decided</h3>
              <ol class="trl-timeline">@for (d of m.decisions; track d.refNo) { <li><time class="pj-mono">{{ d.refNo }}</time>{{ d.text }}<span class="trl-sub">Why: {{ d.reason }}</span></li> }</ol>
            }
          </ng-template>
          <pj-work-register #meetings [spec]="meetingSpec()" [api]="trl.forms" [more]="meeting" (saved)="refresh()" />
        </section>
        <section aria-labelledby="trl-audit-h">
          <h2 id="trl-audit-h" class="trl-h trl-over">Social audits</h2>
          <ng-template #audit let-a>
            <h3 class="trl-h3">What was found</h3>
            <ol class="trl-steps">
              @for (f of a.findings; track $index) { <li>{{ f.text }}<span class="trl-sub">{{ f.doneOn ? 'Put right on ' + date(f.doneOn) + ': ' + f.action : 'Nothing done yet' }}</span></li> }
              @empty { <li>Nothing was found wrong.</li> }
            </ol>
          </ng-template>
          <pj-work-register [spec]="auditSpec()" [api]="trl.forms" [more]="audit" (saved)="changed.emit()" />
        </section>
      </div>

      <aside class="trl-record-side">
        <section class="trl-card trl-next" aria-labelledby="trl-tvc-h">
          <div class="trl-card-head"><h2 id="trl-tvc-h" class="trl-h">Members</h2>
            @if (makeup()?.canManage) { <button type="button" class="pj-btn pj-btn-secondary" (click)="ask(member())">Add a member</button> }</div>
          @if (makeup(); as k) {
            <p class="trl-note">{{ plural(k.members, 'member') }}. Vendors hold {{ k.vendorShare }}% of the seats, and women {{ k.vendorWomen }}% of those. {{ k.quorum }} must come for the committee to decide.</p>
            @for (p of k.problems; track p) { <p class="trl-problem">{{ p }}</p> }
          }
          <details class="trl-fold"><summary>See the {{ plural(members().length, 'member') }}</summary>
          <ul class="trl-told">
            @for (m of members(); track m.id) {
              <li><div><b>{{ m.name }}</b><span class="trl-sub">{{ role[m.role] }}{{ m.termTo ? ', to ' + date(m.termTo) : '' }}</span></div>
                @if (makeup()?.canManage) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="ask(end(m))">End term<span class="pj-sr-only"> of {{ m.name }}</span></button> }</li>
            }
          </ul></details>
          @if (summary().committee.nextAudit) { <p class="trl-note">Next social audit due {{ date(summary().committee.nextAudit) }}.</p> }
        </section>

        <section class="trl-card" aria-labelledby="trl-charter-h">
          <div class="trl-card-head"><h2 id="trl-charter-h" class="trl-h">Charter for vendors</h2>
            @if (canCharter()) { <button type="button" class="pj-btn pj-btn-secondary" (click)="ask(newCharter(charter()))">{{ charter() ? 'Change' : 'Write it' }}<span class="pj-sr-only"> the charter</span></button> }</div>
          @if (charter(); as c) {
            <ul class="trl-promises">@for (i of c.items; track $index) { <li><span>{{ i.promise }}</span>@if (i.days != null) { <b>{{ i.days ? plural(i.days, 'day') : 'Same day' }}</b> }</li> }</ul>
            <p class="trl-note">Published {{ date(c.publishedOn) }}. <a class="pj-link" [href]="publicUrl()" target="_blank" rel="noopener">See the public page <app-icon name="ri-external-link-line" [size]="16"></app-icon></a></p>
          } @else { <p class="trl-muted">Not written yet. It tells vendors what the city does for them, and how soon.</p> }
        </section>

        <section class="trl-card" aria-labelledby="trl-tvcd-h">
          <h2 id="trl-tvcd-h" class="trl-h">What the committee decided</h2>
          <ol class="trl-timeline">
            @for (d of decisions(); track d.refNo) {
              <li [class.warn]="d.kind === 'ZONE' || d.kind === 'RELOCATION'"><time [attr.datetime]="d.on">{{ date(d.on) }}</time>{{ d.text }}@if (d.reason) { <span class="trl-sub">Why: {{ d.reason }}</span> }</li>
            } @empty { <li>No decisions recorded yet.</li> }
          </ol>
        </section>
      </aside>
    </div>
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="trl.forms" (closed)="answered($event)" /> }
  `,
})
export class TrlVendCommitteeComponent implements OnInit {
  readonly access = input.required<TrlAccess>();
  readonly summary = input.required<TrlVendingSummary>();
  readonly changed = output<void>();
  readonly trl = inject(TrlService);
  private meetings = viewChild.required<WorkRegisterComponent>('meetings');
  readonly members = signal<TrlTvcMember[]>([]);
  readonly makeup = signal<TrlTvcMakeup | null>(null);
  readonly charter = signal<TrlVendCharter | null>(null);
  readonly canCharter = signal(false);
  readonly decisions = signal<TrlTvcDecision[]>([]);
  readonly zones = signal<TrlZone[]>([]);
  readonly asking = signal<Ask | null>(null);
  readonly said = signal('');
  readonly date = dateText;
  readonly plural = plural;
  readonly role = ROLE;
  readonly member = memberAsk;
  readonly end = endMemberAsk;
  readonly newCharter = charterAsk;
  readonly publicUrl = computed(() => `/public/vending-charter?tenant=${encodeURIComponent(this.access().tenantId)}`);
  private readonly manages = computed(() => this.access().permissions.includes('vending.manage'));

  readonly meetingSpec = computed<RegisterSpec<TrlTvcMeeting>>(() => ({
    path: '/vending/meetings', label: 'Committee meetings', one: 'meeting', many: 'meetings', placeholder: 'Number, place, subject or minutes', icon: 'ri-team-line',
    emptyHeading: 'No meeting yet', emptyText: 'Plan the first meeting of the committee.', id: (m) => m.meetingNo, title: (m) => `Meeting ${m.meetingNo}`,
    tag: (m) => (m.status === 'HELD' ? { tone: 'done', text: 'Held' } : m.on < dayFrom(0) ? { tone: 'problem', text: 'To record' } : { tone: 'pending', text: 'Planned' }),
    columns: [{ head: 'Day', text: (m) => dateText(m.on), note: (m) => m.meetingNo }, { head: 'About', text: (m) => m.agenda.join('; '), note: (m) => m.place, from: 'md' },
      { head: 'Decisions', num: true, text: (m) => (m.status === 'HELD' ? String(m.decisions.length) : '') }],
    facts: (m) => [...fact('Day', dateText(m.on)), ...fact('Place', m.place), ...fact('Who came', m.status === 'HELD' ? `${m.present.length} of ${m.membersThen}: ${m.present.join(', ')}` : '')],
    actions: (m) => (this.manages() && this.makeup() && m.status === 'PLANNED' && m.on <= dayFrom(0) ? [{ text: 'Record the meeting', ask: () => heldAsk(m, this.members(), this.makeup()!, this.zones()) }] : []),
    add: this.manages() ? [{ text: 'Plan a meeting', ask: meetingAsk }] : [],
  }));

  readonly auditSpec = computed<RegisterSpec<TrlSocialAudit>>(() => ({
    path: '/vending/social-audits', label: 'Social audits', one: 'audit', many: 'audits', placeholder: 'Number, who held it or a finding', icon: 'ri-search-eye-line',
    emptyHeading: 'No social audit yet', emptyText: 'The scheme asks for one every year.', id: (a) => a.auditNo, title: (a) => `Social audit ${a.auditNo}`,
    tag: (a) => (a.open ? { tone: 'pending', text: `${a.open} to put right` } : { tone: 'done', text: 'All put right' }),
    columns: [{ head: 'Day', text: (a) => dateText(a.on), note: (a) => a.auditNo }, { head: 'Held by', text: (a) => a.auditor, from: 'md' }, { head: 'Vendors heard', num: true, text: (a) => a.vendorsHeard.toLocaleString('en-IN') }],
    facts: (a) => [...fact('Day', dateText(a.on)), ...fact('Held by', a.auditor), ...fact('Vendors heard', a.vendorsHeard)],
    actions: (a) => (this.manages() && a.open ? [{ text: 'Record what was done', ask: () => findingAsk(a) }] : []),
    add: this.manages() ? [{ text: 'Record an audit', ask: auditAsk }] : [],
  }));

  ngOnInit(): void {
    this.refresh(false);
    this.trl.get<PjPage<TrlZone>>('/vending/zones', { limit: 100 }).subscribe({ next: (p) => this.zones.set(p.items) });
    this.trl.get<{ charter: TrlVendCharter | null; canManage: boolean }>('/vending/charter').subscribe({ next: (c) => { this.charter.set(c.charter); this.canCharter.set(c.canManage); } });
  }

  refresh(tell = true): void {
    this.trl.get<PjPage<TrlTvcMember>>('/vending/members', { limit: 100 }).subscribe({ next: (p) => this.members.set(p.items) });
    this.trl.get<TrlTvcMakeup>('/vending/committee').subscribe({ next: (k) => this.makeup.set(k) });
    this.trl.get<PjPage<TrlTvcDecision>>('/vending/decisions', { limit: 6 }).subscribe({ next: (p) => this.decisions.set(p.items) });
    if (tell) this.changed.emit();
  }

  ask(a: Ask): void {
    this.said.set('');
    this.asking.set(a);
  }

  answered(r: { text: string; answer: any } | null): void {
    this.asking.set(null);
    if (!r) return;
    this.said.set(r.text);
    if (r.answer?.charter) this.charter.set(r.answer.charter);
    else this.refresh();
  }
}
