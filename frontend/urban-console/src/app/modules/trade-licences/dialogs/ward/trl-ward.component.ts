import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { TrlWardDetail } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { moneyShort, moneyWhole } from '../../../../shared/format/pj-format';
import { SidePanelComponent, SkeletonComponent, TagComponent } from '../../../../shared/ui';
import { TrlShareComponent } from '../../shared/trl-share.component';
import { errorText } from '../../trl-utils';

/**
 * One ward (TRL-T20): how much of it holds a licence, what is left to do there (trades not renewed and what they owe, places
 * that may be unlicensed, inspections due), whose beat it is, and the way into each list, narrowed to the ward.
 */
@Component({
  selector: 'app-trl-ward',
  standalone: true,
  imports: [SidePanelComponent, SkeletonComponent, TagComponent, TrlShareComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="heading()" (closed)="closed.emit()">
      @if (w(); as k) {
        @if (k.low) { <pj-tag pjPanelTag tone="pending">Below {{ k.goodShare }}%</pj-tag> }
        <div class="trl-panel">
          <p class="trl-answer">{{ answer() }}</p>
          <app-trl-share [share]="k.share" [low]="k.low" [good]="k.goodShare" />
          <dl class="pj-summary">
            <div class="pj-summary-row"><dt>Licences in force</dt><dd>{{ n(k.inForce) }}</dd></div>
            <div class="pj-summary-row"><dt>Not renewed for this year</dt><dd>{{ n(k.notRenewed) }}@if (k.notRenewed) {, {{ whole(k.owed) }} owed with late fees}</dd></div>
            @if (k.suspended) { <div class="pj-summary-row"><dt>Suspended</dt><dd>{{ n(k.suspended) }}</dd></div> }
            <div class="pj-summary-row"><dt>Places likely trading without a licence</dt><dd>{{ n(k.likely) }}</dd></div>
            <div class="pj-summary-row"><dt>Licence fees collected this year</dt><dd>{{ short(k.fees) }}</dd></div>
            <div class="pj-summary-row"><dt>Inspector for the ward</dt><dd>{{ k.inspector || 'No inspector named' }}</dd></div>
            <div class="pj-summary-row"><dt>Inspections due within the week</dt>
              <dd>{{ n(k.inspectionsDue) }}@if (k.inspectionsOverdue) {, <span class="trl-clock-late">{{ k.inspectionsOverdue }} overdue</span>}</dd></div>
          </dl>
          <p class="trl-note">{{ k.note }}</p>
        </div>
      } @else if (problem()) {
        <p class="trl-problem" role="alert">{{ problem() }}</p>
      } @else {
        <div aria-busy="true"><pj-skeleton width="60%" /><pj-skeleton shape="block" height="220px" /></div>
      }
      <div pjPanelFoot class="trl-foot">
        @if (w(); as k) {
          @if (canUnlicensed() && k.likely) {
            <button type="button" class="pj-btn pj-btn-secondary" (click)="navigate.emit('unlicensed?wardId=' + k.wardId)">Places found here</button>
          }
          @if (k.notRenewed) {
            <button type="button" class="pj-btn pj-btn-main" (click)="navigate.emit('trades?show=none&wardId=' + k.wardId)">Trades not renewed</button>
          } @else {
            <button type="button" class="pj-btn pj-btn-main" (click)="navigate.emit('trades?wardId=' + k.wardId)">Trades in this ward</button>
          }
        } @else {
          <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
        }
      </div>
    </pj-side-panel>
  `,
})
export class TrlWardComponent {
  readonly open = input(false);
  readonly wardId = input.required<string>();
  readonly permissions = input<string[]>([]);
  readonly closed = output<void>();
  readonly navigate = output<string>();
  private trl = inject(TrlService);
  readonly w = signal<TrlWardDetail | null>(null);
  readonly problem = signal('');
  readonly n = (v: number) => (v ?? 0).toLocaleString('en-IN');
  readonly short = moneyShort;
  readonly whole = moneyWhole;

  readonly canUnlicensed = computed(() => this.permissions().includes('unlicensed.view'));
  readonly heading = computed(() => {
    const k = this.w();
    return k ? `Ward ${k.number}, ${k.name}` : 'Ward';
  });
  readonly answer = computed(() => {
    const k = this.w()!;
    if (k.share === null) return 'No trade is known in this ward yet.';
    const left = k.notRenewed + k.suspended + k.likely;
    return `${k.share}% of the ${this.n(k.known)} trades known here hold a licence` + (left ? `; the other ${this.n(left)} do not.` : '.');
  });

  constructor() {
    effect(() => {
      const open = this.open();
      const id = this.wardId();
      untracked(() => {
        if (!open || !id) return;
        this.w.set(null);
        this.problem.set('');
        this.trl.get<TrlWardDetail>(`/reports/wards/${id}`).subscribe({ next: (w) => this.w.set(w), error: (e) => this.problem.set(errorText(e)) });
      });
    });
  }
}
