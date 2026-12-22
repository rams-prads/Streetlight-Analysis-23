import { Component, Input, OnInit, computed, inject, output, signal, viewChild } from '@angular/core';
import { Page } from '../../../core/models/ptx.model';
import { GrvAccess, GrvTicket } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { ItemListComponent, PjItem, PjService, ServiceTilesComponent } from '../../../shared/citizen/citizen-ui.components';
import { PJ_UI } from '../../../shared/ui';
import { dayText, dueText, grvTag, isOpen, plural, whenText } from '../grv-utils';
import { GrvReportFormComponent } from '../parts/grv-report-form.component';
import { GrvTicketDrawerComponent } from '../parts/grv-ticket-drawer.component';
import { GrvHelpComponent } from './grv-help.component';
import { GrvHaveSayComponent } from './grv-have-say.component';
import { GrvMyThingsComponent } from './grv-my-things.component';
import { RtiApplyComponent } from './rti-apply.component';
import { RtiCitizenComponent } from './rti-citizen.component';
import { RtiDisclosuresComponent } from './rti-disclosures.component';

/**
 * The citizen's side of grievances (GRV-G01, G14, G17), in the PUROJAS citizen layout (spec 7.3): the greeting with one
 * sentence on where their complaints stand, what needs them (a fixed complaint to confirm), their open and past complaints, and
 * a plain form to report a new problem. Each complaint opens with its story, step by step, and the confirm and reopen actions.
 */
@Component({
  selector: 'app-grv-citizen',
  standalone: true,
  imports: [
    ...PJ_UI, ItemListComponent, ServiceTilesComponent, GrvReportFormComponent, GrvTicketDrawerComponent, GrvMyThingsComponent, GrvHelpComponent, GrvHaveSayComponent, RtiApplyComponent, RtiCitizenComponent,
    RtiDisclosuresComponent,
  ],
  template: `
    @if (part === 'rti') {
      <app-rti-citizen [access]="access" (navigate)="navigate.emit($event)" />
    } @else if (part === 'rti-apply') {
      <app-rti-apply [access]="access" (navigate)="navigate.emit($event)" />
    } @else if (part === 'disclosures') {
      <app-rti-disclosures [access]="access" />
    } @else if (part === 'status') {
      <app-grv-my-things [access]="access" (navigate)="navigate.emit($event)" />
    } @else if (part === 'help') {
      <app-grv-help (navigate)="navigate.emit($event)" />
    } @else if (part === 'say') {
      <app-grv-have-say [access]="access" />
    } @else {
    <div class="pj-citizen">
      @if (part === 'report') {
        @if (filed(); as t) {
          <pj-confirmation [heading]="L('Your complaint is registered', 'మీ ఫిర్యాదు నమోదైంది')" [refLabel]="L('Your complaint number', 'మీ ఫిర్యాదు సంఖ్య')" [reference]="t.ticketNo">
            <p>{{ L('It has gone to', 'ఇది వెళ్లింది:') }} <b>{{ i18n.L(t.departmentEn, t.departmentTe) }}</b>.
              {{ L('It is to be fixed by', 'పరిష్కార గడువు') }} <b>{{ whenText(t.slaDueAt) }}</b>.</p>
            <p>{{ L('We will tell you by SMS at each step. When it is fixed, tell us if it really is. If not, you can reopen it within', 'ప్రతి దశలో SMS ద్వారా తెలియజేస్తాం. పరిష్కారమైందో లేదో చెప్పండి. కాకపోతే') }} {{ access.reopenDays }} {{ L('days.', 'రోజుల్లో మళ్లీ తెరవవచ్చు.') }}</p>
            <div class="pj-btn-row">
              <button type="button" class="pj-btn pj-btn-main" (click)="navigate.emit('citizen/mine')">{{ L('See my complaints', 'నా ఫిర్యాదులు చూడండి') }}</button>
              <button type="button" class="pj-btn pj-btn-secondary" (click)="another()">{{ L('Report another problem', 'మరో సమస్య తెలియజేయండి') }}</button>
            </div>
          </pj-confirmation>
        } @else {
          <div>
            <button type="button" class="pj-link pj-citizen-back" (click)="navigate.emit('citizen/mine')">{{ L('Back to my complaints', 'నా ఫిర్యాదులకు తిరిగి') }}</button>
            <h1 class="pj-citizen-title">{{ L('Report a problem', 'సమస్య తెలియజేయండి') }}</h1>
            <p class="pj-citizen-lead">{{ L('It goes straight to the team that fixes it. Takes about two minutes.', 'ఇది నేరుగా పరిష్కరించే బృందానికి వెళ్తుంది. సుమారు రెండు నిమిషాలు.') }}</p>
          </div>
          <app-grv-report-form [access]="access" (filed)="filed.set($event)" />
        }
      } @else {
        <div>
          <h1 class="pj-citizen-title">{{ greeting }}</h1>
          <p class="pj-citizen-lead">{{ answer() }}</p>
        </div>

        @if (failed()) {
          <pj-error-state [heading]="L('We could not load your complaints', 'మీ ఫిర్యాదులు లోడ్ కాలేదు')" (retry)="load()" />
        } @else if (!rows()) {
          <div class="ptx-home-panel" aria-hidden="true"><pj-skeleton width="50%" /><pj-skeleton width="70%" /></div>
        } @else {
          @if (toRate().length) {
            <section class="pj-citizen-section">
              <h2>{{ L('Needs you', 'మీ కోసం') }}</h2>
              <pj-item-list [items]="toRate()" (open)="opened.set($event.id)" />
            </section>
          }
          <section class="pj-citizen-section">
            <h2>{{ L('What would you like to do?', 'మీరు ఏమి చేయాలనుకుంటున్నారు?') }}</h2>
            <pj-service-tiles [services]="services()" (open)="navigate.emit($event.id)" />
          </section>
          <div class="pj-cols even">
            <section class="pj-citizen-section">
              <h2>{{ L('Open complaints', 'తెరిచిన ఫిర్యాదులు') }}</h2>
              @if (openItems().length) { <pj-item-list [items]="openItems()" (open)="opened.set($event.id)" /> }
              @else { <p class="pj-citizen-note">{{ L('You have no open complaints.', 'మీకు తెరిచిన ఫిర్యాదులు లేవు.') }}</p> }
            </section>
            <section class="pj-citizen-section">
              <h2>{{ L('Past complaints', 'పాత ఫిర్యాదులు') }}</h2>
              @if (pastItems().length) { <pj-item-list [items]="pastItems()" (open)="opened.set($event.id)" /> }
              @else { <p class="pj-citizen-note">{{ L('Complaints that are fixed or closed appear here.', 'పరిష్కారమైన లేదా మూసివేసిన ఫిర్యాదులు ఇక్కడ కనిపిస్తాయి.') }}</p> }
            </section>
          </div>
        }
      }
    </div>
    }
    @if (opened()) { <app-grv-ticket-drawer [ticketNo]="opened()" [access]="access" (closed)="opened.set('')" (changed)="load()" /> }
  `,
})
export class GrvCitizenComponent implements OnInit {
  @Input() access!: GrvAccess;
  @Input() part = 'mine';
  @Input() greeting = '';
  readonly navigate = output<string>();
  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly L = (en: string, te?: string) => this.i18n.L(en, te);
  readonly whenText = whenText;

