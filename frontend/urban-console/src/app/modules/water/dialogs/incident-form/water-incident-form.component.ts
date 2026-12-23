import { Component, HostListener, OnInit, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Page } from '../../../../core/models/ptx.model';
import { WaterAccess, WaterCallType, WaterIncidentHint } from '../../../../core/models/water.model';
import { WaterService } from '../../../../core/services/water.service';
import { ErrorSummaryComponent, FieldComponent, MiniMapComponent, PjFormError } from '../../../../shared/ui';
import { localInput, plural } from '../../call-utils';
import { errorText } from '../../water-utils';
import { WaterAreaPickComponent } from '../water-area-pick.component';
import { WaterWardPickComponent } from '../water-ward-pick.component';

/** Raise one record for a problem in an area; everyone with a connection there is told by when it should be over (SRS WTR-FR-030). */
@Component({
  selector: 'app-water-incident-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, ErrorSummaryComponent, MiniMapComponent, WaterAreaPickComponent, WaterWardPickComponent],
  template: `
    <div class="ptx-modal-backdrop" (click)="cancel()"></div>
    <section class="ptx-modal" role="dialog" aria-modal="true" aria-labelledby="inc-title-h">
      <div class="ptx-modal-head"><h2 id="inc-title-h">Raise an incident</h2></div>
      <div class="ptx-modal-body">
        <form class="ptx-modal-form" (submit)="$event.preventDefault(); save()" novalidate>
          <pj-error-summary [errors]="errors()" />
          @if (hint(); as h) { <p class="pj-citizen-note">{{ plural(h.calls, 'call') }} from {{ h.dma ? h.dma.name : 'ward ' + h.wardNumber }} will be joined to it.</p> }
          <div class="wtr-form-grid">
            <pj-field label="What has happened" [error]="err('inc-kind')">
              <select id="inc-kind" class="pj-input" name="kind" [(ngModel)]="f.callCode"><option value="">Choose</option>@for (t of types(); track t.code) { <option [value]="t.code">{{ t.nameEn }}</option> }</select>
            </pj-field>
            <pj-field label="Expected to be fixed by" [error]="err('inc-eta')"><input id="inc-eta" class="pj-input" type="datetime-local" name="eta" [(ngModel)]="f.eta" /></pj-field>
          </div>
          <pj-field label="In one line, as people will read it" hint="For example: Burst main near the bus stand, no water in the area" [error]="err('inc-title')"><input id="inc-title" class="pj-input" name="title" maxlength="200" [(ngModel)]="f.title" autocomplete="off" /></pj-field>
          <pj-field label="Zones and DMAs without service" hint="Everyone with a connection there gets an SMS" [error]="err('inc-areas')"><app-water-area-pick fieldId="inc-areas" [(value)]="f.areaIds" /></pj-field>
          <pj-field label="Whole wards without service" hint="When it is wider than the DMAs, or they are not drawn yet" [optional]="true"><app-water-ward-pick fieldId="inc-wards" [wards]="access().wards" [(value)]="f.wardIds" /></pj-field>
          <pj-field label="What people should do" hint="For example: tankers come at 6 pm" [optional]="true"><input class="pj-input" name="note" maxlength="300" [(ngModel)]="f.note" autocomplete="off" /></pj-field>
          <pj-field label="Started at" [optional]="true" [error]="err('inc-start')"><input id="inc-start" class="pj-input" type="datetime-local" name="started" [(ngModel)]="f.started" /></pj-field>
          <pj-field label="Where the fault is" [optional]="true" [hint]="f.latitude != null ? 'Marked.' : 'Click the map'">
            <pj-mini-map [picking]="true" [lat]="null" [lng]="null" label="Map of where the fault is" pickHint="Click the map where the fault is." (picked)="f.latitude = $event.lat; f.longitude = $event.lng" />
          </pj-field>
        </form>
      </div>
      <div class="ptx-modal-foot pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="save()" [disabled]="busy()" [attr.aria-busy]="busy()">Raise it and tell everyone</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="cancel()" [disabled]="busy()">Go back</button>
      </div>
    </section>
  `,
})
export class WaterIncidentFormComponent implements OnInit {
  readonly access = input.required<WaterAccess>();
  readonly hint = input<WaterIncidentHint | null>(null);
  readonly closed = output<{ incidentNo: string; told: number; joined: number } | null>();
  private water = inject(WaterService);
  readonly plural = plural;
  readonly types = signal<WaterCallType[]>([]);
  readonly errors = signal<PjFormError[]>([]);
  readonly busy = signal(false);
  f: any = { callCode: '', title: '', wardIds: [], areaIds: [], eta: localInput(4), started: '', note: '', latitude: null, longitude: null };

  ngOnInit(): void {
    const h = this.hint();
    this.water.get<Page<WaterCallType>>('/call-types', { active: true, limit: 100 }).subscribe({
      next: (p) => {
        this.types.set(p.items.filter((t) => t.areaWide));
        if (h) this.f.callCode = h.callCode;
      },
      error: (e) => this.errors.set([{ fieldId: 'inc-kind', text: `The list could not be loaded: ${errorText(e)}` }]),
    });
    if (h) Object.assign(this.f, { title: `${h.callNameEn} in ${h.dma ? h.dma.name : `ward ${h.wardNumber}, ${h.wardName}`}`, wardIds: h.dma ? [] : [h.wardId], areaIds: h.dma ? [h.dma.id] : [] });
  }

  @HostListener('document:keydown.escape')
  cancel(): void {
    if (!this.busy()) this.closed.emit(null);
  }

  err(id: string): string {
    return this.errors().find((e) => e.fieldId === id)?.text || '';
  }

  save(): void {
    const f = this.f;
    const list: PjFormError[] = [];
    if (!f.callCode) list.push({ fieldId: 'inc-kind', text: 'Choose what has happened' });
    if (!f.eta || new Date(f.eta) <= new Date()) list.push({ fieldId: 'inc-eta', text: 'Give a time still to come, by which it should be fixed' });
    if (f.title.trim().length < 5) list.push({ fieldId: 'inc-title', text: 'Say what happened in one line (5 letters or more)' });
    if (!f.wardIds.length && !f.areaIds.length) list.push({ fieldId: 'inc-areas', text: 'Choose at least one DMA, zone or ward' });
    if (f.started && new Date(f.started) > new Date()) list.push({ fieldId: 'inc-start', text: 'The start cannot be still to come' });
    this.errors.set(list);
    if (list.length) return;
    this.busy.set(true);
    this.water.post<{ incidentNo: string; told: number; joined: number }>('/incidents', {
      callCode: f.callCode, title: f.title.trim(), wardIds: f.wardIds, areaIds: f.areaIds, etaAt: new Date(f.eta).toISOString(), startedAt: f.started ? new Date(f.started).toISOString() : null,
      latitude: f.latitude, longitude: f.longitude, note: f.note.trim() || null, complaintNos: this.hint()?.complaintNos ?? [],
    }).subscribe({
      next: (r) => { this.busy.set(false); this.closed.emit(r); },
      error: (e) => { this.busy.set(false); this.errors.set([{ fieldId: 'inc-kind', text: `Not raised: ${errorText(e)}` }]); },
    });
  }
}
