import { Component, OnDestroy, OnInit, computed, inject, output, signal, viewChild } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { FormsModule } from '@angular/forms';
import { BpmService } from '../../../core/services/bpm.service';
import { PJ_UI } from '../../../shared/ui';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { BpmApplication, BpmCheck, BpmFeeLine, BpmNoc, BpmPlanning, BpmRule, BpmSetup, ROUTE_VAR, errorText, routeIcon, routeText, rupees } from '../bpm-utils';
import { BpmFact, FACT_LOOK, m3 } from '../bpm-site';
import { DRAWING_UNITS, DRAWN, BpmDrawing, BpmLargest, saveBlob } from '../bpm-drawing';
import { BpmDrawingComponent } from '../parts/bpm-drawing.component';
import { BpmPlaceComponent, BpmPlaceFacts } from './bpm-place.component';

interface Preview {
  route: string; routeWhy: string; scrutiny: BpmRule[]; scrutinyOk: boolean; nocs: BpmNoc[]; fee: number; feeLines: BpmFeeLine[];
  feesAreSample: boolean; rulesAreSample: boolean; checklist: BpmCheck[];
  planning?: BpmPlanning | null;
  facts?: BpmFact[]; rain?: { needed: boolean; needM3: number; rechargeM3: number }; waste?: { needed: boolean; tonnes: number }; rera?: string | null;
}

/**
 * Apply for building permission (BPM-B01..B05). As the plot and the building are described, the approval route (TS-bPASS), the
 * automatic plan check against the building rules, the NOCs other departments must give and the fees show alongside, so the
 * applicant can fix the plan before sending it. A plan that breaks a rule cannot be sent; an instant approval needs the owner's
 * self-certification.
 */
