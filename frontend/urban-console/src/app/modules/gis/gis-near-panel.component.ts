import { Component, inject, input, output, signal } from '@angular/core';
import { GisNearItem } from '../../core/models/gis.model';
import { TrlService } from '../../core/services/trl.service';
import { IconComponent } from '../../shared/components/icon/icon.component';
import { PjPage } from '../../shared/ui/register';
import { GisI18nService } from './gis-i18n';

const SIZE = 20;

/**
 * "Near me" on the City Map (GIS phase G2): the visits due, licences not renewed and places that may be unlicensed within
 * reach of where the officer stands, nearest first. A computer with no position of its own can ask about the middle of the map.
 */
@Component({
  selector: 'app-gis-near-panel',
  standalone: true,
  imports: [IconComponent],
  template: `
    <div class="gis-panel-head">
      <h2>{{ i18n.t('nearMe') }}</h2>
      <p class="gis-muted">{{ i18n.t('nearHint', { r: radius() }) }}</p>
    </div>
    <div class="gis-panel-body">
      <div class="gis-drive-row">
        <button type="button" class="gis-btn solid" [disabled]="busy()" (click)="here()"><app-icon name="ri-focus-3-line" [size]="18"></app-icon>{{ i18n.t('useLocation') }}</button>
        <button type="button" class="gis-btn" [disabled]="busy()" (click)="middle()">{{ i18n.t('mapMiddle') }}</button>
      </div>
      @if (problem()) { <p class="gis-drive-problem" role="alert">{{ problem() }}</p> }
      @if (result(); as r) {
        <label class="gis-input gis-near-search">
          <app-icon name="ri-search-line" [size]="16"></app-icon>
          <input type="search" [value]="term()" (input)="search($any($event.target).value)" [placeholder]="i18n.t('searchNear')" [attr.aria-label]="i18n.t('searchNear')" />
        </label>
        @if (r.items.length) {
          <ul class="gis-bills">
            @for (x of r.items; track x.type + x.ref) {
              <li>
                <button type="button" class="gis-bill" (click)="pickItem.emit(x)">
                  <span [class]="'gis-bill-icon ' + tone(x)"><app-icon [name]="icon(x)" [size]="18"></app-icon></span>
                  <span class="gis-bill-text"><b>{{ x.name }}</b>
                    <small>{{ what(x) }}</small>
                    <small><span class="pj-mono">{{ x.ref }}</span>{{ x.trade ? ' · ' + x.trade : '' }}{{ x.approximate ? ' · ' + i18n.t('approxShortWord') : '' }}</small></span>
                  <span class="gis-bill-amount link">{{ distance(x.distanceM) }}</span>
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
          <p class="gis-muted gis-pp-pad">{{ i18n.t('nothingNear') }}</p>
        }
      }
    </div>
  `,
})
export class GisNearPanelComponent {
  i18n = inject(GisI18nService);
  private trl = inject(TrlService);
  /** The middle of the map, asked when the officer chooses it. */
  readonly centre = input.required<() => [number, number] | null>();
  readonly located = output<[number, number]>();
  readonly pickItem = output<GisNearItem>();

  readonly result = signal<(PjPage<GisNearItem> & { radiusM: number }) | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly term = signal('');
  readonly radius = signal(500);
  private at: [number, number] | null = null;

  here(): void {
    this.problem.set('');
    if (!navigator.geolocation) return this.problem.set(this.i18n.t('noPosition'));
    this.busy.set(true);
    navigator.geolocation.getCurrentPosition(
      (p) => this.around([p.coords.longitude, p.coords.latitude]),
      () => {
        this.busy.set(false);
        this.problem.set(this.i18n.t('noPosition'));
      },
      { enableHighAccuracy: true, timeout: 15000 },
    );
  }

  middle(): void {
    const c = this.centre()();
    if (c) this.around(c);
  }

  private around(at: [number, number]): void {
    this.at = at;
    this.term.set('');
    this.located.emit(at);
    this.page(0);
  }

  search(text: string): void {
    this.term.set(text);
    this.page(0);
  }

  page(skip: number): void {
    if (!this.at) return;
    this.busy.set(true);
    this.problem.set('');
    this.trl.get<PjPage<GisNearItem> & { radiusM: number }>('/map/near', { lng: this.at[0], lat: this.at[1], search: this.term().trim(), skip, limit: SIZE }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.result.set(r);
        this.radius.set(r.radiusM);
      },
      error: () => {
        this.busy.set(false);
        this.problem.set(this.i18n.t('tryAgain'));
      },
    });
  }

  icon(x: GisNearItem): string {
    return x.type === 'VISIT' ? 'ri-calendar-check-line' : x.type === 'LAPSED' ? 'ri-store-2-line' : 'ri-flag-line';
  }

  tone(x: GisNearItem): string {
    return x.overdue || x.type === 'LAPSED' ? 'bad' : x.type === 'SUSPECT' || x.type === 'VISIT' ? 'warn' : '';
  }

  /** Why it is on the list, in a few words. */
  what(x: GisNearItem): string {
    if (x.type === 'VISIT') {
      const due = x.overdue ? this.i18n.t('visitOverdue') : this.i18n.t('visitDue', { d: this.i18n.date(x.dueOn) });
      return x.mine ? `${due} · ${this.i18n.t('yourVisit')}` : due;
    }
    return x.type === 'LAPSED' ? this.i18n.t('notRenewed') : this.i18n.t('mayBeUnlicensedShort');
  }

  distance(m: number): string {
    return m >= 1000 ? `${(m / 1000).toFixed(1)} km` : `${m} m`;
  }
}
