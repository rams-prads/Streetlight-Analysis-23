import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { TrlSuspect } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { dateText, moneyWhole } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, FieldComponent, PjTone, SidePanelComponent, SkeletonComponent, TagComponent } from '../../../../shared/ui';
import { SOURCE_ICON, errorText, inSentence, penaltyText } from '../../trl-utils';

/**
 * One place that may be trading without a licence (TRL-T13): which of the five records agree and what each says, the
 * signboard if the survey saw one, what a licence would cost there, and the visits so far. The licensing officer can close a
 * case that is plainly wrong; a new record at the place opens it again.
 */
@Component({
  selector: 'app-trl-evidence',
  standalone: true,
  imports: [FormsModule, RouterLink, IconComponent, ConfirmationComponent, FieldComponent, SidePanelComponent, SkeletonComponent, TagComponent],
  template: `
    <pj-side-panel class="trl-wide-panel" [open]="open()" [heading]="heading()" (closed)="closed.emit()">
      @if (s()) { <pj-tag pjPanelTag [tone]="tone()">{{ s()!.statusText }}</pj-tag> }
      @if (s(); as k) {
        <div class="trl-panel">
          <p class="trl-note"><span class="pj-mono">{{ k.ref }}</span>, ward {{ k.ward?.number }}, {{ k.ward?.name }}. First matched {{ date(k.foundOn) }}.
            @if (k.propertyUpin) { Property <span class="pj-mono">{{ k.propertyUpin }}</span>. }</p>

          <h3 class="trl-h3">{{ k.score }} of 5 records agree: {{ strengthText() }}</h3>
          <ul class="trl-records">
            @for (r of k.records; track r.code) {
              <li [class.off]="!r.items.length">
                <i aria-hidden="true"><app-icon [name]="icon[r.code]" [size]="18"></app-icon></i>
                <div>
                  <b>{{ r.name }}</b>
                  @for (x of r.items; track x.ref) {
                    <span class="trl-sub">{{ x.text }}
                      @if (x.sample) { <span class="trl-sample-tag">sample</span> } @else { <span class="trl-live-tag">from Property Tax</span> }</span>
                  } @empty { <span class="trl-sub">Nothing found</span> }
                </div>
              </li>
            }
          </ul>

          @if (k.signText) {
            <figure class="trl-signboard" aria-label="Signboard seen at the place">
              <svg viewBox="0 0 320 84" role="img" [attr.aria-label]="'Signboard: ' + k.signText">
                <rect width="320" height="84" class="trl-sign-bg"></rect>
                <rect x="6" y="6" width="308" height="72" class="trl-sign-rule"></rect>
                <text x="160" y="52" text-anchor="middle" class="trl-sign-text" [attr.textLength]="k.signText.length > 17 ? 288 : null"
                  [attr.lengthAdjust]="k.signText.length > 17 ? 'spacingAndGlyphs' : null">{{ k.signText.toUpperCase() }}</text>
              </svg>
              <figcaption class="trl-note">The board as the street survey photographed it.</figcaption>
            </figure>
          }

          @if (k.outcome) { <blockquote class="trl-quote">{{ k.outcome }}</blockquote> }
          @if (k.licence; as l) {
            <p>Licence <a class="pj-link pj-mono" [routerLink]="['/modules/trl/trades', l.licenceNo]">{{ l.licenceNo }}</a>, {{ l.name }}.</p>
          }

          <h3 class="trl-h3">If it is a trade</h3>
          <p>
            @if (k.estimate; as e) {
              A licence for {{ inSentence(e.trade) }} here costs about <b>{{ money(e.fee) }}</b> a year, on the {{ e.areaSqft.toLocaleString('en-IN') }} sq ft
              Property Tax records for trade use.
            } @else {
              The fee is worked out on the trade and the area found at the visit.
            }
            A trade found running must apply within {{ k.penalty.replyDays }} days, and its first fee carries a one-time penalty: {{ steps() }}.
            @if (k.penalty.nowPercent !== null && k.status === 'NOTICE') { Applying today, it is <b>{{ k.penalty.nowPercent }}%</b>. }
          </p>

          @if (k.visits.length) {
            <h3 class="trl-h3">Visits</h3>
            <ol class="trl-events">
              @for (v of k.visits; track v.id) {
                <li><time [attr.datetime]="v.doneOn || v.dueOn">{{ date(v.doneOn || v.dueOn) }}</time>
                  <span>{{ v.status === 'DONE' ? visitText(v.result) + ', ' + v.inspector + (v.note ? ': ' + v.note : '') : 'To be visited by ' + v.inspector }}</span></li>
              }
            </ol>
          }

          @if (closedMsg()) {
            <pj-confirmation heading="Case closed" refLabel="Case" [reference]="k.ref"><p>{{ closedMsg() }}</p></pj-confirmation>
          } @else if (canManage() && (k.status === 'NEW' || k.status === 'NOTICE')) {
            <details class="trl-move">
              <summary>Close the case without a visit</summary>
              <pj-field label="Why" hint="Such as a record that belongs to the house next door">
                <textarea class="pj-input" name="reason" rows="2" maxlength="1000" [(ngModel)]="reason"></textarea>
              </pj-field>
              <p><button type="button" class="pj-btn pj-btn-secondary" [disabled]="busy()" (click)="close()">Close the case</button></p>
            </details>
          }
          @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
        </div>
      } @else if (problem()) {
        <p class="trl-problem" role="alert">{{ problem() }}</p>
      } @else {
        <div aria-busy="true"><pj-skeleton width="60%" /><pj-skeleton shape="block" height="220px" /></div>
      }
      <div pjPanelFoot class="trl-foot"><button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button></div>
    </pj-side-panel>
  `,
})
export class TrlEvidenceComponent {
  readonly open = input(false);
  readonly caseRef = input.required<string>();
  readonly permissions = input<string[]>([]);
  readonly closed = output<void>();
  readonly changed = output<void>();
  private trl = inject(TrlService);
  readonly s = signal<TrlSuspect | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly closedMsg = signal('');
  readonly icon = SOURCE_ICON;
  readonly inSentence = inSentence;
  readonly money = moneyWhole;
  readonly date = dateText;
  reason = '';