@Component({
  selector: 'app-bpm-apply',
  standalone: true,
  imports: [FormsModule, ...PJ_UI, IconComponent, BpmPlaceComponent, BpmDrawingComponent],
  template: `
    @if (sent(); as a) {
      <section class="fnc-sent ptx-home-panel">
        <span class="fnc-sent-icon"><app-icon name="ri-checkbox-circle-line" [size]="40"></app-icon></span>
        <h2>Application {{ a.appNo }} received</h2>
        <p>{{ a.projectName }} goes by <strong>{{ routeText(a.route).toLowerCase() }}</strong>.
          {{ staff() ? 'The owner signs' : 'Sign' }} the undertakings{{ staff() ? '' : ' with a code on your phone' }}, then the fee of {{ rupees(a.fee) }} is paid {{ a.route === 'SINGLE_WINDOW' ? 'and it goes for scrutiny and a site visit.' : 'and the permit is issued straight away.' }}</p>
        @if (p()?.rain?.needed || p()?.waste?.needed) { <p>{{ p()?.rain?.needed ? 'A rainwater design' : 'A building waste plan' }}{{ p()?.rain?.needed && p()?.waste?.needed ? ' and a building waste plan have' : ' has' }} to be sent as well. You find {{ p()?.rain?.needed && p()?.waste?.needed ? 'both forms' : 'the form' }} on the application.</p> }
        <div class="pj-btn-row">
          <button type="button" class="pj-btn pj-btn-main" (click)="navigate.emit(staff() ? 'application/' + a.appNo : 'mine')">{{ staff() ? 'Open the application' : 'Sign and pay' }}</button>
          <button type="button" class="pj-btn pj-btn-tertiary" (click)="reset()">Apply for another</button>
        </div>
      </section>
    } @else {
      <div class="fnc-apply">
        <form class="fnc-apply-form" (ngSubmit)="send()" #f="ngForm">
          <section class="ptx-home-panel">
            <h2 class="fnc-sub">The plot</h2>
            <app-bpm-place [use]="m.buildingUse" [useName]="useName()" [plotSqm]="plotAsked()" [offer]="!drawing()" (facts)="fill($event)" (largest)="startFrom($event)" />
            <div class="wtr-form-grid">
              <pj-field label="Name of the project"><input class="pj-input" name="pn" [(ngModel)]="m.projectName" required minlength="3" placeholder="For example Ravi Kumar residence" /></pj-field>
              <pj-field label="Address"><input class="pj-input" name="addr" [(ngModel)]="m.address" required minlength="5" /></pj-field>
              <pj-field label="Survey or plot number (optional)"><input class="pj-input" name="sv" [(ngModel)]="m.surveyNo" /></pj-field>
              <pj-field label="Property or land number (optional)" hint="From the property tax bill. The owner and the plot are then looked up"><input class="pj-input" name="land" maxlength="60" [(ngModel)]="m.landNo" (ngModelChange)="changed()" /></pj-field>
              <pj-field label="Ward (optional)"><input class="pj-input short" type="number" name="ward" min="1" [(ngModel)]="m.wardNo" /></pj-field>
              <pj-field label="Land-use zone" [hint]="sure().zone ? 'Taken from the city plan' : 'As in the master plan'">
                <select class="pj-input" name="zone" [disabled]="sure().zone" [(ngModel)]="m.zone" (ngModelChange)="changed()" required>
                  @for (z of setup()?.zones || []; track z.code) { <option [value]="z.code">{{ z.en }}</option> }
                </select>
              </pj-field>
              <pj-field label="Plot area (sq m)" [hint]="drawing() ? 'Measured on the drawing' : sqYd(m.plotSqm)"><input class="pj-input short" [disabled]="!!drawing()" type="number" name="plot" min="1" step="any" [(ngModel)]="m.plotSqm" (ngModelChange)="changed()" required /></pj-field>
              <pj-field label="Width of the road in front (m)" [hint]="sure().road ? 'Taken from the city plan' : ''"><input class="pj-input short" [disabled]="sure().road" type="number" name="road" min="1" step="any" [(ngModel)]="m.roadWidthM" (ngModelChange)="changed()" required /></pj-field>
            </div>
            <div class="pj-choices"><label class="pj-choice"><input type="checkbox" name="water" [(ngModel)]="m.nearWaterBody" (ngModelChange)="changed()" /><span>The plot is near a lake, tank or nala</span></label>
            <label class="pj-choice"><input type="checkbox" name="layout" [(ngModel)]="m.approvedLayout" (ngModelChange)="changed()" /><span>The plot is in an approved layout<small class="pj-choice-help">Tick this if it is. Otherwise a charge for open space is added</small></span></label></div>
          </section>

          <section class="ptx-home-panel">
            <h2 class="fnc-sub">The building</h2>
            <div class="bpm-draw">
              <input #pick type="file" hidden accept=".dxf,.dwg" (change)="read($any($event.target))" />
              @if (drawing(); as d) {
                <p class="bpm-draw-say"><app-icon name="ri-ruler-2-line" [size]="20"></app-icon><span><b>Measured from {{ d.fileName || 'your drawing' }}.</b> Compare it with your plan. The sizes below come from it; to change them, change the drawing and send it again.</span></p>
                <app-bpm-drawing [drawing]="d" [file]="false" />
                <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" [disabled]="reading()" (click)="pick.click()">{{ reading() ? 'Measuring…' : 'Send a new version' }}</button><button type="button" class="pj-btn pj-btn-tertiary" (click)="takeOff()">Take it off and type the sizes</button></div>
              } @else {
                <p class="bpm-draw-say"><app-icon name="ri-pencil-ruler-2-line" [size]="20"></app-icon><span><b>Do you have the plan as a drawing?</b> Send the DXF file and the sizes are measured for you. The staircases, exits, parking, rainwater pits and solar panels are then checked as well.</span></p>
                <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" [disabled]="reading()" (click)="pick.click()"><app-icon name="ri-upload-2-line" [size]="18"></app-icon> {{ reading() ? 'Measuring…' : 'Choose the drawing' }}</button></div>
                <details class="bpm-draw-how"><summary>How the drawing has to be made</summary>
                  <p>Draw each thing as a closed outline on its own layer. A DWG file is saved as DXF first.</p>
                  <ul>@for (l of setup()?.drawing?.layers || []; track l.code) { <li><b class="pj-mono">{{ l.name }}</b><span>{{ l.en }}{{ l.need ? '' : ' (if there is any)' }}</span></li> }</ul>
                  <button type="button" class="pj-btn pj-btn-tertiary" (click)="sample()"><app-icon name="ri-download-2-line" [size]="18"></app-icon> Download a sample drawing</button></details>
              }
              @if (drawingProblem()) { <div class="ptx-alert error" role="alert">{{ drawingProblem() }}</div> }
              @if (unitAsked(); as file) { <div class="bpm-check-form"><pj-field label="Unit the drawing is made in"><select class="pj-input" #u>@for (x of units; track x.value) { <option [value]="x.value">{{ x.text }}</option> }</select></pj-field><button type="button" class="pj-btn pj-btn-main" [disabled]="reading()" (click)="measure(file, u.value)">Measure it</button></div> }
            </div>
            <div class="wtr-form-grid">
              <pj-field label="What it is for">
                <select class="pj-input" name="use" [(ngModel)]="m.buildingUse" (ngModelChange)="changed()" required>
                  @for (u of setup()?.uses || []; track u.code) { <option [value]="u.code">{{ u.en }}</option> }
                </select>
              </pj-field>
              <pj-field label="Height (m)"><input class="pj-input short" [disabled]="!!drawing()" type="number" name="h" min="1" step="any" [(ngModel)]="m.heightM" (ngModelChange)="changed()" required /></pj-field>
              <pj-field label="Floors above ground"><input class="pj-input short" [disabled]="!!drawing()" type="number" name="fl" min="1" [(ngModel)]="m.floors" required /></pj-field>
              <pj-field label="Cellars"><input class="pj-input short" [disabled]="!!drawing()" type="number" name="cel" min="0" [(ngModel)]="m.cellars" /></pj-field>
              <pj-field label="Footprint on the ground (sq m)"><input class="pj-input short" [disabled]="!!drawing()" type="number" name="gc" min="1" step="any" [(ngModel)]="m.groundCoverSqm" (ngModelChange)="changed()" required /></pj-field>
              <pj-field label="Built-up area, all floors (sq m)"><input class="pj-input short" [disabled]="!!drawing()" type="number" name="bu" min="1" step="any" [(ngModel)]="m.builtUpSqm" (ngModelChange)="changed()" required /></pj-field>
              <pj-field label="Front setback (m)"><input class="pj-input short" [disabled]="!!drawing()" type="number" name="sf" min="0" step="any" [(ngModel)]="m.setbackFrontM" (ngModelChange)="changed()" required /></pj-field>
              <pj-field label="Rear setback (m)"><input class="pj-input short" [disabled]="!!drawing()" type="number" name="sr" min="0" step="any" [(ngModel)]="m.setbackRearM" (ngModelChange)="changed()" required /></pj-field>
              <pj-field label="Side setbacks (m)"><input class="pj-input short" [disabled]="!!drawing()" type="number" name="ss" min="0" step="any" [(ngModel)]="m.setbackSideM" (ngModelChange)="changed()" required /></pj-field>
              <pj-field label="Parking slots"><input class="pj-input short" [disabled]="!!drawing()" type="number" name="pk" min="0" [(ngModel)]="m.parkingSlots" (ngModelChange)="changed()" /></pj-field>
              @if (homesAsked()) { <pj-field label="Number of homes"><input class="pj-input short" type="number" name="hm" min="1" [(ngModel)]="m.homes" (ngModelChange)="changed()" /></pj-field> }
              <pj-field label="Borewell water a day (cubic metres)" hint="Leave empty if there is none"><input class="pj-input short" type="number" name="gw" min="0" step="any" [(ngModel)]="m.groundWaterM3" (ngModelChange)="changed()" /></pj-field>
            </div>
            @if (saleAsked()) { <div class="pj-choices"><label class="pj-choice"><input type="checkbox" name="sale" [(ngModel)]="m.forSale" (ngModelChange)="changed()" /><span>Units will be sold<small class="pj-choice-help">Bigger projects for sale also need a RERA registration</small></span></label></div> }
          </section>

          @if (setup()?.green; as g) {
          <section class="ptx-home-panel">
            <h2 class="fnc-sub">Green features, if you plan any</h2>
            <p class="bpm-why">They are looked at when the building is finished. A rebate for something that was not built is paid back.</p>
            <div class="pj-choices">@for (f of g.features; track f.code) { <label class="pj-choice"><input type="checkbox" [name]="'g_' + f.code" [(ngModel)]="m.green[f.code]" (ngModelChange)="changed()" /><span>{{ f.en }}<small class="pj-choice-help">{{ f.rebatePct }}% off the permit fee, or {{ f.floorAreaPct }}% more floor area</small></span></label> }</div>
            @if (greenOn()) { <div class="pj-choices bpm-green-way" role="radiogroup" aria-label="What you want for them"><label class="pj-choice"><input type="radio" name="way" value="REBATE" [(ngModel)]="m.greenWay" (ngModelChange)="changed()" /><span>A lower permit fee<small class="pj-choice-help">At most {{ g.maxRebatePct }}% in all</small></span></label>
              <label class="pj-choice"><input type="radio" name="way" value="FLOOR_AREA" [(ngModel)]="m.greenWay" (ngModelChange)="changed()" /><span>More floor area<small class="pj-choice-help">At most {{ g.maxFloorAreaPct }}% in all, where the city limits it</small></span></label></div> }
          </section>
          }

          <section class="ptx-home-panel">
            <h2 class="fnc-sub">Owner and architect</h2>
            <div class="wtr-form-grid">
              <pj-field label="Name of the owner"><input class="pj-input" name="an" [(ngModel)]="m.applicantName" (ngModelChange)="changed()" required minlength="2" /></pj-field>
              <pj-field label="Mobile number" hint="10 digits"><input class="pj-input" name="mob" inputmode="numeric" pattern="[6-9][0-9]{9}" [(ngModel)]="m.applicantMobile" /></pj-field>
              <pj-field label="Architect or engineer (optional)"><input class="pj-input" name="arn" [(ngModel)]="m.architectName" /></pj-field>
              <pj-field label="Their licence number (optional)"><input class="pj-input" name="arl" [(ngModel)]="m.architectLicence" (ngModelChange)="changed()" /></pj-field>
            </div>
            @if (p()?.route === 'INSTANT') {
              <label class="pj-choice bpm-selfcert"><input type="checkbox" name="self" [(ngModel)]="m.selfCertified" />
                <span>I certify that the plan follows the building rules and that I own the plot. I understand the permit can be revoked and the building demolished if this is false.</span></label>
            }
            @if (error()) { <div class="ptx-alert error" role="alert">{{ error() }}</div> }
            @if (blocked(); as b) { <p class="bpm-block-note"><app-icon name="ri-error-warning-line" [size]="18"></app-icon> {{ b }}</p> }
            @if (p() && !p()!.scrutinyOk) { <p class="bpm-block-note"><app-icon name="ri-error-warning-line" [size]="18"></app-icon> Fix the rules marked in red before sending.</p> }
            <div class="pj-btn-row"><button type="submit" class="pj-btn pj-btn-main" [disabled]="f.invalid || sending() || !canSend()">Send the application</button></div>
          </section>
        </form>

        <aside class="fnc-preview" aria-live="polite" aria-label="Route, plan check, NOCs and fees">
          <div class="fnc-preview-card" [style.--g]="p() ? 'var(' + routeVar(p()!.route) + ')' : 'var(--pj-line)'">
            <span class="fnc-preview-kicker">How it will be approved</span>
            @if (p(); as x) {
              <div class="fnc-preview-grade"><strong><app-icon [name]="routeIcon(x.route)" [size]="22"></app-icon> {{ routeText(x.route) }}</strong></div>
              <p class="bpm-why">{{ x.routeWhy }}</p>

              @if (x.planning; as pl) {
                <h3 class="fnc-sub">On the city's plan</h3>
                <p class="bpm-why">{{ pl.headline }}.</p>
                @if (pl.doubts.length) { <ul class="bpm-doubts">@for (d of pl.doubts; track d) { <li><app-icon name="ri-error-warning-line" [size]="18"></app-icon><span>{{ d }}</span></li> }</ul><p class="bpm-sample">An officer confirms these at the site.</p> }
              }

              <h3 class="fnc-sub">Plan check <span class="fnc-count" [class.ok]="x.scrutinyOk">{{ passed() }} of {{ x.scrutiny.length }}</span></h3>
              <ul class="bpm-rules compact">
                @for (r of x.scrutiny; track r.code) {
                  <li [class.no]="!r.ok"><app-icon [name]="r.ok ? 'ri-checkbox-circle-fill' : 'ri-close-circle-fill'" [size]="18"></app-icon>
                    <span class="bpm-rule-en">{{ r.en }}<small>needs {{ r.required }}</small></span><strong>{{ r.proposed }}</strong></li>
                }
              </ul>
              @if (x.rulesAreSample) { <p class="bpm-sample">Sample rules until the city enters its own tables.</p> }

              @if (x.nocs.length) {
                <h3 class="fnc-sub">NOCs needed</h3>
                <ul class="bpm-nocs compact">
                  @for (n of x.nocs; track n.code) { <li><app-icon name="ri-file-copy-2-line" [size]="18"></app-icon><span><strong>{{ n.en }}</strong><small>{{ n.why }}</small></span></li> }
                </ul>
              }

              @if (facts().length) {
                <h3 class="fnc-sub">What the records say</h3>
                <ul class="bpm-nocs compact bpm-facts-list">@for (f of facts(); track f.code) { <li [class]="look[f.state][0]"><app-icon [name]="look[f.state][1]" [size]="18"></app-icon><span>{{ f.text }}<small>{{ f.source }}</small></span></li> }</ul>
              }
              @if (x.rain?.needed || x.waste?.needed || x.rera) {
                <h3 class="fnc-sub">Also needed</h3>
                <ul class="bpm-nocs compact">
                  @if (x.rain?.needed) { <li><app-icon name="ri-drop-line" [size]="18"></app-icon><span><strong>Rainwater harvesting</strong><small>Room for {{ cubic(x.rain!.needM3) }}; about {{ cubic(x.rain!.rechargeM3) }} go into the ground in a year</small></span></li> }
                  @if (x.waste?.needed) { <li><app-icon name="ri-recycle-line" [size]="18"></app-icon><span><strong>Building waste plan</strong><small>About {{ x.waste!.tonnes.toLocaleString('en-IN') }} tonnes expected</small></span></li> }
                  @if (x.rera) { <li><app-icon name="ri-government-line" [size]="18"></app-icon><span><strong>RERA registration</strong><small>For sale: {{ x.rera }}</small></span></li> }
                </ul>
              }

              <h3 class="fnc-sub">Fees</h3>
              <ul class="bpm-fees">
                @for (l of x.feeLines; track l.en) { <li><span>{{ l.en }}<small>{{ l.basis }}</small></span><strong>{{ rupees(l.amount) }}</strong></li> }
                <li class="total"><span>Total</span><strong>{{ rupees(x.fee) }}</strong></li>
              </ul>
              @if (x.feesAreSample) { <p class="bpm-sample">Sample rates until the city enters its fee schedule.</p> }

              @if (x.checklist.length) {
                <h3 class="fnc-sub">Keep ready for the site visit</h3>
                <ul class="fnc-checks compact">
                  @for (c of x.checklist; track c.code) { <li><span class="fnc-check-mark" aria-hidden="true">✓</span><span>{{ c.en }}</span></li> }
                </ul>
              }
            } @else {
              <p class="ptx-muted">Describe the plot and the building to see the route, the plan check and the fees.</p>
            }
          </div>
        </aside>
      </div>
    }
  `,
})
export class BpmApplyComponent implements OnInit, OnDestroy {
  readonly navigate = output<string>();
  private bpm = inject(BpmService);
  readonly setup = signal<BpmSetup | null>(null);
  readonly p = signal<Preview | null>(null);
  readonly sent = signal<BpmApplication | null>(null);
  readonly sending = signal(false);
  readonly error = signal('');
  readonly sure = signal({ zone: false, road: false });
  readonly drawing = signal<BpmDrawing | null>(null);
  readonly reading = signal(false);
  readonly drawingProblem = signal('');
  /** The file that does not say what unit it is drawn in. */
  readonly unitAsked = signal<File | null>(null);
  readonly units = DRAWING_UNITS;
  /** The plot area the largest building is worked out for, a moment after the typing stops. */
  readonly plotAsked = signal<number | null>(null);
  private query = inject(ActivatedRoute, { optional: true })?.snapshot.queryParamMap;
  private place = viewChild(BpmPlaceComponent);
  /** What the map filled in last, so another plot replaces it and not what a person typed. */
  private filledIn: Record<string, any> = {};
  readonly staff = computed(() => !!this.setup()?.staff);
  readonly passed = computed(() => (this.p()?.scrutiny ?? []).filter((r) => r.ok).length);
  readonly routeText = routeText;
  readonly routeIcon = routeIcon;
  readonly rupees = rupees;
  readonly look = FACT_LOOK;
  readonly cubic = m3;
  /** Whether the owner's name fits the records is only said once a name was typed. */
  readonly facts = computed(() => (this.p()?.facts ?? []).filter((f) => this.named() || !['OWNER', 'DEED'].includes(f.code)));
  readonly blocked = computed(() => this.p()?.facts?.find((f) => f.state === 'NO')?.text || '');
  private readonly named = signal(false);
  private timer?: ReturnType<typeof setTimeout>;
  m: any = this.blank();

