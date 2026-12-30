import { Component, computed, signal } from '@angular/core';
import { InvFill, InvVehicle } from '../../../core/models/inv.model';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { AskDialogComponent } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { UchChartComponent, UchColumn } from '../../user-charges/parts/uch-chart.component';
import { UchHistoryComponent, UchPapersComponent } from '../../user-charges/parts/uch-parts';
import { fillAsk, fillTag, lookAsk, offText, rateText, readingText, vehicleAsk } from '../inv-care';
import { reasonAsk } from '../inv-registers';
import { InvRecord } from './inv-record';

const FEW = 8;

/** One vehicle or machine (SRS INV-FR-011): each fill against how far it ran, and what stands out from its normal use. */
@Component({
  selector: 'app-inv-vehicle',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, IconComponent, UchChartComponent, UchHistoryComponent, UchPapersComponent],
  template: `
    <button type="button" class="pj-link uch-back" (click)="navigate.emit('vehicles')"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> All vehicles</button>
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="done.set('')">Dismiss</button></div> }
    @if (failed()) { <pj-error-state heading="We could not open this vehicle" (retry)="load()" /> }
    @else if (r(); as x) {
      <header class="uch-card tpl-case-head">
        <div class="tpl-case-name"><h1>{{ x.name }}</h1><p>{{ x.departmentName }}@if (x.driver) {, driven by {{ x.driver }}} <span class="pj-mono">{{ x.regNo }}</span></p></div>
        <div class="tpl-case-now">@if (!x.isActive) { <pj-tag tone="neutral">No longer used</pj-tag> } @else if (odd()) { <pj-tag tone="problem">{{ odd() }} to look into</pj-tag> } @else { <pj-tag tone="done">In order</pj-tag> }</div>
        @if (last(); as f) { <div class="inv-item-now"><b>{{ rate(x.meter, f.perLitre) }}</b><span [class.uch-bad]="f.offPercent! > x.offBy">{{ off(f.offPercent) }}, last measured {{ date(f.filledOn) }}</span></div> }
      </header>
      <div class="inv-item">
        <div class="uch-side">
          @if (chart().length > 1) { <section class="uch-card" aria-labelledby="iv-use"><h2 id="iv-use">{{ x.meter === 'KM' ? 'Kilometres from one litre' : 'Litres in one hour' }}</h2>
            <p class="inv-say">{{ x.meter === 'KM' ? 'Normal is ' + count(x.normal) + '. Lower means it takes more fuel than it should.' : 'Normal is ' + count(x.normal) + '. Higher means it takes more fuel than it should.' }}</p>
            <app-uch-chart [columns]="chart()" [series]="[x.meter === 'KM' ? 'Km a litre' : 'Litres an hour']" [about]="'What ' + x.name + ' did with its fuel each month'" first="Month" [plain]="true" height="220px" /></section> }
          <section class="uch-card" aria-labelledby="iv-fills"><h2 id="iv-fills">Fuel it was given</h2>
            <ul class="inv-fills">@for (f of shown(); track f.fillNo) {
              <li [class.odd]="f.state === 'ODD'">
                <div class="inv-fill-top"><div><b>{{ count(f.litres) }} litres</b><small>{{ date(f.filledOn) }}, {{ how(f) }}</small></div>
                  <div><b>{{ rate(x.meter, f.perLitre) || (f.reading == null ? 'Meter not read' : 'Counted at the next full tank') }}</b>@if (f.offPercent != null) { <small>{{ off(f.offPercent) }}</small> }</div><pj-tag [tone]="tag(f).tone">{{ tag(f).text }}</pj-tag></div>
                @for (t of said(f); track t) { <p class="inv-says">{{ t }}</p> }
                @if (f.lookedNote) { <p class="inv-said">{{ f.lookedNote }} <small>{{ f.lookedBy }}, {{ date(f.lookedAt) }}</small></p> }
                <small>{{ more(x, f) }}</small>
                @if (f.papers.length) { <app-uch-papers [papers]="f.papers" /> }
                @if (f.mayLook || f.mayUndo) { <div class="pj-btn-row">@if (f.mayLook) { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(look(f))">Record what was found</button> }@if (f.mayUndo) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="undo(f)">Entered by mistake?</button> }</div> }
              </li> } @empty { <li class="uch-none">No fuel recorded yet.</li> }</ul>
            @if (x.fills.length > FEW) { <button type="button" class="pj-link" [attr.aria-expanded]="all()" (click)="all.set(!all())">{{ all() ? 'Show the last ' + FEW : 'Show all ' + x.fills.length + ' fills' }}</button> }</section>
        </div>
        <div class="uch-side tpl-case-do">
          @if (x.may.fill) { <section class="uch-card tpl-do inv-do" aria-labelledby="iv-do"><h2 id="iv-do">Fuel for it</h2><p class="inv-say">{{ x.lastReading != null ? 'Its meter showed ' + reading(x.meter, x.lastReading) + ' at the last fill.' : 'Read its meter at the pump.' }}</p>
            <button type="button" class="pj-btn pj-btn-main" (click)="asking.set(fill(o(), x))">Record a fill</button></section> }
          <section class="uch-card" aria-labelledby="iv-a"><h2 id="iv-a">About it</h2><pj-summary-list [rows]="facts()" />@if (x.may.change) { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(change(api, x))">Change</button> }</section>
          @if (x.history.length) { <section class="uch-card" aria-labelledby="iv-h"><h2 id="iv-h">What happened</h2><app-uch-history [rows]="x.history" /></section> }
        </div>
      </div>
    } @else { <pj-skeleton shape="block" height="130px" /><pj-skeleton shape="block" height="420px" /> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class InvVehicleComponent extends InvRecord<InvVehicle> {
  protected readonly list = 'vehicles';
  readonly FEW = FEW;
  readonly all = signal(false);
  readonly rate = rateText;
  readonly off = offText;
  readonly reading = readingText;
  readonly tag = fillTag;
  readonly look = lookAsk;
  readonly fill = fillAsk;
  readonly change = vehicleAsk;
  readonly last = computed(() => this.r()!.fills.find((f) => f.perLitre != null && f.offPercent != null));
  readonly odd = computed(() => this.r()!.fills.filter((f) => f.state === 'ODD').length);
  /** What waits to be looked into is never folded away. */
  readonly shown = computed(() => this.r()!.fills.filter((f, i) => this.all() || i < FEW || f.state === 'ODD'));
  readonly chart = computed<UchColumn[]>(() => this.r()!.months.filter((m) => m.perLitre != null).map((m) => {
    const d = new Date(`${m.month}-01T00:00:00`);
    return { label: d.toLocaleDateString('en-IN', { month: 'short' }), name: d.toLocaleDateString('en-IN', { month: 'long', year: 'numeric' }), values: [m.perLitre!] };
  }));
  readonly facts = computed(() => {
    const x = this.r()!;
    return this.rows(['Kind', x.kindText], ['Fuel', x.fuelName], ['Normal use', rateText(x.meter, x.normal)], ['Looked into when it takes', `${this.count(x.offBy)}% more than normal`], ['Its tank holds', `${this.count(x.tankLitres)} litres`], ['Most in a month', x.monthLimit != null && `${this.count(x.monthLimit)} litres`],
      ['Fuel card', x.cardNo, true], ['Trips followed', x.followed ? 'Yes, by Water' : null]);
  });

  /** What stands out, less the use itself, which is written above it. */
  said(f: InvFill): string[] {
    return f.offPercent == null ? f.odd : f.odd.filter((t) => !t.includes('more fuel than normal'));
  }

  how(f: InvFill): string {
    return [f.howText.toLowerCase(), f.how === 'STORE' ? f.store : f.pump].filter(Boolean).join(', ');
  }

  more(x: InvVehicle, f: InvFill): string {
    return [f.run != null ? `Ran ${readingText(x.meter, f.run)} since the last full tank` : '', f.trackedKm != null ? `${this.count(f.trackedKm)} km by its trips` : '', f.reading != null ? `meter ${readingText(x.meter, f.reading)}` : '', this.num(f.amount) ? this.rupees(f.amount) : '',
      f.couponNo ? `coupon ${f.couponNo}` : '', f.slipNo ? `bill ${f.slipNo}` : '', f.fullTank ? '' : 'not filled to the top'].filter(Boolean).join(', ').replace(/^./, (c) => c.toUpperCase());
  }

  undo(f: InvFill): void {
    this.asking.set(reasonAsk(`Take out ${f.fillNo}`, `/fuel/${encodeURIComponent(f.fillNo)}/undo`, 'Take it out', 'Fuel from a store goes back into its stock.'));
  }
}
