import { Component, Input, OnInit, computed, inject, output, signal } from '@angular/core';
import { Page } from '../../../core/models/ptx.model';
import { GrvAccess, RtiApplication } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { ItemListComponent, PjItem, PjService, ServiceTilesComponent } from '../../../shared/citizen/citizen-ui.components';
import { PJ_UI } from '../../../shared/ui';
import { dayText, plural } from '../grv-utils';
import { rtiDueText, rtiTag, rupees } from '../rti-utils';
import { RtiDrawerComponent } from '../parts/rti-drawer.component';

/**
 * The citizen's RTI applications (GRV-G20..G24), in the PUROJAS citizen layout: what needs them (a fee to pay, a reply they can
 * appeal), the ways in, and their open and answered applications. Each opens with its reply, documents and appeals.
 */
@Component({
  selector: 'app-rti-citizen',
  standalone: true,
  imports: [...PJ_UI, ItemListComponent, ServiceTilesComponent, RtiDrawerComponent],
  template: `
    <div class="pj-citizen">
      <div>
        <h1 class="pj-citizen-title">{{ L('My RTI applications', 'నా RTI దరఖాస్తులు') }}</h1>
        <p class="pj-citizen-lead">{{ answer() }}</p>
      </div>
      @if (failed()) {
        <pj-error-state [heading]="L('We could not load your applications', 'మీ దరఖాస్తులు లోడ్ కాలేదు')" (retry)="load()" />
      } @else if (!rows()) {
        <div class="ptx-home-panel" aria-hidden="true"><pj-skeleton width="50%" /><pj-skeleton width="70%" /></div>
      } @else {
        @if (needs().length) {
          <section class="pj-citizen-section">
            <h2>{{ L('Needs you', 'మీ కోసం') }}</h2>
            <pj-item-list [items]="needs()" (open)="opened.set($event.id)" />
          </section>
        }
        <section class="pj-citizen-section">
          <h2>{{ L('What would you like to do?', 'మీరు ఏమి చేయాలనుకుంటున్నారు?') }}</h2>
          <pj-service-tiles [services]="services()" (open)="navigate.emit($event.id)" />
        </section>
        <div class="pj-cols even">
          <section class="pj-citizen-section">
            <h2>{{ L('Waiting for a reply', 'సమాధానం కోసం') }}</h2>
            @if (waiting().length) { <pj-item-list [items]="waiting()" (open)="opened.set($event.id)" /> }
            @else { <p class="pj-citizen-note">{{ L('Nothing waiting.', 'ఏదీ లేదు.') }}</p> }
          </section>
          <section class="pj-citizen-section">
            <h2>{{ L('Answered', 'సమాధానం వచ్చినవి') }}</h2>
            @if (answered().length) { <pj-item-list [items]="answered()" (open)="opened.set($event.id)" /> }
            @else { <p class="pj-citizen-note">{{ L('Answered applications appear here, with their documents.', 'సమాధానం వచ్చిన దరఖాస్తులు పత్రాలతో ఇక్కడ కనిపిస్తాయి.') }}</p> }
          </section>
        </div>
      }
    </div>
    @if (opened()) { <app-rti-drawer [rtiNo]="opened()" [access]="access" (closed)="opened.set('')" (changed)="load()" /> }
  `,
})
export class RtiCitizenComponent implements OnInit {
  @Input() access!: GrvAccess;
  readonly navigate = output<string>();
  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly L = (en: string, te?: string) => this.i18n.L(en, te);
  readonly rows = signal<RtiApplication[] | null>(null);
  readonly failed = signal(false);
  readonly opened = signal('');

  private item(a: RtiApplication, value?: string, tone?: PjItem['tone']): PjItem {
    const tag = rtiTag(a, this.i18n.lang());
    return {
      id: a.rtiNo, title: a.subject, sub: `${a.rtiNo} · ${this.L('applied', 'దరఖాస్తు')} ${dayText(a.createdAt)}`,
      value: value || rtiDueText(a, this.i18n.lang()), tag: tag.text, tone: tone || tag.tone,
    };
  }

  private needsYou(a: RtiApplication): string {
    if (a.status === 'FEE_DUE') return this.L(`Pay ${rupees(a.feeAmount)}`, `${rupees(a.feeAmount)} చెల్లించండి`);
    if (a.status === 'COPY_FEE_DUE') return this.L(`Pay ${rupees(a.copyFee)} for copies`, `ప్రతులకు ${rupees(a.copyFee)}`);
    if (a.status === 'WITH_PIO' && a.late && !a.appealLevel) return this.L('No reply in time: you may appeal', 'సమాధానం రాలేదు: అప్పీలు చేయవచ్చు');
    return '';
  }

  readonly needs = computed(() => (this.rows() ?? []).filter((a) => this.needsYou(a)).map((a) => this.item(a, this.needsYou(a), 'info')));
  readonly waiting = computed(() => (this.rows() ?? []).filter((a) => a.status === 'WITH_PIO' && !this.needsYou(a)).map((a) => this.item(a)));
  readonly answered = computed(() => (this.rows() ?? []).filter((a) => a.status === 'REPLIED' || a.status === 'TRANSFERRED').map((a) => this.item(a)));
  readonly services = computed<PjService[]>(() => [
    { id: 'citizen/rti-apply', title: this.L('Apply for information', 'సమాచారం కోసం దరఖాస్తు'), sub: this.L('Under the RTI Act; pay the fee online', 'RTI చట్టం కింద; ఆన్‌లైన్‌లో రుసుము'), icon: 'ri-file-add-line' },
    { id: 'citizen/disclosures', title: this.L('What the city publishes', 'నగరం ప్రచురించేది'), sub: this.L('It may already be there: look first', 'ముందుగా ఇక్కడ చూడండి'), icon: 'ri-book-open-line' },
  ]);

  readonly answer = computed(() => {
    const rows = this.rows();
    if (!rows) return '';
    const need = rows.filter((a) => this.needsYou(a)).length;
    const waiting = rows.filter((a) => a.status === 'WITH_PIO').length;
    if (need) return this.L(`${plural(need, 'application')} need${need === 1 ? 's' : ''} you.`, `${need} దరఖాస్తులకు మీ చర్య కావాలి.`);
    if (waiting) return this.L(`${plural(waiting, 'application')} with the Public Information Officer.`, `${waiting} దరఖాస్తులు ప్రజా సమాచార అధికారి వద్ద.`);
    return this.L('Ask the corporation for information it holds. The reply comes within 30 days.', 'కార్పొరేషన్ వద్ద ఉన్న సమాచారం అడగండి. 30 రోజుల్లో సమాధానం.');
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.grv.get<Page<RtiApplication>>('/rti/applications', { limit: 100 }).subscribe({
      next: (p) => this.rows.set(p.items),
      error: () => this.failed.set(true),
    });
  }
}