  ngOnInit(): void {
    this.bpm.get<BpmSetup>('/setup').subscribe({ next: (s) => { this.setup.set(s); this.changed(); } });
    // from Check a plot: the same place, for the same kind of building
    const q = this.query, use = q?.get('use'), plot = Number(q?.get('plot')), lat = Number(q?.get('lat')), lng = Number(q?.get('lng'));
    if (use) this.m.buildingUse = use;
    if (plot) this.m.plotSqm = this.ownPlot = plot;
    if (q?.get('number')) setTimeout(() => this.place()?.find(q.get('number')!));
    else if (lat && lng) setTimeout(() => this.place()?.at(lat, lng));
  }

  private ownPlot = 0;

  useName(): string {
    return this.setup()?.uses.find((u) => u.code === this.m.buildingUse)?.en || '';
  }

  // ---- the drawing ----------------------------------------------------------------------------------------------------------

  read(input: HTMLInputElement): void {
    const file = input.files?.[0];
    input.value = '';
    if (file) this.measure(file);
  }

  measure(file: File, unit = ''): void {
    this.reading.set(true);
    this.drawingProblem.set('');
    this.unitAsked.set(null);
    this.bpm.drawing<BpmDrawing>(file, unit).subscribe({
      next: (d) => {
        this.reading.set(false);
        this.drawing.set(d);
        for (const k of DRAWN) this.m[k] = d.measured[k];
        this.changed();
      },
      error: (e) => {
        this.reading.set(false);
        const said = errorText(e);
        this.drawingProblem.set(said);
        if (!unit && /which unit/.test(said)) this.unitAsked.set(file);
      },
    });
  }

