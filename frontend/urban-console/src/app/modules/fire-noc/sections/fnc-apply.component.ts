import { Component, OnDestroy, OnInit, inject, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FncService } from '../../../core/services/fnc.service';
import { PJ_UI } from '../../../shared/ui';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { FncApplication, FncCheck, FncSetup, GRADE_VAR, KINDS, errorText, gradeText, kindText, rupees } from '../fnc-utils';

interface Preview {
  riskScore: number; riskGrade: string; riskReasons: { text: string; points: number }[]; fee: number; feeBasis?: string; checklist: FncCheck[]; validityYears: number;
  nocRequired?: boolean; applicabilityReason?: string; issuingAuthority?: string;
}

interface Part { part: string; usageCode: string | null; sqm: number }

const KIND_ICON: { [k: string]: string } = {
  PROVISIONAL: 'ri-draft-line', FINAL: 'ri-building-2-line', RENEWAL: 'ri-refresh-line', ESTABLISHMENT: 'ri-store-2-line', EVENT: 'ri-tent-line',
};
const KIND_SUB: { [k: string]: string } = {
  PROVISIONAL: 'Before building starts, with the plans', FINAL: 'Before people move in', RENEWAL: 'An NOC about to expire', ESTABLISHMENT: 'One business inside a building', EVENT: 'Pandal, fair or temporary stage',
};

/**
 * Apply for a Fire NOC (FNC-N03..N06). As the building is described, the risk grade (FNC-N02), the fee (FNC-N09) and the safety
 * checklist it will be inspected against (FNC-N07) show alongside, so the applicant knows what to expect before sending it.
 */
