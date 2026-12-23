import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { tap } from 'rxjs';
import { Page } from '../../../../core/models/ptx.model';
import { WaterAccess } from '../../../../core/models/water.model';
import { UnbilledUse } from '../../../../core/models/water-network.model';
import { WaterService } from '../../../../core/services/water.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { PJ_UI, PjSummaryRow } from '../../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../../property-tax/shared/ptx-register';
import { whenText } from '../../call-utils';
import { WaterUnbilledFormComponent } from '../../dialogs/losses/water-unbilled-form.component';
import { klText, monthName, pastMonths } from '../../network-utils';
import { errorText } from '../../water-utils';

type Uses = { code: string; en: string; te: string }[];

/** Water used with permission and not billed, so it is not counted as lost (SRS WTR-FR-022). */
@Component({
  selector: 'app-water-unbilled',
  standalone: true,
  imports: [...PJ_UI, IconComponent, PtxOutcomeComponent, WaterUnbilledFormComponent],
  template: `
    @let r = list;
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    <section class="ptx-register" aria-label="Allowed use that is not billed">
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search allowed use" placeholder="Area or note" [(query)]="r.search" (search)="r.reload()" [filters]="[]" [showFilters]="false" [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
        <select class="pj-input short" aria-label="Month" (change)="r.setFilter('month', $any($event.target).value)">@for (m of months; track m.value) { <option [value]="m.value" [selected]="m.value === r.filters().month">{{ m.label }}</option> }</select>
        @if (can('losses.record')) { <button type="button" class="pj-btn pj-btn-main" (click)="adding.set(true)" [disabled]="!uses().length"><app-icon name="ri-add-line" [size]="18"></app-icon> Add allowed use</button> }
      </div>
      @if (r.failed()) { <pj-error-state heading="We could not load the list" (retry)="r.load()" /> } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Allowed use in {{ monthName(r.filters().month) }}, {{ r.total() }} found</caption>
            <thead><tr><th scope="col">Used for</th><th scope="col">DMA</th><th scope="col" class="pj-num">Water</th><th scope="col" class="pj-col-md">Entered</th></tr></thead>
            @if (r.loading()) { <tbody pjSkeletonRows [rows]="4" [columns]="4" [hideFrom]="{ md: [3], lg: [] }"></tbody> } @else {
              <tbody>
                @for (u of r.rows(); track u.id) {
                  <tr class="pj-row" [class.selected]="r.panelOpen() && r.panelRow()?.id === u.id">
                    <td><button type="button" class="pj-row-link" (click)="r.open(u)">{{ u.useEn }}</button>@if (u.note) { <span class="ptx-cell-note">{{ u.note }}</span> }</td>
                    <td>{{ u.area.name }}</td><td class="pj-num">{{ klText(u.kl) }}</td><td class="pj-col-md">{{ whenText(u.at) }}<span class="ptx-cell-note">by {{ u.by }}</span></td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-fire-line" heading="Nothing recorded for this month" text="Add water used to fight a fire, flush a main or supply a public tap. Otherwise it counts as lost." /> }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="entry" many="entries" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
    <pj-side-panel [open]="r.panelOpen()" [heading]="r.panelRow()?.useEn || ''" (closed)="r.closePanel()">
      <pj-summary-list [rows]="facts()" />
      <div pjPanelFoot class="pj-btn-row">@if (can('losses.manage')) { <button type="button" class="pj-btn pj-btn-danger" (click)="asking.set(true)">Remove it</button> }</div>
    </pj-side-panel>
    <pj-confirm-dialog [open]="asking()" heading="Remove this entry?" confirmLabel="Remove it" cancelLabel="Keep it" (confirm)="remove()" (cancel)="asking.set(false)">The water then counts as lost when the month is worked out again.</pj-confirm-dialog>
    @if (adding()) { <app-water-unbilled-form [uses]="uses()" [month]="r.filters().month" (closed)="saved($event)" /> }
  `,
})
export class WaterUnbilledComponent implements OnInit {
  @Input({ required: true }) access!: WaterAccess;
  private water = inject(WaterService);
  readonly klText = klText;
  readonly monthName = monthName;
  readonly whenText = whenText;
  readonly months = pastMonths(12, true);
  readonly notice = signal<PtxOutcome | null>(null);
  readonly uses = signal<Uses>([]);
  readonly adding = signal(false);
  readonly asking = signal(false);
  readonly list = new PtxRegister<UnbilledUse, { month: string }>((q) => this.water.get<Page<UnbilledUse> & { uses: Uses }>('/losses/unbilled', q).pipe(tap((p) => this.uses.set(p.uses || []))), { month: this.months[0].value }, {});
  readonly facts = computed<PjSummaryRow[]>(() => {
    const u = this.list.panelRow();
    return u ? [{ label: 'DMA', value: u.area.name }, { label: 'Month', value: monthName(u.month) }, { label: 'Water', value: klText(u.kl) }, { label: 'Note', value: u.note || '–' }, { label: 'Entered', value: `${whenText(u.at)} by ${u.by}` }] : [];
  });

  ngOnInit(): void {
    this.list.load();
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  saved(u: UnbilledUse | null): void {
    this.adding.set(false);
    if (!u) return;
    this.notice.set({ tone: 'ok', text: 'Added. The month’s balance uses it the next time it is worked out.' });
    this.list.load();
  }

  remove(): void {
    const done = (outcome: PtxOutcome) => { this.list.closePanel(); this.notice.set(outcome); };
    this.asking.set(false);
    this.water.delete(`/losses/unbilled/${this.list.panelRow()!.id}`).subscribe({
      next: () => { done({ tone: 'ok', text: 'The entry is removed.' }); this.list.load(); }, error: (e) => done({ tone: 'error', text: `Not removed: ${errorText(e)}` }),
    });
  }
}