  takeOff(): void {
    this.drawing.set(null);
    this.changed();
  }

  sample(): void {
    this.bpm.drawingFile('sample').subscribe({ next: (b) => saveBlob(b, 'sample-plan.dxf'), error: (e) => this.drawingProblem.set(errorText(e)) });
  }

  startFrom(l: BpmLargest): void {
    Object.assign(this.m, { plotSqm: Math.round(l.plotSqm * 10) / 10, floors: l.floors, heightM: l.heightM, groundCoverSqm: l.groundCoverSqm, builtUpSqm: l.builtUpSqm, setbackFrontM: l.front, setbackRearM: l.back, setbackSideM: l.side, parkingSlots: l.parking });
    this.changed();
  }

  ngOnDestroy(): void {
    if (this.timer) clearTimeout(this.timer);
  }

  private blank(): any {
    return { lat: null, lng: null, projectName: '', address: '', surveyNo: '', wardNo: null, zone: 'R', buildingUse: 'HOUSE', plotSqm: 200, roadWidthM: 9,
      nearWaterBody: false, approvedLayout: false, heightM: 9, floors: 3, cellars: 0, groundCoverSqm: 120, builtUpSqm: 330, setbackFrontM: 3, setbackRearM: 1.5,
      setbackSideM: 1.5, parkingSlots: 1, applicantName: '', applicantMobile: '', architectName: '', architectLicence: '', selfCertified: false, landNo: '', homes: null, forSale: false, groundWaterM3: null, green: {}, greenWay: 'REBATE' };
  }