@Component({
  selector: 'app-fnc-apply',
  standalone: true,
  imports: [FormsModule, ...PJ_UI, IconComponent],
  template: `
    @if (sent(); as a) {
      <section class="fnc-sent ptx-home-panel">
        <span class="fnc-sent-icon"><app-icon name="ri-checkbox-circle-line" [size]="40"></app-icon></span>
        <h2>Application {{ a.appNo }} received</h2>
        <p>{{ a.buildingName }} is graded <strong>{{ gradeText(a.riskGrade).toLowerCase() }} risk</strong>. Pay the fee of {{ rupees(a.fee) }} to send it to the fire cell.</p>
        <div class="pj-btn-row">
          <button type="button" class="pj-btn pj-btn-main" (click)="navigate.emit('applications')">Pay and follow it</button>
          <button type="button" class="pj-btn pj-btn-tertiary" (click)="reset()">Apply for another</button>
        </div>
      </section>
    } @else {
      <div class="fnc-apply">
        <form class="fnc-apply-form" (ngSubmit)="send()" #f="ngForm">
          <section class="ptx-home-panel">
            <h2 class="fnc-sub">What do you need?</h2>
            <div class="fnc-kinds" role="radiogroup" aria-label="Kind of Fire NOC">
              @for (k of kinds; track k) {
                <button type="button" role="radio" class="fnc-kind" [class.on]="m.kind === k" [attr.aria-checked]="m.kind === k" (click)="setKind(k)">
                  <app-icon [name]="kindIcon(k)" [size]="22"></app-icon><strong>{{ kindText(k) }}</strong><span>{{ kindSub(k) }}</span>
                </button>
              }
            </div>
          </section>

          <section class="ptx-home-panel">
            <h2 class="fnc-sub">{{ m.kind === 'EVENT' ? 'The event' : m.kind === 'ESTABLISHMENT' ? 'The establishment and its building' : 'The building' }}</h2>
            @if (m.kind === 'ESTABLISHMENT') {
              <div class="wtr-form-grid">
                <pj-field label="Kind of establishment"><select class="pj-input" name="ek" [(ngModel)]="e.kind" (ngModelChange)="establishmentChanged()" required><option value="" disabled>Choose</option>@for (k of setup()?.establishments || []; track k.code) { <option [value]="k.code">{{ k.en }}</option> }</select></pj-field>
                <pj-field label="Which part of the building" [hint]="parts().length ? 'Choose one, or type it' : 'For example: ground floor, shops 3 to 6'"><input class="pj-input" name="ep" list="fnc-parts" maxlength="150" autocomplete="off" [(ngModel)]="e.part" (ngModelChange)="partChanged()" required minlength="2" /><datalist id="fnc-parts">@for (p of parts(); track p.part) { <option [value]="p.part">{{ p.sqm }} sq m</option> }</datalist></pj-field>
                @if (beds()) { <pj-field label="Number of beds"><input class="pj-input short" type="number" name="eb" min="0" [(ngModel)]="e.beds" (ngModelChange)="establishmentChanged()" required /></pj-field> }
                <pj-field label="Trade licence number (optional)" hint="Its owner then need not give the NOC again"><input class="pj-input" name="el" maxlength="30" [(ngModel)]="e.licenceNo" /></pj-field>
              </div>
              @if (needed(); as n) { <div class="ptx-alert" [class.ok]="!n.needed" role="status"><strong>{{ n.needed ? 'A Fire NOC is needed.' : 'No Fire NOC is needed.' }}</strong> {{ n.why }}.</div> }
            }
            <div class="wtr-form-grid">
              <pj-field [label]="m.kind === 'EVENT' ? 'Name of the event' : m.kind === 'ESTABLISHMENT' ? 'Name of the establishment' : 'Name of the building'"><input class="pj-input" name="bn" [(ngModel)]="m.buildingName" required minlength="3" /></pj-field>
              @if (m.kind !== 'ESTABLISHMENT') {
                <pj-field label="Kind of use">
                  <select class="pj-input" name="occ" [(ngModel)]="m.occupancy" (ngModelChange)="changed()" required>
                    @for (o of setup()?.occupancies || []; track o.code) { <option [value]="o.code">{{ o.en }}</option> }
                  </select>
                </pj-field>
              }
              <pj-field label="Address"><input class="pj-input" name="addr" [(ngModel)]="m.address" required minlength="5" /></pj-field>
              <pj-field label="Ward (optional)"><input class="pj-input short" type="number" name="ward" min="1" [(ngModel)]="m.wardNo" /></pj-field>
              <pj-field label="Property tax number, UPIN (optional)"><input class="pj-input" name="upin" maxlength="40" [(ngModel)]="m.propertyUpin" (change)="findParts()" /></pj-field>
              <pj-field label="Height (m)" [hint]="m.kind === 'ESTABLISHMENT' ? 'Of the whole building' : ''"><input class="pj-input short" type="number" name="h" min="0" step="any" [(ngModel)]="m.heightM" (ngModelChange)="changed()" required /></pj-field>
              <pj-field label="Floors"><input class="pj-input short" type="number" name="fl" min="1" [(ngModel)]="m.floors" required /></pj-field>
              <pj-field label="Built-up area (sq m)" [hint]="m.kind === 'ESTABLISHMENT' ? 'Only the part you use' : 'Total of all floors, parking cellars included'"><input class="pj-input short" type="number" name="area" min="1" step="any" [(ngModel)]="m.builtUpSqm" (ngModelChange)="changed()" required /></pj-field>
              <pj-field label="Most people inside at once"><input class="pj-input short" type="number" name="occ2" min="0" [(ngModel)]="m.occupants" (ngModelChange)="changed()" required /></pj-field>
            </div>
            <pj-field label="Hazardous material stored (leave empty if none)" hint="For example gas cylinders, fuel, chemicals or fireworks">
              <input class="pj-input" name="haz" [(ngModel)]="m.hazardousStorage" (ngModelChange)="changed()" />
            </pj-field>
            @if (m.kind === 'EVENT') {
              <div class="wtr-form-grid">
                <pj-field label="Starts"><input class="pj-input" type="datetime-local" name="ef" [(ngModel)]="m.eventFrom" required /></pj-field>
                <pj-field label="Ends"><input class="pj-input" type="datetime-local" name="et" [(ngModel)]="m.eventTo" required /></pj-field>
              </div>
            }
          </section>

          <section class="ptx-home-panel">
            <h2 class="fnc-sub">Who is applying</h2>
            <div class="wtr-form-grid">
              <pj-field label="Name of the owner, firm or organiser"><input class="pj-input" name="an" [(ngModel)]="m.applicantName" required minlength="2" /></pj-field>
              <pj-field label="Mobile number" hint="10 digits"><input class="pj-input" name="mob" inputmode="numeric" pattern="[6-9][0-9]{9}" [(ngModel)]="m.applicantMobile" /></pj-field>
            </div>
            @if (error()) { <div class="ptx-alert error" role="alert">{{ error() }}</div> }
            <div class="pj-btn-row"><button type="submit" class="pj-btn pj-btn-main" [disabled]="f.invalid || sending() || needed()?.needed === false">Send the application</button></div>
          </section>
        </form>

        <aside class="fnc-preview" aria-live="polite" aria-label="Risk grade, fee and checklist">
          <div class="fnc-preview-card" [style.--g]="p() ? 'var(' + gradeVar(p()!.riskGrade) + ')' : 'var(--pj-line)'">
            <span class="fnc-preview-kicker">Your risk grade</span>
            @if (p(); as x) {
              <div class="fnc-preview-grade"><strong>{{ gradeText(x.riskGrade) }}</strong><span>{{ x.riskScore }} points</span></div>
              <div class="fnc-meter"><i [style.width.%]="meter(x.riskScore)"></i></div>
              <ul class="fnc-reasons">
                @for (r of x.riskReasons; track r.text) { <li><span>{{ r.text }}</span><strong>+{{ r.points }}</strong></li> }
              </ul>
              <dl class="fnc-mini">
                <div><dt>Fee</dt><dd>{{ rupees(x.fee) }}</dd>@if (x.feeBasis) { <span class="fnc-fee-basis">{{ x.feeBasis }}</span> }</div>
                <div><dt>Valid for</dt><dd>{{ m.kind === 'EVENT' ? 'the event' : x.validityYears + (x.validityYears === 1 ? ' year' : ' years') }}</dd></div>
              </dl>
              @if (x.applicabilityReason) {
                <p class="fnc-fee-basis">{{ x.nocRequired === false ? 'A NOC may not be needed: ' : '' }}{{ x.applicabilityReason }}. Issued by the {{ x.issuingAuthority }}.</p>
              }
              <h3 class="fnc-sub">The inspector will check</h3>
              <ul class="fnc-checks compact">
                @for (c of x.checklist; track c.code) { <li><span class="fnc-check-mark" aria-hidden="true">✓</span><span>{{ c.en }}</span></li> }
              </ul>
            } @else {
              <p class="ptx-muted">Describe the building to see its grade, fee and checklist.</p>
            }
          </div>
        </aside>
      </div>
    }
  `,
})
export class FncApplyComponent implements OnInit, OnDestroy {
  readonly navigate = output<string>();
  private fnc = inject(FncService);
  readonly setup = signal<FncSetup | null>(null);
  readonly p = signal<Preview | null>(null);
  readonly sent = signal<FncApplication | null>(null);
  readonly sending = signal(false);
  readonly error = signal('');
  readonly kinds = KINDS;
  readonly kindText = kindText;
  readonly gradeText = gradeText;
  readonly rupees = rupees;
  private timer?: ReturnType<typeof setTimeout>;
  m: any = this.blank();
  e: { kind: string; part: string; beds: number | null; licenceNo: string } = { kind: '', part: '', beds: null, licenceNo: '' };
  readonly parts = signal<Part[]>([]);
  readonly needed = signal<{ needed: boolean; why: string } | null>(null);

