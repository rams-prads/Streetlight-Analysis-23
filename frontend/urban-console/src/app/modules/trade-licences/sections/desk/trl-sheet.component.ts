import { Component, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { TrlApplication, TrlChangeSide } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { dateText, moneyWhole } from '../../../../shared/format/pj-format';
import { TagComponent } from '../../../../shared/ui';
import { TrlSumComponent } from '../../shared/trl-sum.component';
import { rupees } from '../../shared/trl-total.component';
import { CHECK_TEXT, appStatusOf, clockText, errorText } from '../../trl-utils';

/**
 * One application as a sheet of paper on the desk (TRL-T01 to T04, T16, T17, T21): what is asked for, by whom and where, the
 * service-time clock, the fee as a sum, what other records say about it, and the documents that came with it.
 */
@Component({
  selector: 'app-trl-sheet',
  standalone: true,
  imports: [FormsModule, RouterLink, IconComponent, TagComponent, TrlSumComponent],
  template: `
    @let a = app();
    <article class="trl-paper" aria-labelledby="trl-paper-h">
      <p class="trl-paper-kind"><span>{{ a.kindText }}</span><span class="pj-mono">{{ a.applicationNo }}</span><span>received {{ date(a.receivedOn) }}</span></p>
      <h2 id="trl-paper-h" class="trl-paper-title">{{ a.title }}</h2>
      <p class="trl-paper-who">{{ a.who }}@if (a.channel === 'SINGLE_WINDOW') {, through the state single window}<br />{{ a.where }}@if (!a.change && inBuilding(); as w) {, {{ w }}}</p>
      @if (a.window; as w) { <p class="trl-note">State number <span class="pj-mono">{{ w.ref }}</span>. The state expects an answer by <b>{{ date(w.decideBy) }}</b>.</p> }

      @if (a.clock; as c) {
        <div class="trl-limit" [class]="'trl-limit ' + c.state">
          <app-icon name="ri-time-line" [size]="20"></app-icon>
          <span class="trl-clockbar" [class]="'trl-clockbar ' + c.state" aria-hidden="true"><i [style.width.%]="c.used * 100"></i></span>
          <span><b>{{ clockText(c) }}</b> of {{ c.limitDays }} {{ c.limitDays === 1 ? 'day' : 'days' }}, due {{ date(c.dueOn) }}</span>
        </div>
      } @else {
        <p class="trl-paper-state"><pj-tag [tone]="status().tone">{{ status().text }}</pj-tag>
          @if (a.licenceNo) { <a class="pj-link pj-mono" [routerLink]="a.kind === 'TEMPORARY' ? null : ['/modules/trl/trades', a.licenceNo]">{{ a.licenceNo }}</a> }
          @if (a.decidedOn) { <span class="trl-muted">decided {{ date(a.decidedOn) }}</span> }</p>
      }

      @if (a.change; as ch) {
        <section class="trl-paper-sect" aria-labelledby="trl-change-h">
          <h3 id="trl-change-h" class="trl-h3">{{ a.kind === 'SURRENDER' ? 'Closing' : 'What changes' }}</h3>
          @if (a.kind === 'SURRENDER') {
            <p>The trade closes from <b>{{ date(ch.closeFrom || a.receivedOn) }}</b>. Licence {{ a.licenceNo }} ends that day; no fee is refunded for the rest of the year.</p>
          } @else {
            <table class="trl-change">
              <thead><tr><th scope="col"></th><th scope="col">On the licence</th><th scope="col">Asked for</th></tr></thead>
              <tbody>
                @for (row of changes(); track row.label) {
                  <tr><th scope="row">{{ row.label }}</th><td>{{ row.before }}</td><td><b>{{ row.after }}</b></td></tr>
                }
              </tbody>
            </table>
          }
        </section>
      }

      @if (a.kind !== 'SURRENDER') {
        <section class="trl-paper-sect" aria-labelledby="trl-fee-h">
          <h3 id="trl-fee-h" class="trl-h3">Fee</h3>
          @if (a.working; as w) {
            <app-trl-sum [working]="w" [className]="sumLabel()" [unit]="a.tradeClass?.unit ?? null"
              [answer]="a.kind === 'TEMPORARY' ? 'Fee for the stall' : a.change ? 'New fee for the year' : 'Fee to 31 Mar'" />
          }
          @if (a.penalty; as p) {
            <p class="trl-extra">With a one-time penalty of {{ money(p.amount) }}, {{ p.percent }}% of the fee, for trading here without a licence
              (case <span class="pj-mono">{{ p.caseRef }}</span>): <b>{{ money(a.fee) }}</b> to pay.</p>
          }
          @if (a.change; as ch) {
            <p class="trl-extra">Already paid this year {{ money(ch.paidThisYear) }}, so <b>{{ ch.extra ? money(ch.extra) + ' more to pay' : 'nothing more to pay' }}</b>.@if (!ch.extra) { A change that costs less is not refunded.}</p>
          }
          @if (a.gst) { <p class="trl-extra">GST of {{ a.gstPercent }}% adds {{ rupees(a.gst) }}, so <b>{{ rupees(a.toPay || 0) }}</b> to pay.</p> }
          @if (a.schedule) { <p class="trl-note">Under {{ a.schedule.reference }}.</p> }
          @if (canMeasure() && measurable()) {
            <form class="trl-measure no-print" (submit)="$event.preventDefault(); measure()" novalidate>
              <label for="trl-width">Road width measured at the place, in feet</label>
              <input id="trl-width" class="pj-input short" type="number" min="1" max="1000" name="width" [(ngModel)]="width" />
              <button type="submit" class="pj-btn pj-btn-secondary" [disabled]="measuring() || !width">Record the width</button>
            </form>
            @if (measured()) { <p class="trl-note" role="status">{{ measured() }}</p> }
            @if (measureProblem()) { <p class="trl-problem" role="alert">{{ measureProblem() }}</p> }
          }
        </section>
      }

      @if (a.enterprise; as e) {
        <section class="trl-paper-sect" aria-labelledby="trl-ent-h">
          <h3 id="trl-ent-h" class="trl-h3">Enterprise</h3>
          <p>{{ e.kindName }}{{ e.scaleName ? ', ' + e.scaleName.toLowerCase() : '' }}@if (e.number) {, {{ e.register }} number <span class="pj-mono">{{ e.number }}</span>}
            <pj-tag [tone]="e.checkState === 'FOUND' ? 'done' : e.checkState === 'NOT_FOUND' ? 'problem' : 'neutral'">{{ e.checkText }}</pj-tag></p>
          @if (e.note) { <p class="trl-note">{{ e.note }}</p> }
          @if (e.noVisitsUntil) { <p class="trl-note">No routine visits until {{ date(e.noVisitsUntil) }}.</p> }
        </section>
      }

      @if (a.checks.length) {
        <section class="trl-paper-sect" aria-labelledby="trl-checks-h">
          <h3 id="trl-checks-h" class="trl-h3">Checked against other records</h3>
          <ul class="trl-checks">
            @for (c of a.checks; track c.what) {
              <li [class]="'trl-check ' + c.state">
                <app-icon [name]="checkText[c.state].icon" [size]="20"></app-icon>
                <div><b>{{ c.what }}</b><p>{{ c.text }}</p>
                  @if (c.items.length) { <ul>@for (x of c.items; track x) { <li>{{ x }}</li> }</ul> }</div>
                <pj-tag [tone]="checkText[c.state].tone">{{ checkText[c.state].text }}</pj-tag>
              </li>
            }
          </ul>
        </section>
      }

      @if (a.conditions.length) {
        <section class="trl-paper-sect" aria-labelledby="trl-cond-h">
          <h3 id="trl-cond-h" class="trl-h3">Conditions on the licence</h3>
          <ol class="trl-steps">@for (c of a.conditions; track $index) { <li>{{ c }}</li> }</ol>
        </section>
      }

      <section class="trl-paper-sect" aria-labelledby="trl-docs-h">
        <h3 id="trl-docs-h" class="trl-h3">Documents</h3>
        @if (a.documents.length) {
          <div class="trl-docs">
            @for (d of a.documents; track d.ref) {
              <button type="button" class="trl-doc" (click)="openDoc(d.ref)"><app-icon name="ri-file-text-line" [size]="18"></app-icon>{{ d.name }}</button>
            }
          </div>
        } @else {
          <p class="trl-muted">None attached.</p>
        }
        @if (docProblem()) { <p class="trl-problem" role="alert">{{ docProblem() }}</p> }
      </section>
    </article>
  `,
})
export class TrlSheetComponent {
  readonly app = input.required<TrlApplication>();
  /** Where the documents are read from: the desk's address or the trader's. */
  readonly docsPath = input<string>('/applications');
  /** The desk and its inspectors may record the road's width as measured. */
  readonly canMeasure = input(false);
  readonly changed = output<TrlApplication>();
  width: number | null = null;
  readonly measuring = signal(false);
  readonly measured = signal('');
  readonly measureProblem = signal('');
  /** A new application charged by its road, still with the desk. */
  readonly measurable = computed(() => {
    const a = this.app();
    return (a.status === 'WITH_DESK' || a.status === 'RETURNED') && (a.kind === 'NEW' || a.kind === 'PART_AREA') && a.tradeClass?.basis === 'AREA_ROAD';
  });

  measure(): void {
    if (!this.width) return;
    this.measuring.set(true);
    this.measured.set('');
    this.measureProblem.set('');
    this.trl.post<{ message: string; application: TrlApplication }>(`/applications/${encodeURIComponent(this.app().applicationNo)}/road-width`, { widthFt: this.width }).subscribe({
      next: (r) => {
        this.measuring.set(false);
        this.width = null;
        this.measured.set(r.message);
        this.changed.emit(r.application);
      },
      error: (e) => {
        this.measuring.set(false);
        this.measureProblem.set(errorText(e));
      },
    });
  }
  private trl = inject(TrlService);
  readonly date = dateText;
  readonly clockText = clockText;
  readonly checkText = CHECK_TEXT;
  readonly docProblem = signal('');

  readonly money = moneyWhole;
  readonly rupees = rupees;
  /** The part of the building it uses: "mobile tower, on the roof". */
  readonly inBuilding = computed(() => {
    const s = this.app().spot;
    return s ? [s.kindName, s.where].filter(Boolean).join(', ').toLowerCase() : '';
  });
  readonly status = computed(() => appStatusOf(this.app().status));

  /** For a change or a move: only the lines that differ, as the licence has them and as asked. */
  readonly changes = computed(() => {
    const ch = this.app().change;
    if (!ch) return [];
    const area = (s: TrlChangeSide) => `${s.areaSqft.toLocaleString('en-IN')} sq ft`;
    const lines: [string, (s: TrlChangeSide) => string][] = [
      ['Name', (s) => s.tradeName],
      ['Trade', (s) => s.trade],
      ['Area', area],
      ['Units', (s) => String(s.units)],
      ['Road in front', (s) => `${s.roadWidthFt} ft wide`],
      ['Owner', (s) => s.ownerName],
      ['Place', (s) => s.place || 'Not linked to a property'],
    ];
    const spot = this.inBuilding();
    return [...lines.map(([label, read]) => ({ label, before: read(ch.before), after: read(ch.after) })).filter((r) => r.before !== r.after), ...(spot ? [{ label: 'In the building', before: '', after: spot }] : [])];
  });
  readonly sumLabel = computed(() => {
    const a = this.app();
    if (a.kind === 'TEMPORARY') return 'Temporary stall';
    return a.tradeClass ? `Class ${a.tradeClass.code}` : '';
  });

  openDoc(ref: string): void {
    this.docProblem.set('');
    const tab = window.open('', '_blank');
    this.trl.blob(`${this.docsPath()}/${encodeURIComponent(this.app().applicationNo)}/documents/${ref}`).subscribe({
      next: (b) => {
        const url = URL.createObjectURL(b);
        if (tab) tab.location.href = url;
        else window.location.href = url;
        setTimeout(() => URL.revokeObjectURL(url), 60000);
      },
      error: (e) => {
        tab?.close();
        this.docProblem.set(errorText(e));
      },
    });
  }
}