  readonly canManage = computed(() => this.permissions().includes('unlicensed.manage'));
  readonly heading = computed(() => {
    const k = this.s();
    return k ? [k.door, k.road].filter(Boolean).join(', ') || `Case ${k.ref}` : 'Place';
  });
  readonly strengthText = computed(() => ({ STRONG: 'a strong case', LIKELY: 'likely a trade', WEAK: 'a weak case' })[this.s()?.strength ?? 'WEAK']);
  readonly steps = computed(() => penaltyText(this.s()?.penalty.steps ?? []));
  readonly tone = computed<PjTone>(() => {
    const st = this.s()?.status;
    return st === 'NOTICE' ? 'pending' : st === 'LICENSED' ? 'done' : st === 'CLOSED' ? 'neutral' : 'info';
  });

  constructor() {
    effect(() => {
      const open = this.open();
      const ref = this.caseRef();
      untracked(() => {
        if (!open || !ref) return;
        this.s.set(null);
        this.problem.set('');
        this.closedMsg.set('');
        this.reason = '';
        this.load(ref);
      });
    });
  }

  private load(ref: string): void {
    this.trl.get<TrlSuspect>(`/unlicensed/${encodeURIComponent(ref)}`).subscribe({ next: (k) => this.s.set(k), error: (e) => this.problem.set(errorText(e)) });
  }

  visitText(result: string | null): string {
    return { TRADING: 'Found trading', NOT_A_TRADE: 'No trade at the place', NOT_FOUND: 'Nothing found' }[result ?? ''] ?? 'Visited';
  }

  close(): void {
    const k = this.s();
    if (!k) return;
    if (this.reason.trim().length < 5) return this.problem.set('Say why the case is closed, in a few words.');
    this.busy.set(true);
    this.problem.set('');
    this.trl.post<{ message: string }>(`/unlicensed/${encodeURIComponent(k.ref)}/close`, { reason: this.reason.trim() }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.closedMsg.set(r.message);
        this.load(k.ref);
        this.changed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
