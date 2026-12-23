import { Component, OnInit, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Observable } from 'rxjs';
import { WaterIncident } from '../../../../core/models/water.model';
import { WaterService } from '../../../../core/services/water.service';
import { FieldComponent, TagComponent } from '../../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../../property-tax/shared/ptx-register';
import { localInput, minutesText, plural, whenText } from '../../call-utils';
import { compressPhoto, dataUrlToBlob, errorText } from '../../water-utils';
import { WaterPhotoComponent } from '../water-photo.component';

/** One area incident: what was sent and to how many, the calls in it, a new message, and closing it with the cause (SRS WTR-FR-030). */
@Component({
  selector: 'app-water-incident-drawer',
  standalone: true,
  imports: [FormsModule, FieldComponent, TagComponent, PtxOutcomeComponent, WaterPhotoComponent],
  template: `
    <div class="wtr-drawer-backdrop" (click)="close()"></div>
    <aside class="wtr-drawer" role="dialog" aria-modal="true" [attr.aria-label]="'Incident ' + incidentNo()" (keydown.escape)="close()">
      <div class="wtr-drawer-head">
        <div><h2>{{ i()?.title || incidentNo() }}</h2><span class="pj-cell-sub">{{ incidentNo() }}</span>
          @if (i(); as x) { <span class="wtr-drawer-tags"><pj-tag [tone]="x.status === 'CLOSED' ? 'done' : x.etaPassed ? 'problem' : 'pending'">{{ x.status === 'CLOSED' ? 'Fixed' : x.etaPassed ? 'Past its time' : 'Going on' }}</pj-tag></span> }
        </div>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="close()" [disabled]="busy()">Close</button>
      </div>
      <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
      @if (failed()) { <div class="ptx-alert error">{{ failed() }} <button type="button" class="pj-btn pj-btn-tertiary" (click)="load()">Try again</button></div> }
      @if (i(); as x) {
        <dl class="wtr-kv ptx-home-panel wtr-section">
          <div><dt>What</dt><dd>{{ x.callNameEn }}</dd></div>
          @if (x.areas?.length) { <div><dt>Zones and DMAs</dt><dd>@for (a of x.areas; track a.id; let last = $last) { {{ a.name }}{{ last ? '' : ', ' }} }</dd></div> }
          @if (x.sampleNo) { <div><dt>Failed water sample</dt><dd><span class="pj-mono">{{ x.sampleNo }}</span><span class="ptx-cell-note">It can be closed once the point is tested again and is safe</span></dd></div> }
          <div><dt>Wards</dt><dd>@for (w of x.wards; track w.wardNumber; let last = $last) { {{ w.wardNumber }} · {{ w.wardName }}{{ last ? '' : ', ' }} }</dd></div>
          <div><dt>Started</dt><dd>{{ whenText(x.startedAt) }}<span class="ptx-cell-note">Raised by {{ x.raisedBy }}</span></dd></div>
          @if (x.status === 'OPEN') {
            <div><dt>Expected to be fixed by</dt><dd [class.wtr-late]="x.etaPassed">{{ whenText(x.etaAt) }}</dd></div>
          } @else {
            <div><dt>Fixed</dt><dd>{{ whenText(x.restoredAt) }}<span class="ptx-cell-note">After {{ minutesText(x.minutes) }}, {{ x.withinFirstEta ? 'within the time first given' : 'later than the time first given, ' + whenText(x.firstEtaAt) }}</span></dd></div>
            <div><dt>Cause</dt><dd>{{ x.cause }}</dd></div>
            <div><dt>What was done</dt><dd>{{ x.closingNote }}<span class="ptx-cell-note">Closed by {{ x.closedBy }}</span></dd></div>
          }
          <div><dt>Calls</dt><dd>{{ plural(x.calls, 'call') }}@if (x.status === 'OPEN') {, {{ x.openCalls }} open }</dd></div>
        </dl>
        @if (x.photoRef) { <section class="ptx-home-panel wtr-section"><h3 class="wtr-block-title">Photo of the work done</h3><div class="wtr-photos"><app-water-photo [ref]="x.photoRef" alt="The work done" /></div></section> }

        @if (canManage() && x.status === 'OPEN') {
          <section class="ptx-home-panel wtr-section" aria-labelledby="inc-act">
            <h3 id="inc-act" class="wtr-block-title">What would you like to do?</h3>
            <div class="wtr-choices" role="group">
              <button type="button" class="pj-btn" [class.pj-btn-main]="mode() === 'update'" [class.pj-btn-secondary]="mode() !== 'update'" [attr.aria-pressed]="mode() === 'update'" (click)="choose('update')">Tell people more</button>
              <button type="button" class="pj-btn" [class.pj-btn-main]="mode() === 'close'" [class.pj-btn-secondary]="mode() !== 'close'" [attr.aria-pressed]="mode() === 'close'" (click)="choose('close')">It is fixed</button>
            </div>
            @if (mode() === 'update') {
              <div class="wtr-inline-form">
                <pj-field label="Message" hint="Sent by SMS to everyone in the area" [error]="err('note')"><textarea class="pj-input" rows="2" maxlength="300" [(ngModel)]="f.note"></textarea></pj-field>
                <pj-field label="New time it should be fixed by" hint="Leave empty to keep the time" [optional]="true" [error]="err('eta')"><input class="pj-input" type="datetime-local" [(ngModel)]="f.eta" /></pj-field>
                <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="update()" [disabled]="busy()">Send it</button><button type="button" class="pj-btn pj-btn-tertiary" (click)="choose('')">Cancel</button></div>
              </div>
            }
            @if (mode() === 'close') {
              <div class="wtr-inline-form">
                <pj-field label="Cause" [error]="err('cause')"><textarea class="pj-input" rows="2" maxlength="1000" [(ngModel)]="f.cause"></textarea></pj-field>
                <pj-field label="What was done" hint="Everyone in the area reads it" [error]="err('note')"><textarea class="pj-input" rows="2" maxlength="300" [(ngModel)]="f.note"></textarea></pj-field>
                <pj-field label="When it was fixed" [error]="err('restored')"><input class="pj-input" type="datetime-local" [(ngModel)]="f.restored" /></pj-field>
                <pj-field label="Photo of the work done" [hint]="uploading() ? 'Adding the photo…' : f.photoRef ? 'Photo added' : ''" [error]="err('photo')"><input class="pj-input" type="file" accept="image/*" capture="environment" (change)="attach($event)" /></pj-field>
                @if (x.openCalls) { <label class="pj-choice"><input type="checkbox" [(ngModel)]="f.closeCalls" /><span>Close its {{ plural(x.openCalls, 'open call') }} too</span></label> }
                <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="finish()" [disabled]="busy() || uploading()">Close the incident</button><button type="button" class="pj-btn pj-btn-tertiary" (click)="choose('')">Cancel</button></div>
              </div>
            }
          </section>
        }

        <section class="ptx-home-panel wtr-section" aria-labelledby="inc-sent">
          <h3 id="inc-sent" class="wtr-block-title">What people were told</h3>
          <ol class="wtr-history">
            @for (u of x.updates; track $index) {
              <li><span class="ptx-cell-note">{{ whenText(u.at) }} · {{ u.by }} · {{ plural(u.told, 'person', 'people') }} told</span>{{ { RAISED: 'Raised', UPDATE: 'Update', CLOSED: 'Fixed' }[u.kind] }}@if (u.note) {: {{ u.note }} }@if (u.etaAt) { <span class="ptx-cell-note">Expected to be fixed by {{ whenText(u.etaAt) }}</span> }</li>
            }
          </ol>
        </section>

        <section class="ptx-home-panel wtr-section" aria-labelledby="inc-calls">
          <h3 id="inc-calls" class="wtr-block-title">Calls in it</h3>
          @if (x.callList?.length) {
            <ul class="wtr-lines">
              @for (c of x.callList; track c.complaintNo) {
                <li><span><b class="pj-mono">{{ c.complaintNo }}</b><span class="ptx-cell-note">{{ c.address || 'Address not given' }}, {{ whenText(c.createdAt) }}@if (c.ticketNo) {, from Grievance {{ c.ticketNo }} }</span></span>
                  <span>{{ c.status === 'CLOSED' ? 'Closed' : 'Open' }}</span>
                  @if (canManage() && x.status === 'OPEN' && c.status !== 'CLOSED') { <button type="button" class="pj-btn pj-btn-tertiary" (click)="takeOut(c.complaintNo)" [disabled]="busy()" [attr.aria-label]="'Take out ' + c.complaintNo">Take out</button> }</li>
              }
            </ul>
          } @else { <p class="ptx-muted">No calls yet. New ones of this kind from this area join it by themselves.</p> }
          @if (canManage() && x.status === 'OPEN') {
            <div class="wtr-inline-form">
              <pj-field label="Add a call" hint="Its complaint number" [optional]="true"><input class="pj-input" [(ngModel)]="addNo" autocomplete="off" /></pj-field>
              <button type="button" class="pj-btn pj-btn-secondary wtr-fit" (click)="addCall()" [disabled]="busy() || !addNo.trim()">Add it</button>
            </div>
          }
        </section>
      } @else if (!failed()) { <p class="ptx-muted">Opening the incident…</p> }
    </aside>
  `,
})
export class WaterIncidentDrawerComponent implements OnInit {
  readonly incidentNo = input.required<string>();
  readonly canManage = input(false);
  readonly closed = output<void>();
  readonly changed = output<void>();
  private water = inject(WaterService);
  readonly whenText = whenText;
  readonly minutesText = minutesText;
  readonly plural = plural;
  readonly i = signal<WaterIncident | null>(null);
  readonly failed = signal('');
  readonly notice = signal<PtxOutcome | null>(null);
  readonly busy = signal(false);
  readonly uploading = signal(false);
  readonly mode = signal<'' | 'update' | 'close'>('');
  f: any = {};
  addNo = '';

