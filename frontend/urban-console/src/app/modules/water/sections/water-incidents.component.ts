import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { Page } from '../../../core/models/ptx.model';
import { WaterAccess, WaterIncident, WaterIncidentHint } from '../../../core/models/water.model';
import { WaterService } from '../../../core/services/water.service';
import { WaterI18nService } from '../../../core/services/water-i18n.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { FieldComponent, PJ_UI } from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../property-tax/shared/ptx-register';
import { minutesText, plural, wardsText, whenText } from '../call-utils';
import { WaterIncidentDrawerComponent } from '../dialogs/incident-drawer/water-incident-drawer.component';
import { WaterIncidentFormComponent } from '../dialogs/incident-form/water-incident-form.component';

/** Problems that touch a whole area: one record for many calls, with everyone in the wards told (SRS WTR-FR-030). */
@Component({
  selector: 'app-water-incidents',
  standalone: true,
  imports: [...PJ_UI, FieldComponent, IconComponent, PtxOutcomeComponent, WaterIncidentDrawerComponent, WaterIncidentFormComponent],
  template: `
    @let r = list;
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    @if (hints().length) {
      <section class="wtr-hints" aria-label="Likely area problems">
        @for (h of hints(); track h.wardId + h.callCode) {
          <div class="wtr-hint">
            <p><b>{{ plural(h.calls, 'call') }} about {{ h.callNameEn.toLowerCase() }}</b> in {{ h.dma ? h.dma.name : 'ward ' + h.wardNumber + ', ' + h.wardName }}, since {{ whenText(h.firstAt) }}. It may be one problem.</p>
            <button type="button" class="pj-btn pj-btn-secondary" (click)="raising.set({ hint: h })">Raise it as one</button>
          </div>
        }
      </section>
    }
    <section class="ptx-register" aria-label="Area incidents">
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search incidents" placeholder="Incident number, title or cause" [(query)]="r.search" (search)="r.reload()" [filters]="r.chips()"
          (filtersClick)="r.filtersOpen.set(!r.filtersOpen())" (remove)="r.remove($event)" [updatedAt]="r.loadedAt()" (refresh)="refresh()" />
        @if (canManage) { <button type="button" class="pj-btn pj-btn-main" (click)="raising.set({ hint: null })"><app-icon name="ri-add-line" [size]="18"></app-icon> Raise an incident</button> }
      </div>
      @if (r.filtersOpen()) {
        <div class="ptx-filter-panel" role="group" aria-label="Filters">
          <pj-field label="Status">
            <select class="pj-input" (change)="r.setFilter('status', $any($event.target).value)">
              @for (o of statuses; track o.value) { <option [value]="o.value" [selected]="r.filters()['status'] === o.value">{{ o.label }}</option> }
            </select>
          </pj-field>
          <div class="ptx-filter-panel-actions"><button type="button" class="pj-btn pj-btn-secondary" (click)="r.filtersOpen.set(false)">Close filters</button></div>
        </div>
      }
      @if (r.failed()) { <pj-error-state heading="We could not load the incidents" (retry)="r.load()" /> } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Area incidents, {{ r.total() }} found</caption>
            <thead><tr><th scope="col">What happened</th><th scope="col" class="pj-col-md">Where</th><th scope="col">Fixed by</th><th scope="col" class="pj-num pj-col-lg">Calls</th><th scope="col">Status</th></tr></thead>
            @if (r.loading()) { <tbody pjSkeletonRows [rows]="5" [columns]="5" [hideFrom]="{ md: [1], lg: [3] }"></tbody> } @else {
              <tbody>
                @for (i of r.rows(); track i.incidentNo) {
                  <tr class="pj-row">
                    <td><button type="button" class="pj-row-link" (click)="opened.set(i.incidentNo)">{{ i.title }}</button><span class="pj-cell-sub">{{ i.incidentNo }}</span></td>
                    <td class="pj-col-md">{{ where(i) }}<span class="ptx-cell-note">{{ i18n.lang() === 'te' ? i.callNameTe || i.callNameEn : i.callNameEn }}</span></td>
                    <td>@if (i.status === 'OPEN') { <span [class.wtr-late]="i.etaPassed">{{ whenText(i.etaAt) }}</span> } @else { {{ whenText(i.restoredAt) }}<span class="ptx-cell-note">Took {{ minutesText(i.minutes) }}</span> }</td>
                    <td class="pj-num pj-col-lg">{{ i.calls }}</td>
                    <td><pj-tag [tone]="i.status === 'CLOSED' ? 'done' : i.etaPassed ? 'problem' : 'pending'">{{ i.status === 'CLOSED' ? 'Fixed' : i.etaPassed ? 'Past its time' : 'Going on' }}</pj-tag></td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) {
            <pj-empty-state icon="ri-broadcast-line" [heading]="r.narrowed() ? 'No incidents match' : 'Nothing going on in any area'" text="When many people call about one problem, raise it here once and everyone in the wards is told." />
          }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="incident" many="incidents" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
    @if (opened(); as no) { <app-water-incident-drawer [incidentNo]="no" [canManage]="canManage" (closed)="opened.set('')" (changed)="refresh()" /> }
    @if (raising(); as x) { <app-water-incident-form [access]="access" [hint]="x.hint" (closed)="raised($event)" /> }
  `,
})
export class WaterIncidentsComponent implements OnInit {
  @Input({ required: true }) access!: WaterAccess;
  private water = inject(WaterService);
  readonly i18n = inject(WaterI18nService);
  readonly whenText = whenText;
  readonly minutesText = minutesText;
  readonly plural = plural;
  readonly statuses = [{ value: '', label: 'Any' }, { value: 'OPEN', label: 'Going on' }, { value: 'CLOSED', label: 'Fixed' }];
  readonly notice = signal<PtxOutcome | null>(null);
  readonly hints = signal<WaterIncidentHint[]>([]);
  readonly opened = signal('');
  readonly raising = signal<{ hint: WaterIncidentHint | null } | null>(null);
  readonly list = new PtxRegister<WaterIncident>((q) => this.water.get<Page<WaterIncident>>('/incidents', q), { status: '' }, { status: (v) => this.statuses.find((o) => o.value === v)?.label || v });

  ngOnInit(): void {
    this.refresh();
  }

  get canManage(): boolean {
    return this.access.permissions.includes('incident.manage');
  }

  where(i: WaterIncident): string {
    if (i.areas?.length) return i.areas.length > 2 ? `${i.areas[0].name} and ${i.areas.length - 1} more` : i.areas.map((a) => a.name).join(' and ');
    return i.wards.length === 1 ? `Ward ${i.wards[0].wardNumber} · ${i.wards[0].wardName}` : wardsText(i.wards.map((w) => w.wardNumber));
  }

  refresh(): void {
    this.list.load();
    if (this.canManage) this.water.get<WaterIncidentHint[]>('/incidents/suggested').subscribe({ next: (h) => this.hints.set(h), error: () => this.hints.set([]) });
  }

  raised(done: { incidentNo: string; told: number; joined: number } | null): void {
    this.raising.set(null);
    if (!done) return;
    this.notice.set({ tone: 'ok', text: `${done.incidentNo} is raised. ${plural(done.told, 'person is', 'people are')} told by SMS, and ${plural(done.joined, 'call is', 'calls are')} joined to it.` });
    this.refresh();
    this.opened.set(done.incidentNo);
  }
}
