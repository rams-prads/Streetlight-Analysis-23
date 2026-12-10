import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { TrlAccess, TrlCityReport } from '../../../core/models/trl.model';
import { TrlService } from '../../../core/services/trl.service';
import { dateText, moneyShort, moneyWhole } from '../../../shared/format/pj-format';
import { ErrorStateComponent, FigureComponent, SkeletonComponent } from '../../../shared/ui';
import { TrlWardComponent } from '../dialogs/ward/trl-ward.component';
import { TrlShareComponent, TrlShareKeyComponent } from '../shared/trl-share.component';
import { errorText } from '../trl-utils';

/**
 * The Commissioner's home (TRL-T20): how much of the city holds a licence, answered in one sentence; this year's fees, the
 * trades not renewed and the applications past their time limit; and the wards, lowest licensed share first, each opening to
 * what is left to do there. The hearings the Commissioner decides are the page's one action.
 */
@Component({
  selector: 'app-trl-city-home',
  standalone: true,
  imports: [RouterLink, ErrorStateComponent, FigureComponent, SkeletonComponent, TrlShareComponent, TrlShareKeyComponent, TrlWardComponent],
  template: `
    @if (failed()) {
      <pj-error-state heading="We could not load the city's licences" [todo]="failed()" (retry)="load()" />
    } @else if (c(); as k) {
      <header class="trl-home-head">
        <div>
          <h2 class="trl-home-title">{{ headline() }}</h2>
          <p class="trl-home-lede">{{ lede() }}</p>
        </div>
        @if (hearings(); as h) {
          @if (h.open) {
            <button type="button" class="pj-btn pj-btn-main" (click)="navigate.emit('hearings')">
              {{ h.hearingsThisWeek ? 'Hearings: ' + h.hearingsThisWeek + ' this week' : 'Hearings: ' + h.open + ' to come' }}</button>
          }
        }
      </header>

      <div class="pj-figures">
        <pj-figure [label]="'Licence fees collected in ' + k.yearLabel" [value]="short(k.total.fees)" [exact]="whole(k.total.fees)"
          [context]="'With late fees, to ' + date(k.today)" />
        <pj-figure [label]="'Not renewed for ' + k.yearLabel" [value]="n(k.total.notRenewed)"
          [context]="short(k.total.owed) + ' owed' + (k.latePercentNow ? ', with ' + k.latePercentNow + '% late fees' : '')" />
        <pj-figure label="Applications past their time limit" [value]="n(k.applicationsLate)"
          [context]="k.applicationsLate ? 'Waiting with the licensing desk' : 'All within their service time'" />
      </div>

      <section class="trl-card" aria-labelledby="trl-wards-h">
        <div class="trl-card-head">
          <h3 id="trl-wards-h" class="trl-h">Wards, lowest licensed share first</h3>
          <app-trl-share-key [good]="k.goodShare" />
        </div>
        <div class="trl-ward-tiles">
          @for (w of k.wards; track w.wardId) {
            <button type="button" class="trl-ward-tile" [class.low]="w.low" (click)="wardId.set(w.wardId)"
              [attr.aria-label]="'Ward ' + w.number + ', ' + w.name + ': ' + (w.share ?? 0) + '% licensed' + (w.low ? ', below ' + k.goodShare + '%' : '')">
              <small>Ward {{ w.number }}</small><b>{{ w.name }}</b>
              <app-trl-share [share]="w.share" [low]="w.low" [good]="k.goodShare" />
            </button>
          }
        </div>
        <p class="trl-note">{{ k.note }}
          @if (k.wardCount > k.wards.length) { These are the {{ k.wards.length }} lowest of {{ k.wardCount }} wards. }
          @if (onMap()) { <a class="pj-link" routerLink="/gis" [queryParams]="{ view: 'gaps' }">See unpaid fees and unlicensed places on the map</a>. }
          @if (canReports()) { Every figure by ward, trade and road width is in <button type="button" class="pj-link" (click)="navigate.emit('reports')">Reports</button>. }
        </p>
      </section>
      <app-trl-ward [open]="!!wardId()" [wardId]="wardId()" [permissions]="access().permissions" (closed)="wardId.set('')" (navigate)="navigate.emit($event)" />
    } @else {
      <div class="trl-card" aria-busy="true"><pj-skeleton width="55%" height="28px" /><pj-skeleton shape="block" height="260px" /></div>
    }
  `,
})
export class TrlCityHomeComponent implements OnInit {
  readonly access = input.required<TrlAccess>();
  readonly navigate = output<string>();
  private trl = inject(TrlService);
  readonly c = signal<TrlCityReport | null>(null);
  readonly hearings = signal<{ open: number; hearingsThisWeek: number } | null>(null);
  readonly failed = signal('');
  readonly wardId = signal('');
  readonly n = (v: number) => (v ?? 0).toLocaleString('en-IN');
  readonly short = moneyShort;
  readonly whole = moneyWhole;
  readonly date = dateText;

  readonly canReports = computed(() => this.access().permissions.includes('reports.view'));
  readonly onMap = computed(() => this.access().permissions.includes('map.view'));
  readonly headline = computed(() => {
    const t = this.c()!.total;
    return t.share === null ? 'No trades are on the register yet' : `${t.share}% of the trades the city knows of hold a licence`;
  });
  readonly lede = computed(() => {
    const k = this.c()!;
    const low = k.lowest;
    if (!low) return 'Licences, renewals and places found trading will show here by ward.';
    const others = k.belowGood > 1 ? ` ${k.belowGood} wards are below ${k.goodShare}%.` : '';
    return `Lowest is Ward ${low.number}, ${low.name}, at ${low.share}%.${others} Pick a ward to see what is left to do there.`;
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set('');
    this.trl.get<TrlCityReport>('/reports/city').subscribe({ next: (c) => this.c.set(c), error: (e) => this.failed.set(errorText(e)) });
    if (this.access().permissions.includes('cases.view')) {
      this.trl.get<{ open: number; hearingsThisWeek: number }>('/cases/summary').subscribe({ next: (h) => this.hearings.set(h) });
    }
  }
}
