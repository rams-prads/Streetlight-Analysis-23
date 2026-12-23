import { Component, computed, inject, input, output, signal } from '@angular/core';
import { ConnectionDetail, WaterAccess } from '../../../../core/models/water.model';
import { WaterService } from '../../../../core/services/water.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { moneyExact, plural } from '../../../../shared/format/pj-format';
import { Ask, AskDialogComponent } from '../../../../shared/register';
import { TagComponent } from '../../../../shared/ui';
import { dateText } from '../../call-utils';
import { categoryName, sewerAsk, tamperAsk } from '../../sections/service/service-registers';
import { todayIso } from '../../water-utils';
import { changeAsk, changeKinds } from './application-asks';

/**
 * What else belongs to a connection: its sewer, its building, connections beside it, its end date, its concession and whose the
 * meter is (part "facts"); or everything that can be asked for on it (part "requests").
 */
@Component({
  selector: 'app-water-service-block',
  standalone: true,
  imports: [AskDialogComponent, IconComponent, TagComponent],
  template: `
    @let c = connection();
    @if (part() === 'requests') {
      <section class="ptx-home-panel wtr-section" aria-labelledby="svc-ask">
        <h3 id="svc-ask" class="wtr-block-title">What is wanted?</h3>
        @if (kinds().length) {
          <ul class="svc-kinds">@for (k of kinds(); track k.kind) { <li><button type="button" (click)="asking.set(asks(k.kind))"><app-icon [name]="k.icon" [size]="20"></app-icon><span><b>{{ k.text }}</b><small>{{ k.help }}</small></span></button></li> }</ul>
        } @else { <p class="ptx-muted">Nothing can be asked for while the connection is {{ c.status === 'CLOSED' ? 'closed' : 'disconnected. Clear the dues and reconnect it first' }}.</p> }
      </section>
    } @else if (c.service; as s) {
      <section class="ptx-home-panel wtr-section" aria-labelledby="svc-more">
        <h3 id="svc-more" class="wtr-block-title">Sewer, building and concession</h3>
        <dl class="wtr-kv">
          <div><dt>Sewer</dt><dd>
            @if (s.sewer; as w) {
              <pj-tag [tone]="w.state === 'CONNECTED' ? 'done' : w.late ? 'problem' : 'pending'">{{ w.state === 'CONNECTED' ? 'Joined' : w.late ? 'Late to join' : 'Not joined' }}</pj-tag>
              <span class="ptx-cell-note">{{ w.state === 'CONNECTED' ? (w.connectedOn ? 'On ' + dateText(w.connectedOn) : '') : w.connectBy ? 'Must join by ' + dateText(w.connectBy) : '' }}</span>
            } @else { {{ s.sewerAvailable ? 'Ready in the street, not joined' : 'No sewer here yet' }} }
          </dd></div>
          @if (s.building; as b) { <div><dt>Building</dt><dd>{{ b.association || 'Bulk connection' }}<span class="ptx-cell-note">{{ plural(b.units, 'home') }}, {{ b.billTo === 'UNITS' ? 'each gets a bill' : 'one bill' }}</span></dd></div> }
          @if (s.relatedTo; as r) { <div><dt>{{ r.kindText }}</dt><dd>{{ r.label || r.consumerName }}<span class="ptx-cell-note">Of {{ r.consumerNo }}</span></dd></div> }
          @for (r of s.related; track r.consumerNo) { <div><dt>{{ r.kindText }}</dt><dd>{{ r.label || r.consumerNo }}<span class="ptx-cell-note">{{ r.consumerNo }}, {{ use(r.categoryCode) }}</span></dd></div> }
          @if (s.temporary; as t) { <div><dt>Temporary, for {{ t.purposeEn.toLowerCase() }}</dt><dd>{{ t.stateText }}<span class="ptx-cell-note">Until {{ dateText(t.validTo) }}, permission {{ t.permitNo }}</span></dd></div> }
          <div><dt>Concession</dt><dd>@if (s.concession; as k) { Below poverty line<span class="ptx-cell-note">Card {{ k.cardNo }}, from {{ dateText(k.fromDate) }}{{ k.toDate ? ' to ' + dateText(k.toDate) : '' }}</span> } @else { None }</dd></div>
          @if (c.meter; as m) { <div><dt>The meter belongs to</dt><dd>{{ m.owner === 'PRIVATE' ? 'The consumer' : 'The city' }}<span class="ptx-cell-note">{{ m.accuracyClass ? 'Class ' + m.accuracyClass : 'Class not recorded' }}{{ m.warrantyUntil ? (m.inWarranty ? ', under warranty until ' : ', warranty ended ') + dateText(m.warrantyUntil) : '' }}</span></dd></div> }
        </dl>
        <div class="pj-btn-row">
          @if (can('sewer.manage') && (s.sewer || s.sewerAvailable) && c.status !== 'CLOSED') { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(sewer())">{{ s.sewer?.state === 'CONNECTED' ? 'Correct the sewer record' : 'Record the sewer join' }}</button> }
          @if (can('connection.edit') && c.status !== 'CLOSED') { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(s.concession ? endConcession() : concession())">{{ s.concession ? 'End the concession' : 'Give the concession' }}</button> }
          @if (can('meter.manage') && c.meter) { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(meter())">Meter details</button> }
          @if (can('hearing.report') && c.meter && c.status === 'ACTIVE') { <button type="button" class="pj-btn pj-btn-tertiary" (click)="asking.set(tamper())">Report a tampered meter</button> }
        </div>
      </section>
    }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="water" (closed)="answered($event)" /> }
  `,
  styles: `
    .svc-kinds { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 17rem), 1fr)); gap: var(--pj-space-3); margin: 0; padding: 0; list-style: none; }
    .svc-kinds button { display: flex; align-items: flex-start; gap: var(--pj-space-3); width: 100%; min-height: var(--pj-touch-min); height: 100%; padding: var(--pj-space-3) var(--pj-space-4); border: 1px solid var(--pj-line); border-radius: var(--pj-radius-md); background: var(--pj-surface); color: var(--pj-navy); font: inherit; text-align: left; cursor: pointer; transition: border-color var(--pj-motion-fast) var(--pj-ease), background-color var(--pj-motion-fast) var(--pj-ease); }
    .svc-kinds button:hover { border-color: var(--pj-navy); background: var(--pj-selected); }
    .svc-kinds small { display: block; color: var(--pj-muted); }
  `,
})
export class WaterServiceBlockComponent {
  readonly connection = input.required<ConnectionDetail>();
  readonly access = input.required<WaterAccess>();
  readonly part = input<'facts' | 'requests'>('facts');
  /** Something was saved: what to tell the person. */
  readonly changed = output<string>();
  readonly water = inject(WaterService);
  readonly asking = signal<Ask | null>(null);
  readonly kinds = computed(() => changeKinds(this.connection()));
  readonly dateText = dateText;
  readonly plural = plural;
  readonly money = moneyExact;
  readonly use = (code: string) => categoryName(this.access(), code);

