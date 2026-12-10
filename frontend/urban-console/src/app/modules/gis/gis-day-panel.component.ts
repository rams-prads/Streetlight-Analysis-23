import { Component, OnInit, inject, output, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { GisDayPlan, GisStop, GisTrail } from '../../core/models/gis.model';
import { TrlService } from '../../core/services/trl.service';
import { IconComponent } from '../../shared/components/icon/icon.component';
import { GisI18nService } from './gis-i18n';

/**
 * An inspector's day on the City Map (GIS phase G5): the visits to make, in a short walking order from where they stand or
 * from the most overdue one, drawn as a numbered route. Each stop opens directions in the phone's map app and the report.
 */
@Component({
  selector: 'app-gis-day-panel',
  standalone: true,
  imports: [IconComponent, RouterLink],
  template: `
    <div class="gis-panel-head">
      <h2>{{ i18n.t('myDay') }}</h2>
      <p class="gis-muted">{{ i18n.t('myDayHint') }}</p>
    </div>
    <div class="gis-panel-body">
      <div class="gis-drive-row">
        <button type="button" class="gis-btn solid" [disabled]="busy()" (click)="fromHere()"><app-icon name="ri-focus-3-line" [size]="18"></app-icon>{{ i18n.t('fromMe') }}</button>
        <button type="button" class="gis-btn" [disabled]="busy()" (click)="load(null)">{{ i18n.t('fromFirst') }}</button>
      </div>
      @if (problem()) { <p class="gis-drive-problem" role="alert">{{ problem() }}</p> }
      @if (plan(); as p) {
        <p class="gis-note-inline" aria-live="polite">{{ i18n.t('daySummary', { n: p.stops.length, d: distance(p.totalM) }) }}
          {{ p.doneToday ? i18n.t('doneToday', { n: p.doneToday }) : '' }}</p>
        @if (p.waiting) { <p class="gis-note-inline">{{ i18n.t('stillWaiting', { n: p.waiting }) }}</p> }
        @if (p.stops.length) {
          <ol class="gis-stops">
            @for (s of p.stops; track s.visitId) {
              <li>
                <button type="button" class="gis-bill" (click)="pick.emit(s)">
                  <span class="gis-stop-no" [class.bad]="s.overdue">{{ s.order }}</span>
                  <span class="gis-bill-text"><b>{{ s.name }}</b>
                    <small>{{ s.overdue ? i18n.t('visitOverdue') : i18n.t('visitDue', { d: i18n.date(s.dueOn) }) }}{{ s.approximate ? ' · ' + i18n.t('approxShortWord') : '' }}</small>
                    <small><span class="pj-mono">{{ s.ref }}</span>{{ s.road ? ' · ' + s.road : '' }}</small></span>
                  <span class="gis-bill-amount link">{{ s.legM ? distance(s.legM) : '' }}</span>
                </button>
                <div class="gis-stop-acts">
                  <a class="gis-text-btn" [href]="s.directions" target="_blank" rel="noopener noreferrer">{{ i18n.t('directions') }}</a>
                  <a class="gis-text-btn" routerLink="/modules/trl/inspections" [queryParams]="{ visit: s.visitId }">{{ i18n.t('report') }}</a>
                </div>
              </li>
            }
          </ol>
        } @else {
          <p class="gis-muted gis-pp-pad">{{ i18n.t('noVisits') }}</p>
        }
      }
    </div>
  `,
})
export class GisDayPanelComponent implements OnInit {
  i18n = inject(GisI18nService);
  private trl = inject(TrlService);
  readonly trail = output<GisTrail>();
  readonly pick = output<GisStop>();

  readonly plan = signal<GisDayPlan | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');

  ngOnInit(): void {
    this.load(null);
  }

  fromHere(): void {
    this.problem.set('');
    if (!navigator.geolocation) return this.problem.set(this.i18n.t('noPosition'));
    this.busy.set(true);
    navigator.geolocation.getCurrentPosition(
      (p) => this.load([p.coords.longitude, p.coords.latitude]),
      () => {
        this.busy.set(false);
        this.problem.set(this.i18n.t('noPosition'));
      },
      { enableHighAccuracy: true, timeout: 15000 },
    );
  }

  load(from: [number, number] | null): void {
    this.busy.set(true);
    this.problem.set('');
    this.trl.get<GisDayPlan>('/inspections/day-plan', from ? { lng: from[0], lat: from[1] } : {}).subscribe({
      next: (p) => {
        this.busy.set(false);
        this.plan.set(p);
        const path: [number, number][] = [...(from ? [from] : []), ...p.stops.map((s) => [s.lng, s.lat] as [number, number])];
        this.trail.emit({
          lines: path.length > 1 ? [{ path, tone: 'route' }] : [],
          points: [...(from ? [{ at: from, tone: 'ok' as const }] : []),
            ...p.stops.map((s) => ({ at: [s.lng, s.lat] as [number, number], tone: (s.overdue ? 'bad' : 'route') as 'bad' | 'route', label: String(s.order) }))],
        });
      },
      error: () => {
        this.busy.set(false);
        this.problem.set(this.i18n.t('tryAgain'));
      },
    });
  }

  distance(m: number): string {
    return m >= 1000 ? `${(m / 1000).toFixed(1)} km` : `${m} m`;
  }
}