  routeVar(r: string): string {
    return ROUTE_VAR[r];
  }

  sqYd(sqm: number): string {
    return sqm ? `About ${Math.round(Number(sqm) * 1.196).toLocaleString('en-IN')} sq yd` : '';
  }

  canSend(): boolean {
    const x = this.p();
    return !!x && x.scrutinyOk && !this.blocked() && (x.route !== 'INSTANT' || this.m.selfCertified);
  }

  homesAsked(): boolean {
    return ['APARTMENT', 'MIXED'].includes(this.m.buildingUse);
  }

  saleAsked(): boolean {
    return !!this.setup()?.rera?.uses.includes(this.m.buildingUse);
  }

  greenOn(): string[] {
    return Object.keys(this.m.green).filter((k) => this.m.green[k]);
  }

  changed(): void {
    this.named.set(!!this.m.applicantName?.trim());
    if (this.timer) clearTimeout(this.timer);
    this.timer = setTimeout(() => {
      if (this.m.lat != null) this.plotAsked.set(Number(this.m.plotSqm) || null);
      this.bpm.post<Preview>('/preview', this.body(true)).subscribe({ next: (x) => this.p.set(x), error: () => this.p.set(null) });
    }, 250);
  }

  /** The place was marked: what the plan knows replaces what was typed; an address or a number a person typed stays. */
  fill(f: BpmPlaceFacts): void {
    const m = this.m;
    Object.assign(m, { lat: f.lat, lng: f.lng });
    if (f.zone && this.setup()?.zones.some((z) => z.code === f.zone)) m.zone = f.zone;
    if (f.roadWidthM) m.roadWidthM = f.roadWidthM;
    if (f.plotSqm && !this.drawing() && !this.ownPlot) m.plotSqm = Math.round(f.plotSqm * 10) / 10;
    if (f.wardNo) m.wardNo = f.wardNo;
    for (const [k, v] of [['surveyNo', f.surveyNo], ['landNo', f.landNo], ['address', f.address]] as const) {
      if (m[k] && m[k] !== this.filledIn[k]) continue;
      m[k] = this.filledIn[k] = v || '';
    }
    this.sure.set(f.sure);
    this.changed();
  }