  can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  asks(kind: string): Ask {
    return changeAsk(kind, this.connection(), this.access());
  }

  private at(step: string): string {
    return `/connections/${encodeURIComponent(this.connection().consumerNo)}${step}`;
  }

  sewer(): Ask {
    const c = this.connection();
    return sewerAsk(c.service?.sewer || { consumerNo: c.consumerNo, consumerName: c.consumerName, sewerLineNo: null, plotAreaSqm: null, connectedOn: null, state: 'NOT_CONNECTED' });
  }

  concession(): Ask {
    return { heading: 'Give the concession', saveText: 'Give it', path: this.at('/concession'), intro: 'For a household below the poverty line. It comes off every bill from the day it starts.',
      fields: [{ key: 'cardNo', label: 'Ration or BPL card number', kind: 'text', min: 4 }, { key: 'fromDate', label: 'From', kind: 'date', value: todayIso() }, { key: 'toDate', label: 'Until', kind: 'date', optional: true, hint: 'Until it is ended, when left empty' }],
      rules: (v) => [[!!v['toDate'] && v['toDate'] < v['fromDate'], 'toDate', 'Choose a day after it starts']], done: () => 'The concession is given. It shows on the next bill.' };
  }

  endConcession(): Ask {
    return { heading: 'End the concession', saveText: 'End it', danger: true, path: this.at('/concession/end'), fields: [{ key: 'reason', label: 'Why', kind: 'long', min: 5 }], done: () => 'The concession is ended.' };
  }

  meter(): Ask {
    const m = this.connection().meter!;
    return { heading: `Meter ${m.serialNo}`, method: 'put', saveText: 'Save', path: this.at('/meter/details'),
      fields: [{ key: 'owner', label: 'Belongs to', kind: 'choice', value: m.owner || 'CITY', options: [{ value: 'CITY', text: 'The city' }, { value: 'PRIVATE', text: 'The consumer', help: 'Repairs are the consumer’s to pay, and no meter rent is charged' }] },
        { key: 'accuracyClass', label: 'Accuracy class', kind: 'text', optional: true, value: m.accuracyClass || '' }, { key: 'warrantyUntil', label: 'Under warranty until', kind: 'date', optional: true, value: m.warrantyUntil || '' }], done: () => 'The meter’s details are saved.' };
  }

  tamper(): Ask {
    return tamperAsk(this.connection().consumerNo);
  }

  answered(done: { text: string } | null): void {
    this.asking.set(null);
    if (done) this.changed.emit(done.text);
  }
}
