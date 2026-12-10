import { Component, OnInit, inject, output, signal } from '@angular/core';
import { GisTone, GisTrail, GisVisit, GisVisitDay } from '../../core/models/gis.model';
import { TrlService } from '../../core/services/trl.service';
import { IconComponent } from '../../shared/components/icon/icon.component';
import { GisI18nService } from './gis-i18n';

const SIZE = 50;

/**
 * The visits made on a day, for whoever supervises them (GIS phase G5): each report's position joined to the shop it was
 * about, the ones sent from away first and marked, with the inspector's reason.
 */
@Component({
  selector: 'app-gis-visits-panel',
  standalone: true,
  imports: [IconComponent],
  template: `
    <div class="gis-panel-head">
      <h2>{{ i18n.t('visitsMade') }}</h2>
      <p class="gis-muted">{{ i18n.t('visitsHint') }}</p>
    </div>
    <div class="gis-panel-body">
      <div class="gis-drive-row">
        <label class="gis-input"><span class="pj-sr-only">{{ i18n.t('day') }}</span><input type="date" [value]="date()" (change)="setDate($any($event.target).value)" /></label>
      </div>
      @if (result(); as r) {
        <label class="gis-input gis-near-search"><span class="pj-sr-only">{{ i18n.t('inspector') }}</span>
          <select (change)="setInspector($any($event.target).value)">
            <option value="">{{ i18n.t('allInspectors') }}</option>
            @for (p of r.team; track p.username) { <option [value]="p.username" [selected]="who() === p.username">{{ p.name }}</option> }
          </select></label>
        <div class="gis-metrics">
          <div class="gis-metric"><span>{{ i18n.t('atPlace') }}</span><b>{{ r.onSite + r.firstFix }}</b></div>
          <div class="gis-metric" [class.warn]="r.away"><span>{{ i18n.t('awayShort') }}</span><b>{{ r.away }}</b></div>
        </div>
        @if (r.noPosition) { <p class="gis-note-inline">{{ i18n.t('noPositionCount', { n: r.noPosition }) }}</p> }
        <label class="gis-input gis-near-search">
          <app-icon name="ri-search-line" [size]="16"></app-icon>
          <input type="search" [value]="term()" (input)="search($any($event.target).value)" [placeholder]="i18n.t('searchVisits')" [attr.aria-label]="i18n.t('searchVisits')" />
        </label>
        @if (r.items.length) {
          <ul class="gis-bills">
            @for (v of r.items; track v.visitId) {
              <li>
                <button type="button" class="gis-bill" (click)="pick.emit(v)">
                  <span [class]="'gis-bill-icon ' + tone(v)"><app-icon [name]="icon(v)" [size]="18"></app-icon></span>
                  <span class="gis-bill-text"><b>{{ v.name }}</b>
                    <small>{{ status(v) }}</small>
                    <small>{{ v.inspectorName }}{{ v.doneAt ? ' · ' + time(v.doneAt) : '' }} · {{ v.resultText }}</small>
                    @if (v.reason) { <small class="gis-visit-reason">{{ v.reason }}</small> }</span>
                </button>
              </li>
            }
          </ul>
          <div class="gis-near-pages">
            <span>{{ i18n.t('showing', { a: r.skip + 1, b: r.skip + r.items.length, n: r.total }) }}</span>
            <button type="button" class="gis-text-btn" [disabled]="r.skip === 0" (click)="page(r.skip - r.limit)">{{ i18n.t('previous') }}</button>
            <button type="button" class="gis-text-btn" [disabled]="r.skip + r.limit >= r.total" (click)="page(r.skip + r.limit)">{{ i18n.t('next') }}</button>
          </div>
        } @else {
          <p class="gis-muted gis-pp-pad">{{ i18n.t('noReports') }}</p>
        }
      }
      @if (problem()) { <p class="gis-drive-problem" role="alert">{{ problem() }}</p> }
    </div>
  `,
})
export class GisVisitsPanelComponent implements OnInit {
  i18n = inject(GisI18nService);
  private trl = inject(TrlService);
  readonly trail = output<GisTrail>();
  readonly pick = output<GisVisit>();

  readonly result = signal<GisVisitDay | null>(null);
  readonly date = signal('');
  readonly who = signal('');
  readonly term = signal('');
  readonly problem = signal('');

  ngOnInit(): void {
    this.page(0);
  }

  setDate(value: string): void {
    this.date.set(value);
    this.page(0);
  }

  setInspector(username: string): void {
    this.who.set(username);
    this.page(0);
  }

  search(text: string): void {
    this.term.set(text);
    this.page(0);
  }

  page(skip: number): void {
    this.problem.set('');
    this.trl.get<GisVisitDay>('/inspections/visits-map', { date: this.date(), inspector: this.who(), search: this.term().trim(), skip, limit: SIZE }).subscribe({
      next: (r) => {
        this.result.set(r);
        this.date.set(r.date);
        this.trail.emit(this.drawing(r.items));
      },
      error: () => this.problem.set(this.i18n.t('tryAgain')),
    });
  }

  /** A line from where each report was sent to the shop it was about; the shop as a ring-coloured dot. */
  private drawing(items: GisVisit[]): GisTrail {
    const out: GisTrail = { lines: [], points: [] };
    for (const v of items) {
      const tone = this.toneName(v);
      const shop: [number, number] | null = v.shopLng != null && v.shopLat != null ? [v.shopLng, v.shopLat] : null;
      const from: [number, number] | null = v.lng != null && v.lat != null ? [v.lng, v.lat] : null;
      if (shop && from) out.lines.push({ path: [from, shop], tone });
      if (shop) out.points.push({ at: shop, tone: 'quiet' });
      if (from) out.points.push({ at: from, tone });
    }
    return out;
  }

  private toneName(v: GisVisit): GisTone {
    return v.status === 'AWAY' ? 'bad' : v.status === 'NO_POSITION' ? 'quiet' : v.status === 'FIRST_FIX' ? 'warn' : 'ok';
  }

  tone(v: GisVisit): string {
    return v.status === 'AWAY' ? 'bad' : v.status === 'ON_SITE' ? 'ok' : v.status === 'FIRST_FIX' ? 'warn' : '';
  }

  icon(v: GisVisit): string {
    return v.status === 'AWAY' ? 'ri-error-warning-line' : v.status === 'NO_POSITION' ? 'ri-question-line' : 'ri-map-pin-line';
  }

  status(v: GisVisit): string {
    if (v.status === 'AWAY') return v.distanceM != null ? this.i18n.t('awayBy', { d: this.distance(v.distanceM) }) : this.i18n.t('outsideWard');
    if (v.status === 'NO_POSITION') return this.i18n.t('noPositionSent');
    if (v.status === 'FIRST_FIX') return this.i18n.t('firstFix');
    return this.i18n.t('atPlaceBy', { d: this.distance(v.distanceM ?? 0) });
  }

  time(iso: string): string {
    return new Date(iso).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' });
  }

  private distance(m: number): string {
    return m >= 1000 ? `${(m / 1000).toFixed(1)} km` : `${m} m`;
  }
}
