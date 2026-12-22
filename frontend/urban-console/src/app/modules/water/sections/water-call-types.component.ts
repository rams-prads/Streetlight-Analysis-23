import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { Page } from '../../../core/models/ptx.model';
import { WaterAccess, WaterCallType, WaterCrewOptions } from '../../../core/models/water.model';
import { WaterService } from '../../../core/services/water.service';
import { WaterI18nService } from '../../../core/services/water-i18n.service';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../property-tax/shared/ptx-register';
import { callPriorityText, callPriorityTone, hoursText } from '../call-utils';
import { WaterCallTypeFormComponent } from '../dialogs/call-type-form/water-call-type-form.component';

/** The call-for-service list: every kind of call, how urgent it is, and by when a crew is there and it is fixed (SRS WTR-FR-028). */
@Component({
  selector: 'app-water-call-types',
  standalone: true,
  imports: [...PJ_UI, PtxOutcomeComponent, WaterCallTypeFormComponent],
  template: `
    @let r = list;
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    <section class="ptx-register" aria-label="Calls for service">
      <div class="ptx-register-bar"><pj-filter-bar searchLabel="Search kinds of call" placeholder="Name of a kind of call" [(query)]="r.search" (search)="r.reload()" [filters]="[]" [updatedAt]="r.loadedAt()" (refresh)="r.load()" /></div>
      @if (r.failed()) { <pj-error-state heading="We could not load the list" (retry)="r.load()" /> } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Kinds of call, {{ r.total() }} found</caption>
            <thead><tr><th scope="col">Kind of call</th><th scope="col">Urgency</th><th scope="col" class="pj-num pj-col-md">Reach it in</th><th scope="col" class="pj-num">Fix it in</th><th scope="col" class="pj-col-lg">Who goes</th></tr></thead>
            @if (r.loading()) { <tbody pjSkeletonRows [rows]="8" [columns]="5" [hideFrom]="{ md: [2], lg: [4] }"></tbody> } @else {
              <tbody>
                @for (t of r.rows(); track t.code) {
                  <tr class="pj-row" [class.selected]="r.panelOpen() && r.panelRow()?.code === t.code">
                    <td><button type="button" class="pj-row-link" (click)="open(t)">{{ i18n.lang() === 'te' ? t.nameTe : t.nameEn }}</button>@if (!t.isActive) { <span class="ptx-cell-note">Not in use</span> }</td>
                    <td><pj-tag [tone]="tone(t.priority)">{{ priorityText(t.priority) }}</pj-tag></td>
                    <td class="pj-num pj-col-md">{{ hoursText(t.respondHours) }}</td><td class="pj-num">{{ hoursText(t.resolveHours) }}</td><td class="pj-col-lg">{{ skillText(t.skill) }}</td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-phone-line" heading="No kinds of call match" /> }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="kind of call" many="kinds of call" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
    <pj-side-panel [open]="r.panelOpen()" [heading]="r.panelRow()?.nameEn || ''" (closed)="r.closePanel()">
      @if (r.panelRow(); as t) {
        @if (editing()) { <app-water-call-type-form [type]="t" [skills]="skills()" (saved)="saved($event)" (cancelled)="editing.set(false)" /> }
        @else { <pj-summary-list [rows]="facts()" /> }
      }
      <div pjPanelFoot class="pj-btn-row">@if (canManage && !editing()) { <button type="button" class="pj-btn pj-btn-main" (click)="editing.set(true)">Change it</button> }</div>
    </pj-side-panel>
  `,
})
export class WaterCallTypesComponent implements OnInit {
  @Input({ required: true }) access!: WaterAccess;
  private water = inject(WaterService);
  readonly i18n = inject(WaterI18nService);
  readonly hoursText = hoursText;
  readonly priorityText = callPriorityText;
  readonly tone = callPriorityTone;
  readonly notice = signal<PtxOutcome | null>(null);
  readonly editing = signal(false);
  readonly skills = signal<WaterCrewOptions['skills']>([]);
  readonly list = new PtxRegister<WaterCallType>((q) => this.water.get<Page<WaterCallType>>('/call-types', q), {}, {});

  readonly facts = computed<PjSummaryRow[]>(() => {
    const t = this.list.panelRow();
    if (!t) return [];
    const others = this.list.rows().filter((x) => t.brings.includes(x.code)).map((x) => x.nameEn.toLowerCase());
    return [
      { label: 'Urgency', value: callPriorityText(t.priority) }, { label: 'Reach the place in', value: t.respondHours ? hoursText(t.respondHours) : 'No separate limit' }, { label: 'Fix it in', value: hoursText(t.resolveHours) },
      { label: 'Who goes', value: this.skillText(t.skill) }, { label: 'Closed with', value: t.onSite ? 'A photo and location at the place' : 'A photo or scan, from the desk' },
      { label: 'Several together', value: t.areaWide ? 'Point to one problem in the area' : 'Are separate problems' },
      ...(others.length ? [{ label: 'It also explains', value: others.join(', ') }] : []), ...(t.firstSteps ? [{ label: 'First steps', value: t.firstSteps }] : []),
    ];
  });

  ngOnInit(): void {
    this.list.load();
    this.water.get<WaterCrewOptions>('/crew-options').subscribe({ next: (o) => this.skills.set(o.skills), error: () => this.skills.set([]) });
  }

  get canManage(): boolean {
    return this.access.permissions.includes('dispatch.manage');
  }

  skillText(code: string): string {
    return this.skills().find((s) => s.code === code)?.en || code.toLowerCase();
  }

  open(t: WaterCallType): void {
    this.editing.set(false);
    this.list.open(t);
  }

  saved(t: WaterCallType): void {
    this.editing.set(false);
    this.list.panelRow.set(t);
    this.notice.set({ tone: 'ok', text: `${t.nameEn}: saved. New complaints follow it from now on.` });
    this.list.load();
  }
}