  private body(preview = false): any {
    const m = this.m;
    const n = (v: any, d = 0) => (v === '' || v == null || isNaN(Number(v)) ? d : Number(v));
    return {
      projectName: preview ? m.projectName || 'Preview' : m.projectName, address: preview ? m.address || 'Preview' : m.address,
      lat: m.lat, lng: m.lng, surveyNo: m.surveyNo || null, wardNo: m.wardNo || null, zone: m.zone, buildingUse: m.buildingUse,
      plotSqm: n(m.plotSqm, 1) || 1, roadWidthM: n(m.roadWidthM, 1) || 1, nearWaterBody: !!m.nearWaterBody, approvedLayout: !!m.approvedLayout,
      heightM: n(m.heightM, 1) || 1, floors: n(m.floors, 1) || 1, cellars: n(m.cellars), groundCoverSqm: n(m.groundCoverSqm, 1) || 1,
      builtUpSqm: n(m.builtUpSqm, 1) || 1, setbackFrontM: n(m.setbackFrontM), setbackRearM: n(m.setbackRearM), setbackSideM: n(m.setbackSideM),
      parkingSlots: n(m.parkingSlots), applicantName: preview ? m.applicantName || 'Preview' : m.applicantName,
      applicantMobile: m.applicantMobile || null, architectName: m.architectName || null, architectLicence: m.architectLicence || null,
      selfCertified: !!m.selfCertified, landNo: m.landNo?.trim() || null, homes: this.homesAsked() && m.homes ? Math.round(Number(m.homes)) : null, forSale: this.saleAsked() && !!m.forSale,
      groundWaterM3: m.groundWaterM3 ? Number(m.groundWaterM3) : null, green: this.greenOn().length ? { way: m.greenWay, features: this.greenOn() } : null, drawingId: this.drawing()?.id ?? null,
    };
  }

  send(): void {
    this.sending.set(true);
    this.error.set('');
    this.bpm.post<BpmApplication>('/applications', this.body()).subscribe({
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
    this.sent.set(null);
    this.sure.set({ zone: false, road: false });
    this.drawing.set(null);
    this.drawingProblem.set('');
    this.unitAsked.set(null);
    this.plotAsked.set(null);
    this.filledIn = {};
    this.ownPlot = 0;
    this.changed();
  }
}
