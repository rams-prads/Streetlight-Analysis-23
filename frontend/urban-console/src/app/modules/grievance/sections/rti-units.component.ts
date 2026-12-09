import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { GrvAccess, RtiSetup, RtiUnit } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { PJ_UI } from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { RtiUnitEditComponent } from '../parts/rti-unit-edit.component';

/**
 * RTI units and their officers (GRV-G21, G23), kept by the RTI cell: each part of the corporation that answers applications,
 * its PIO, assistant PIOs and first appellate authority. A row opens the record panel to change them.
 */
@Component({
  selector: 'app-rti-units',
  standalone: true,
  imports: [...PJ_UI, PtxOutcomeComponent, RtiUnitEditComponent],
  template: `
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    @if (failed()) {
      <pj-error-state heading="We could not load the RTI units" (retry)="load()" />
    } @else {
      <div class="pj-table-wrap">
        <table class="pj-table" [attr.aria-busy]="!setup()">
          <caption class="pj-sr-only">RTI units, {{ units().length }}</caption>
          <thead><tr><th scope="col">Unit</th><th scope="col">PIO</th><th scope="col" class="pj-col-md">Assistant PIOs</th><th scope="col" class="pj-col-lg">Appellate authority</th></tr></thead>
          @if (!setup()) {
            <tbody pjSkeletonRows [rows]="6" [columns]="4" [hideFrom]="{ md: [2], lg: [3] }"></tbody>
          } @else {
            <tbody>
              @for (u of units(); track u.code) {
                <tr class="pj-row" [class.selected]="picked()?.code === u.code">
                  <td><button type="button" class="pj-row-link" (click)="picked.set(u)">{{ i18n.name(u) }}</button>
                    <span class="pj-cell-sub">{{ u.isActive ? u.subjectsEn : 'Not taking applications' }}</span></td>
                  <td>{{ u.pio?.name || '–' }}</td>
                  <td class="pj-col-md">{{ apioNames(u) || '–' }}</td>
                  <td class="pj-col-lg">{{ u.appellate?.name || '–' }}</td>
                </tr>
              }
            </tbody>
          }
        </table>
      </div>
      <p class="ptx-muted">Placeholders until the corporation confirms who holds each post. The Section 4(1)(b)(xvi) item lists them for the public.</p>
    }
    <pj-side-panel [open]="!!picked()" [heading]="picked() ? i18n.name(picked()!) : ''" (closed)="picked.set(null)">
      @if (picked(); as u) { <app-rti-unit-edit [unit]="u" [people]="people()" (saved)="saved($event)" /> }
    </pj-side-panel>
  `,
})
export class RtiUnitsComponent implements OnInit {
  @Input() access!: GrvAccess;
  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly setup = signal<RtiSetup | null>(null);
  readonly failed = signal(false);
  readonly notice = signal<PtxOutcome | null>(null);
  readonly picked = signal<RtiUnit | null>(null);
  readonly units = computed(() => this.setup()?.units ?? []);

  /** Everyone already named somewhere in Grievances or RTI, for the suggestions. */
  readonly people = computed(() => {
    const seen = new Map<string, string>();
    const add = (p: { username: string; name: string } | null | undefined) => { if (p?.username) seen.set(p.username, p.name); };
    for (const d of this.access.departments) { add(d.officer); (d.field || []).forEach(add); (d.escalation || []).forEach(add); }
    for (const u of this.units()) { add(u.pio); (u.apio || []).forEach(add); add(u.appellate); }
    return [...seen].map(([username, name]) => ({ username, name })).sort((a, b) => a.name.localeCompare(b.name));
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.grv.get<RtiSetup>('/rti/setup').subscribe({ next: (s) => this.setup.set(s), error: () => this.failed.set(true) });
  }

  apioNames(u: RtiUnit): string {
    return (u.apio || []).filter(Boolean).map((p) => p!.name).join(', ');
  }

  saved(u: RtiUnit): void {
    this.notice.set({ tone: 'ok', text: `${u.nameEn} saved. New applications go to ${u.pio?.name || 'the PIO'}.` });
    this.picked.set(null);
    this.load();
  }
}