  readonly rows = signal<GrvTicket[] | null>(null);
  readonly failed = signal(false);
  readonly opened = signal('');
  readonly filed = signal<GrvTicket | null>(null);
  private form = viewChild(GrvReportFormComponent);

  private item(t: GrvTicket, rate = false): PjItem {
    const tag = grvTag(t, this.i18n.lang());
    return {
      id: t.ticketNo, title: this.i18n.L(t.categoryEn, t.categoryTe),
      sub: `${t.ticketNo} · ${this.L('reported', 'తెలిపారు')} ${dayText(t.createdAt)}${t.address ? ` · ${t.address}` : ''}`,
      value: rate ? this.L('Is it fixed?', 'పరిష్కారమైందా?') : dueText(t, this.i18n.lang()),
      tag: tag.text, tone: rate ? 'info' : tag.tone,
    };
  }

  readonly toRate = computed(() => (this.rows() ?? []).filter((t) => t.canRate).map((t) => this.item(t, true)));
  readonly openItems = computed(() => (this.rows() ?? []).filter((t) => isOpen(t)).map((t) => this.item(t)));
  readonly pastItems = computed(() => (this.rows() ?? []).filter((t) => !isOpen(t) && !t.canRate).map((t) => this.item(t)));
  readonly services = computed<PjService[]>(() => [
    { id: 'citizen/report', title: this.L('Report a problem', 'సమస్య తెలియజేయండి'), sub: this.L('Roads, water, garbage, lights and more', 'రోడ్లు, నీరు, చెత్త, లైట్లు మొదలైనవి'), icon: 'ri-add-circle-line' },
    { id: 'citizen/rti', title: this.L('Right to Information', 'సమాచార హక్కు'), sub: this.L('Ask for records the corporation holds', 'కార్పొరేషన్ రికార్డులు అడగండి'), icon: 'ri-file-search-line' },
  ]);

  readonly answer = computed(() => {
    const rows = this.rows();
    if (!rows) return '';
    const open = rows.filter((t) => isOpen(t)).length;
    const rate = rows.filter((t) => t.canRate).length;
    if (rate) return this.L(`${plural(rate, 'complaint')} marked fixed: tell us if it really is.`, `${rate} ఫిర్యాదులు పరిష్కరించారు: నిజంగా పరిష్కారమైందో చెప్పండి.`);
    if (open) return this.L(`${plural(open, 'complaint')} being worked on.`, `${open} ఫిర్యాదులు పనిలో ఉన్నాయి.`);
    return this.L('You have no open complaints. Seen a problem? Tell us.', 'మీకు తెరిచిన ఫిర్యాదులు లేవు. సమస్య కనిపించిందా? మాకు చెప్పండి.');
  });

  ngOnInit(): void {
    if (this.part === 'mine') this.load();
  }

  load(): void {
    this.failed.set(false);
    this.grv.get<Page<GrvTicket>>('/tickets', { limit: 100 }).subscribe({
      next: (p) => this.rows.set(p.items),
      error: () => this.failed.set(true),
    });
  }

  another(): void {
    this.filed.set(null);
    this.form()?.reset();
  }
}
