import { Component, OnDestroy, OnInit, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Subscription } from 'rxjs';
import { GisDrivePick } from '../../core/models/gis.model';
import { TrlService } from '../../core/services/trl.service';
import { IconComponent } from '../../shared/components/icon/icon.component';
import { GisI18nService } from './gis-i18n';

export interface GisWardChoice {
  wardId: string;
  wardNumber: number;
  wardName: string;
}

/**
 * Plan a verification drive on the City Map (GIS phase G2): draw an area or pick wards, see what a visit there would take in
 * (places that may be unlicensed, licences not renewed), and put them into this month's drive. The server decides who each
 * visit goes to and how many one selection may add, so the figures here are the ones the drive will have.
 */
@Component({
  selector: 'app-gis-drive-panel',
  standalone: true,
  imports: [IconComponent, RouterLink],
  template: `
    <div class="gis-panel-head">
      <h2>{{ i18n.t('planDrive') }}</h2>
      <p class="gis-muted">{{ i18n.t('planDriveHint') }}</p>
    </div>
    <div class="gis-panel-body">
      <div class="gis-seg" role="group" [attr.aria-label]="i18n.t('planDrive')">
        <button type="button" [attr.aria-pressed]="mode() === 'draw'" (click)="choose('draw')"><app-icon name="ri-shape-line" [size]="16"></app-icon>{{ i18n.t('drawArea') }}</button>
        <button type="button" [attr.aria-pressed]="mode() === 'wards'" (click)="choose('wards')"><app-icon name="ri-map-2-line" [size]="16"></app-icon>{{ i18n.t('pickWards') }}</button>
      </div>

      @if (mode() === 'draw') {
        <p class="gis-note-inline" aria-live="polite">{{ points().length < 3 ? i18n.t('drawHint', { n: points().length }) : i18n.t('drawMore', { n: points().length }) }}</p>
        <div class="gis-drive-row">
          <button type="button" class="gis-text-btn" [disabled]="!points().length" (click)="undo.emit()">{{ i18n.t('undoCorner') }}</button>
          <button type="button" class="gis-text-btn" [disabled]="!points().length" (click)="choose('draw')">{{ i18n.t('startAgain') }}</button>
        </div>
      } @else {
        <ul class="gis-ward-checks">
          @for (w of wards(); track w.wardId) {
            <li><label><input type="checkbox" [checked]="picked().has(w.wardId)" (change)="toggleWard(w.wardId)" />
              <span>{{ i18n.t('ward') }} {{ w.wardNumber }} · {{ w.wardName }}</span></label></li>
          }
        </ul>
      }

      @if (problem()) { <p class="gis-drive-problem" role="alert">{{ problem() }}</p> }
      @if (done()) {
        <div class="gis-drive-done" role="status">
          <app-icon name="ri-checkbox-circle-line" [size]="22"></app-icon>
          <p>{{ done() }}</p>
        </div>
        <a class="gis-btn solid wide" routerLink="/modules/trl/unlicensed">{{ i18n.t('openDrive') }}</a>
      } @else if (pick(); as p) {
          <div class="gis-metrics">
            <div class="gis-metric"><span>{{ i18n.t('mayBeUnlicensedShort') }}</span><b>{{ p.places }}</b></div>
            <div class="gis-metric"><span>{{ i18n.t('notRenewed') }}</span><b>{{ p.lapsed }}</b></div>
          </div>
          @if (p.lapsed) { <p class="gis-note-inline">{{ i18n.t('owedThere', { a: i18n.money(p.owed) }) }}</p> }
          @if (p.left) { <p class="gis-note-inline">{{ i18n.t('firstOnly', { n: p.places + p.lapsed, left: p.left }) }}</p> }
          @if (p.already) { <p class="gis-note-inline">{{ i18n.t('alreadyFollowed', { n: p.already }) }}</p> }
          @if (p.approximate) { <p class="gis-note-inline"><app-icon name="ri-map-pin-line" [size]="14"></app-icon>{{ i18n.t('approxCount', { n: p.approximate }) }}</p> }
          @if (p.places + p.lapsed) {
            <dl class="gis-drive-team">
              @for (b of p.byInspector; track b.name) { <div><dt>{{ b.name }}</dt><dd>{{ b.visits }}</dd></div> }
            </dl>
            @if (p.driveStatus === 'SENT') { <p class="gis-note-inline">{{ i18n.t('driveSentAlready', { m: p.monthLabel }) }}</p> }
            <button type="button" class="gis-btn solid wide" [disabled]="busy()" (click)="add()">
              {{ p.driveStatus === 'SENT' ? i18n.t('sendNow', { n: p.places + p.lapsed }) : i18n.t('addToDrive', { n: p.places + p.lapsed, m: p.monthLabel }) }}</button>
          } @else {
            <p class="gis-muted gis-pp-pad">{{ i18n.t('nothingThere') }}</p>
          }
      }
    </div>
  `,
})
export class GisDrivePanelComponent implements OnInit, OnDestroy {
  i18n = inject(GisI18nService);
  private trl = inject(TrlService);
  readonly wards = input<GisWardChoice[]>([]);
  /** The corners of the area drawn on the map so far. */
  readonly points = input<[number, number][]>([]);
  readonly draw = output<boolean>();
  readonly undo = output<void>();