  ngOnInit(): void {
    this.load();
  }

  private at(): string {
    return `/incidents/${encodeURIComponent(this.incidentNo())}`;
  }

  load(): void {
    this.failed.set('');
    this.water.get<WaterIncident>(this.at()).subscribe({ next: (x) => { this.i.set(x); this.choose(''); this.addNo = ''; }, error: (e) => this.failed.set(errorText(e)) });
  }

  choose(m: '' | 'update' | 'close'): void {
    this.mode.set(m);
    this.f = { note: '', eta: '', cause: '', restored: localInput(0), photoRef: '', closeCalls: true, tried: false };
  }

  private problem(): { field: string; text: string } | null {
    const f = this.f;
    if (this.mode() === 'close' && f.cause.trim().length < 5) return { field: 'cause', text: 'Write the cause (5 letters or more).' };
    if (f.note.trim().length < 5) return { field: 'note', text: 'Write a line for the people there (5 letters or more).' };
    if (this.mode() === 'update') return f.eta && new Date(f.eta) <= new Date() ? { field: 'eta', text: 'Give a time still to come.' } : null;
    if (!f.restored || new Date(f.restored) > new Date()) return { field: 'restored', text: 'Give the time it was fixed, not one still to come.' };
    return f.photoRef ? null : { field: 'photo', text: 'Attach a photo of the work done.' };
  }

