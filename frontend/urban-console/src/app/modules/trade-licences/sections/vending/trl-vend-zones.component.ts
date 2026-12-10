import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { TrlAccess, TrlVendingSummary, TrlZone } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import {
  EmptyStateComponent, ErrorStateComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonRowsComponent,
} from '../../../../shared/ui';
import { TrlVendZoneComponent } from '../../dialogs/vend-zone/trl-vend-zone.component';
import { inSentence } from '../../trl-utils';

/** Zones and the lottery (TRL-T23, T24): each zone's spots taken and vendors waiting, and the next draw beside them. */
@Component({
  selector: 'app-trl-vend-zones',
  standalone: true,
  imports: [EmptyStateComponent, ErrorStateComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent, TrlVendZoneComponent],
  template: `
    @let r = list;
    <div class="trl-ren">
      <section class="ptx-register" aria-label="Zones">
        <div class="ptx-register-bar">
          <pj-filter-bar searchLabel="Search zones" placeholder="Zone name or number" [(query)]="r.search" (search)="r.reload()" [showFilters]="false"
            [updatedAt]="r.loadedAt()" (refresh)="refresh()" />
        </div>
        @if (r.failed()) {
          <pj-error-state heading="We could not load the zones" (retry)="r.load()" />
        } @else {
          <div class="pj-table-wrap">
            <table class="pj-table" [attr.aria-busy]="r.loading()">
              <caption class="pj-sr-only">Vending zones, {{ r.total() }}</caption>
              <thead><tr><th scope="col">Zone</th><th scope="col">Kind</th><th scope="col">Spots taken</th><th scope="col" class="pj-num">Waiting</th>
                <th scope="col" class="pj-col-lg">Hours</th></tr></thead>
              @if (r.loading()) {
                <tbody pjSkeletonRows [rows]="8" [columns]="5" [hideFrom]="{ md: [], lg: [4] }"></tbody>
              } @else {
                <tbody>
                  @for (z of r.rows(); track z.id) {
                    <tr class="pj-row">
                      <td><button type="button" class="pj-row-link" (click)="openCode.set(z.code)">{{ z.name }}</button><span class="trl-sub pj-mono">{{ z.code }}</span></td>
                      <td><span [class]="'trl-zone-kind ' + z.kind">{{ z.kindText }}</span></td>
                      <td>
                        @if (z.kind === 'NONE') { <span class="trl-muted">{{ z.held ? z.held + ' still to move' : 'None allowed' }}</span> }
                        @else {
                          <span class="trl-spots"><span class="trl-drive-bar" [class.full]="z.held >= z.spots" aria-hidden="true"><i [style.width.%]="(z.held / z.spots) * 100"></i></span>
                            <span class="trl-nowrap">{{ z.held }} of {{ z.spots }}</span></span>
                        }
                      </td>
                      <td class="pj-num">{{ z.waiting || '' }}@if (!z.waiting) { <span class="trl-muted">0</span> }</td>
                      <td class="pj-col-lg"><span class="trl-sub">{{ z.hours }}</span></td>
                    </tr>
                  }
                </tbody>
              }
            </table>
            @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-store-3-line" [heading]="r.narrowed() ? 'No zone matches' : 'No zones yet'" /> }
            <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="zone" many="zones"
              (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
          </div>
        }
      </section>

      <aside class="trl-card trl-next" aria-labelledby="trl-lot-h">
        @if (toDraw(); as z) {
          <h2 id="trl-lot-h" class="trl-h">{{ z.name }}: {{ z.free }} spots for {{ z.waiting }} vendors</h2>
          <p class="trl-note">More vendors wait than there are spots, so the spots go by lottery. {{ keptText() }}</p>
          <button type="button" class="pj-btn pj-btn-main trl-wide-btn" (click)="openCode.set(z.code)">{{ canManage() ? 'Open the draw' : 'See the zone' }}</button>
        } @else {
          <h2 id="trl-lot-h" class="trl-h">No draw due</h2>
          <p class="trl-note">Every restricted zone has room for the vendors waiting, or no spot free. {{ keptText() }}</p>
        }
        <dl class="pj-summary">
          <div class="pj-summary-row"><dt>Spots in all</dt><dd>{{ n(summary().spots) }}</dd></div>
          <div class="pj-summary-row"><dt>Certified vendors</dt><dd>{{ n(summary().certified) }}</dd></div>
          <div class="pj-summary-row"><dt>Waiting for a spot</dt><dd>{{ n(summary().waiting) }}</dd></div>
          <div class="pj-summary-row"><dt>The most the Act plans for, {{ summary().capPercent }}% of {{ n(summary().population) }} people</dt><dd>{{ n(summary().cap) }}</dd></div>
        </dl>
        @if (summary().populationNote) { <p class="trl-note">Population: {{ summary().populationNote?.toLowerCase() }}.</p> }
      </aside>
    </div>
    <app-trl-vend-zone [open]="!!openCode()" [code]="openCode()" [permissions]="access().permissions" [today]="summary().today" (closed)="openCode.set('')"
      (changed)="refresh(); changed.emit()" />
  `,
})
export class TrlVendZonesComponent implements OnInit {
  readonly access = input.required<TrlAccess>();
  readonly summary = input.required<TrlVendingSummary>();
  readonly changed = output<void>();
  private trl = inject(TrlService);
  readonly openCode = signal('');
  readonly all = signal<TrlZone[]>([]);
  readonly n = (v: number) => (v ?? 0).toLocaleString('en-IN');
  readonly list = new PjRegister<TrlZone>((q) => this.trl.get<PjPage<TrlZone>>('/vending/zones', q), {});

  readonly canManage = computed(() => this.access().permissions.includes('vending.manage'));
  readonly toDraw = computed(() => this.all().filter((z) => z.kind === 'RESTRICTED' && z.free > 0 && z.waiting > z.free).sort((a, b) => b.waiting - a.waiting)[0] ?? null);
  readonly keptText = computed(() => {
    const kept = this.summary().kept;
    return kept.length ? 'Each draw keeps spots first: ' + kept.map((k) => `${k.percent}% for ${inSentence(k.label)}`).join(', ') + '.' : '';
  });

  private route = inject(ActivatedRoute);

  ngOnInit(): void {
    // the City Map opens one zone: ?zone=VZ-01
    this.openCode.set(this.route.snapshot.queryParamMap.get('zone') ?? '');
    this.refresh();
  }

  refresh(): void {
    this.list.load();
    this.trl.get<PjPage<TrlZone>>('/vending/zones', { limit: 100 }).subscribe({ next: (p) => this.all.set(p.items) });
  }
}