  readonly mode = signal<'draw' | 'wards'>('draw');
  readonly picked = signal<Set<string>>(new Set());
  readonly pick = signal<GisDrivePick | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');
  /** What was just put into the drive, kept on screen after the area is cleared. */
  readonly done = signal('');
  private request?: Subscription;

  private readonly area = computed<{ ring?: [number, number][]; wardIds?: string[] } | null>(() => {
    if (this.mode() === 'draw') return this.points().length >= 3 ? { ring: this.points() } : null;
    return this.picked().size ? { wardIds: [...this.picked()] } : null;
  });

  constructor() {
    // every change of the area asks again what it would take in
    effect(() => {
      const area = this.area();
      untracked(() => this.preview(area));
    });
  }

  ngOnInit(): void {
    this.draw.emit(true);
  }

  ngOnDestroy(): void {
    this.request?.unsubscribe();
    this.draw.emit(false);
  }

  choose(mode: 'draw' | 'wards'): void {
    this.mode.set(mode);
    this.picked.set(new Set());
    this.pick.set(null);
    this.problem.set('');
    this.done.set('');
    this.draw.emit(mode === 'draw');
  }

  toggleWard(wardId: string): void {
    this.picked.update((now) => {
      const next = new Set(now);
      if (!next.delete(wardId)) next.add(wardId);
      return next;
    });
  }

  private preview(area: { ring?: [number, number][]; wardIds?: string[] } | null): void {
    this.request?.unsubscribe();
    this.problem.set('');
    if (!area) {
      this.pick.set(null);
      return;
    }
    this.done.set('');
    this.request = this.trl.post<GisDrivePick>('/drives/from-map', { ...area, dryRun: true }).subscribe({
      next: (p) => this.pick.set(p),
      error: (e) => this.fail(e),
    });
  }

  add(): void {
    const area = this.area();
    if (!area) return;
    this.busy.set(true);
    this.problem.set('');
    this.trl.post<GisDrivePick>('/drives/from-map', { ...area, dryRun: false }).subscribe({
      next: (p) => {
        this.busy.set(false);
        this.done.set(p.message);
        // ready for the next area: the wards are unticked, and drawing starts afresh
        this.picked.set(new Set());
        this.draw.emit(this.mode() === 'draw');
      },
      error: (e) => {
        this.busy.set(false);
        this.fail(e);
      },
    });
  }

  private fail(e: any): void {
    this.problem.set(typeof e?.error?.detail === 'string' ? e.error.detail : this.i18n.t('tryAgain'));
  }
}
