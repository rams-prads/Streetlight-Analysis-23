import { Component, Input, OnInit, computed, inject, output, signal } from '@angular/core';
import { Router } from '@angular/router';
import { GrvAccess, GrvMyThings, GrvThing } from '../../../core/models/grv.model';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { GrvService } from '../../../core/services/grv.service';
import { ItemListComponent, OweComponent } from '../../../shared/citizen/citizen-ui.components';
import { PJ_UI } from '../../../shared/ui';
import { plural } from '../grv-utils';
import { GrvStatusLookupComponent } from '../parts/grv-status-lookup.component';
import { GrvTicketDrawerComponent } from '../parts/grv-ticket-drawer.component';
import { thingItem, thingPage } from '../status-utils';

/**
 * Everything a citizen has with the city on one page (SRS GRV-FR-025), read live from each module: what they owe or must do first,
 * what is moving, and what is finished. Opening one goes to the page where they act on it.
 */
@Component({
  selector: 'app-grv-my-things',
  standalone: true,
  imports: [...PJ_UI, ItemListComponent, OweComponent, GrvStatusLookupComponent, GrvTicketDrawerComponent],
  template: `
    <div class="pj-citizen">
      <div>
        <h1 class="pj-citizen-title">{{ L('Where things stand', 'నా పనుల స్థితి') }}</h1>
        <p class="pj-citizen-lead">{{ lead() }}</p>
      </div>
      @if (failed()) {
        <pj-error-state [heading]="L('We could not load your records', 'మీ రికార్డులు లోడ్ కాలేదు')" (retry)="load()" />
      } @else if (!data()) {
        <div class="ptx-home-panel" aria-hidden="true"><pj-skeleton width="50%" /><pj-skeleton width="70%" /><pj-skeleton width="60%" /></div>
      } @else {
        @if (data()!.totals.amountDue > 0) {
          <pj-owe [label]="L('You owe the city', 'మీరు చెల్లించాల్సింది')" [amount]="data()!.totals.amountDue" [line]="oweLine()" />
        }
        @if (yours().length) {
          <section class="pj-citizen-section">
            <h2>{{ L('Needs you', 'మీ కోసం') }}</h2>
            <pj-item-list [items]="yours()" (open)="open($event.id)" />
          </section>
        }
        <div class="pj-cols even">
          <section class="pj-citizen-section">
            <h2>{{ L('Nothing to do now', 'ఇప్పుడు చేయాల్సింది లేదు') }}</h2>
            @if (moving().length) { <pj-item-list [items]="moving()" (open)="open($event.id)" /> }
            @else { <p class="pj-citizen-note">{{ L('Applications, complaints and accounts that are up to date appear here.', 'పురోగతిలో ఉన్న దరఖాస్తులు, ఫిర్యాదులు ఇక్కడ కనిపిస్తాయి.') }}</p> }
          </section>
          <div class="pj-citizen-col">
            <section class="pj-citizen-section">
              <h2>{{ L('Look up another number', 'మరో సంఖ్య వెతకండి') }}</h2>
              <app-grv-status-lookup />
            </section>
            @if (finished().length) {
              <section class="pj-citizen-section">
                <h2>{{ L('Finished', 'పూర్తయినవి') }}</h2>
                <pj-item-list [items]="finished()" (open)="open($event.id)" />
              </section>
            }
          </div>
        </div>
      }
    </div>
    @if (ticket()) { <app-grv-ticket-drawer [ticketNo]="ticket()" [access]="access" (closed)="ticket.set('')" (changed)="load()" /> }`,
})
export class GrvMyThingsComponent implements OnInit {
  @Input() access!: GrvAccess;
  readonly navigate = output<string>();
  private grv = inject(GrvService);
  private router = inject(Router);
  private i18n = inject(GrvI18nService);
  readonly L = (en: string, te?: string) => this.i18n.L(en, te);
  readonly data = signal<GrvMyThings | null>(null);
  readonly failed = signal(false);
  readonly ticket = signal('');

  private rows = computed<GrvThing[]>(() => this.data()?.items ?? []);
  readonly yours = computed(() => this.rows().filter((x) => x.needsYou && !x.finished).map((x) => thingItem(x, this.L)));
  readonly moving = computed(() => this.rows().filter((x) => !x.needsYou && !x.finished).map((x) => thingItem(x, this.L)));
  readonly finished = computed(() => this.rows().filter((x) => x.finished).map((x) => thingItem(x, this.L)));
  readonly lead = computed(() => {
    const t = this.data()?.totals;
    if (!t) return '';
    if (t.needsYou) return this.L(`${plural(t.needsYou, 'thing')} ${t.needsYou === 1 ? 'needs' : 'need'} you. This page is read live from each department.`, `${t.needsYou} పనులు మీ కోసం వేచి ఉన్నాయి.`);
    return this.L('Nothing needs you right now. This page is read live from each department.', 'ప్రస్తుతం మీరు చేయాల్సింది ఏమీ లేదు.');
  });
  readonly oweLine = computed(() => {
    const owed = this.rows().filter((x) => x.amountDue);
    const late = owed.filter((x) => x.overdue).length;
    return this.L(`For ${plural(owed.length, 'record')}${late ? `, ${late} of them late` : ''}. Open one below to pay it.`, `${owed.length} రికార్డులకు. చెల్లించడానికి కింద ఒకటి తెరవండి.`);
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.grv.get<GrvMyThings>('/status/mine', { limit: 100 }).subscribe({ next: (d) => this.data.set(d), error: () => this.failed.set(true) });
  }

  open(number: string): void {
    const x = this.rows().find((r) => r.number === number);
    if (!x) return;
    if (x.moduleCode === 'GRV' && x.kind === 'COMPLAINT') this.ticket.set(x.number);
    else this.router.navigateByUrl(thingPage(x));
  }
}