  ngOnInit(): void {
    this.fnc.get<FncSetup>('/setup').subscribe({ next: (s) => { this.setup.set(s); this.changed(); } });
  }

  ngOnDestroy(): void {
    if (this.timer) clearTimeout(this.timer);
  }

  private blank(): any {
    return { kind: 'FINAL', buildingName: '', occupancy: 'COMMERCIAL', address: '', wardNo: null, propertyUpin: '', heightM: 12, floors: 3, builtUpSqm: 1500,
      occupants: 200, hazardousStorage: '', eventFrom: '', eventTo: '', applicantName: '', applicantMobile: '' };
  }

  kindIcon(k: string): string {
    return KIND_ICON[k];
  }

  kindSub(k: string): string {
    return KIND_SUB[k];
  }

  gradeVar(g: string): string {
    return GRADE_VAR[g];
  }

  meter(score: number): number {
    return Math.min(100, (score / 120) * 100);
  }

  setKind(k: string): void {
    this.m.kind = k;
    if (k === 'EVENT') this.m.occupancy = 'EVENT';
    else if (this.m.occupancy === 'EVENT') this.m.occupancy = 'COMMERCIAL';
    this.needed.set(null);
    this.changed();
    this.findParts();
  }

  beds(): boolean {
    return !!this.setup()?.establishments?.find((k) => k.code === this.e.kind)?.beds;
  }

