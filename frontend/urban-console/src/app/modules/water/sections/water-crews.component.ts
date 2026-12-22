import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { Page } from '../../../core/models/ptx.model';
import { WaterAccess, WaterCrew, WaterCrewOptions } from '../../../core/models/water.model';
import { WaterService } from '../../../core/services/water.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../property-tax/shared/ptx-register';
import { dutyText, plural, wardsText } from '../call-utils';
import { WaterCrewFormComponent } from '../dialogs/crew-form/water-crew-form.component';

/** The crews that go out: what each can do, its wards and hours, and the work it has now (SRS WTR-FR-029). */
@Component({
  selector: 'app-water-crews',
  standalone: true,
  imports: [...PJ_UI, IconComponent, PtxOutcomeComponent, WaterCrewFormComponent],
  template: `
    @let r = list;
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    <section class="ptx-register" aria-label="Crews">
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search crews" placeholder="Crew name or its lead" [(query)]="r.search" (search)="r.reload()" [filters]="[]" [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
        @if (canManage) { <button type="button" class="pj-btn pj-btn-main" (click)="edit(null)"><app-icon name="ri-add-line" [size]="18"></app-icon> Add a crew</button> }
      </div>
      @if (r.failed()) { <pj-error-state heading="We could not load the crews" (retry)="r.load()" /> } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Crews, {{ r.total() }} found</caption>
            <thead><tr><th scope="col">Crew and lead</th><th scope="col" class="pj-col-md">Can do</th><th scope="col" class="pj-col-lg">Wards and hours</th><th scope="col" class="pj-num">Open jobs</th><th scope="col">Now</th></tr></thead>
            @if (r.loading()) { <tbody pjSkeletonRows [rows]="4" [columns]="5" [hideFrom]="{ md: [1], lg: [2] }"></tbody> } @else {
              <tbody>
                @for (k of r.rows(); track k.id) {
                  <tr class="pj-row" [class.selected]="r.panelOpen() && r.panelRow()?.id === k.id">
                    <td><button type="button" class="pj-row-link" (click)="open(k)">{{ k.name }}</button><span class="ptx-cell-note">{{ k.leadName }}</span></td>
                    <td class="pj-col-md">{{ skillsText(k) }}</td>
                    <td class="pj-col-lg">{{ wardsText(k.wardNumbers) }}<span class="ptx-cell-note">{{ dutyText(k) }}</span></td>
                    <td class="pj-num">{{ k.openJobs }}</td>
                    <td><pj-tag [tone]="!k.isActive ? 'neutral' : k.onDuty ? 'done' : 'pending'">{{ !k.isActive ? 'Not in use' : k.onDuty ? 'On duty' : 'Off duty' }}</pj-tag></td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-team-line" [heading]="r.narrowed() ? 'No crews match' : 'No crews yet'" text="Without a crew, complaints go to the ward’s field staff." /> }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="crew" many="crews" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
    <pj-side-panel [open]="r.panelOpen()" [heading]="r.panelRow()?.name || ''" (closed)="r.closePanel()">
      <pj-summary-list [rows]="facts()" />
      <div pjPanelFoot class="pj-btn-row">@if (canManage) { <button type="button" class="pj-btn pj-btn-main" (click)="edit(r.panelRow())">Change the crew</button> }</div>
    </pj-side-panel>
    @if (editing(); as e) { @if (options(); as o) { <app-water-crew-form [access]="access" [crew]="e.crew" [options]="o" (closed)="saved($event)" /> } }
  `,
})
export class WaterCrewsComponent implements OnInit {
  @Input({ required: true }) access!: WaterAccess;
  private water = inject(WaterService);
  readonly dutyText = dutyText;
  readonly wardsText = wardsText;
  readonly notice = signal<PtxOutcome | null>(null);
  readonly options = signal<WaterCrewOptions | null>(null);
  readonly editing = signal<{ crew: WaterCrew | null } | null>(null);
  readonly list = new PtxRegister<WaterCrew>((q) => this.water.get<Page<WaterCrew>>('/crews', q), {}, {});

  readonly facts = computed<PjSummaryRow[]>(() => {
    const k = this.list.panelRow();
    if (!k) return [];
    const names = (this.options()?.people || []).filter((p) => k.members.includes(p.username)).map((p) => p.name);
    return [
      { label: 'Lead', value: k.leadName }, { label: 'Others', value: names.join(', ') || 'No one else' }, { label: 'Can do', value: this.skillsText(k) },
      { label: 'Wards', value: wardsText(k.wardNumbers) }, { label: 'On duty', value: dutyText(k) }, { label: 'Work now', value: plural(k.openJobs, 'open job') },
    ];
  });

  ngOnInit(): void {
    this.list.load();
    this.water.get<WaterCrewOptions>('/crew-options').subscribe({ next: (o) => this.options.set(o), error: () => this.notice.set({ tone: 'error', text: 'The list of staff could not be loaded. Reload the page to add or change a crew.' }) });
  }

  get canManage(): boolean {
    return this.access.permissions.includes('dispatch.manage');
  }

  skillsText(k: WaterCrew): string {
    return k.skills.map((s) => this.options()?.skills.find((x) => x.code === s)?.en || s.toLowerCase()).join(', ');
  }

  open(k: WaterCrew): void {
    this.list.open(k);
  }

  edit(crew: WaterCrew | null): void {
    this.list.closePanel();
    this.editing.set({ crew });
  }

  saved(k: WaterCrew | null): void {
    this.editing.set(null);
    if (!k) return;
    this.notice.set({ tone: 'ok', text: `${k.name} is saved. New complaints go to it when it is on duty.` });
    this.list.load();
  }
}