  err(field: string): string {
    const p = this.f.tried ? this.problem() : null;
    return p?.field === field ? p.text : '';
  }

  async attach(ev: Event): Promise<void> {
    const el = ev.target as HTMLInputElement;
    const file = el.files?.[0];
    if (!file) return;
    this.uploading.set(true);
    const failed = (text: string) => { this.uploading.set(false); el.value = ''; this.notice.set({ tone: 'error', text: `The photo was not added: ${text}` }); };
    try {
      this.water.upload(dataUrlToBlob(await compressPhoto(file)), 'photo.jpg').subscribe({ next: (r) => { this.f.photoRef = r.ref; this.uploading.set(false); }, error: (e) => failed(errorText(e)) });
    } catch (e: any) {
      failed(e?.message || 'it could not be read.');
    }
  }

  update(): void {
    this.f.tried = true;
    if (this.problem()) return;
    this.send(this.water.post(`${this.at()}/updates`, { note: this.f.note.trim(), etaAt: this.f.eta ? new Date(this.f.eta).toISOString() : null }));
  }

  finish(): void {
    this.f.tried = true;
    if (this.problem()) return;
    const f = this.f;
    this.send(this.water.post(`${this.at()}/close`, { cause: f.cause.trim(), note: f.note.trim(), photoRef: f.photoRef, restoredAt: new Date(f.restored).toISOString(), closeCalls: f.closeCalls }));
  }

  takeOut(no: string): void {
    this.send(this.water.delete(`${this.at()}/calls/${encodeURIComponent(no)}`));
  }

  addCall(): void {
    this.send(this.water.post(`${this.at()}/calls`, { complaintNos: [this.addNo.trim().toUpperCase()] }));
  }

  private send(call: Observable<any>): void {
    this.busy.set(true);
    call.subscribe({
      next: (r) => { this.busy.set(false); this.notice.set({ tone: 'ok', text: `${r.message}.` }); this.changed.emit(); this.load(); },
      error: (e) => { this.busy.set(false); this.notice.set({ tone: 'error', text: `Nothing was changed: ${errorText(e)}` }); },
    });
  }

  close(): void {
    if (!this.busy()) this.closed.emit();
  }
}