  establishmentChanged(): void {
    this.m.occupancy = this.setup()?.establishments?.find((k) => k.code === this.e.kind)?.occupancy || this.m.occupancy;
    this.changed();
  }

  /** The parts Property Tax knows in this building, to choose from instead of typing. */
  findParts(): void {
    const upin = (this.m.propertyUpin || '').trim();
    this.parts.set([]);
    if (this.m.kind !== 'ESTABLISHMENT' || upin.length < 3) return;
    this.fnc.get<{ address: string; floors: number; parts: Part[] }>('/establishments/parts', { upin }).subscribe({ next: (r) => { this.parts.set(r.parts); this.m.address ||= r.address; this.m.floors = r.floors || this.m.floors; }, error: () => undefined });
  }

  partChanged(): void {
    const part = this.parts().find((p) => p.part === this.e.part);
    if (!part?.sqm) return;
    this.m.builtUpSqm = part.sqm;
    this.changed();
  }

  /** Whether an establishment of this kind and size needs a NOC at all. */
  private checkNeed(): void {
    if (this.m.kind !== 'ESTABLISHMENT' || !this.e.kind || (this.beds() && this.e.beds == null)) return this.needed.set(null);
    this.fnc.get<{ needed: boolean; why: string }>('/establishments/check', { kind: this.e.kind, beds: this.beds() ? this.e.beds : null, heightM: Number(this.m.heightM) || 0, sqm: Number(this.m.builtUpSqm) || 0 }).subscribe({ next: (n) => this.needed.set(n), error: () => this.needed.set(null) });
  }

  changed(): void {
    if (this.timer) clearTimeout(this.timer);
    this.timer = setTimeout(() => {
      this.checkNeed();
      this.fnc.post<Preview>('/preview', this.body(true)).subscribe({ next: (x) => this.p.set(x), error: () => this.p.set(null) });
    }, 250);
  }

  private body(preview = false): any {
    const m = this.m;
    return {
      kind: m.kind, buildingName: preview ? m.buildingName || 'Preview' : m.buildingName, address: preview ? m.address || 'Preview' : m.address,
      wardNo: m.wardNo || null, propertyUpin: (m.propertyUpin || '').trim() || null, occupancy: m.occupancy, heightM: Number(m.heightM) || 0, floors: Number(m.floors) || 1,
      builtUpSqm: Number(m.builtUpSqm) || 1, occupants: Number(m.occupants) || 0, hazardousStorage: m.hazardousStorage || null,
      eventFrom: m.eventFrom ? new Date(m.eventFrom).toISOString() : null, eventTo: m.eventTo ? new Date(m.eventTo).toISOString() : null,
      applicantName: preview ? m.applicantName || 'Preview' : m.applicantName, applicantMobile: m.applicantMobile || null,
      ...(m.kind === 'ESTABLISHMENT' && !preview ? { establishment: { kind: this.e.kind, part: this.e.part.trim(), usageCode: this.parts().find((p) => p.part === this.e.part)?.usageCode || null, beds: this.beds() ? this.e.beds : null, licenceNo: this.e.licenceNo.trim() || null } } : {}),
    };
  }

  send(): void {
    this.sending.set(true);
    this.error.set('');
    this.fnc.post<FncApplication>('/applications', this.body()).subscribe({
      next: (a) => {
        this.sending.set(false);
        this.sent.set(a);
      },
      error: (e) => {
        this.sending.set(false);
        this.error.set(errorText(e));
      },
    });
  }

  reset(): void {
    this.m = this.blank();
    this.e = { kind: '', part: '', beds: null, licenceNo: '' };
    this.needed.set(null);
    this.sent.set(null);
    this.changed();
  }
}
