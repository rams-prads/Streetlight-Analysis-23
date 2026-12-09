import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { TrlNoticePreview } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { dateText, moneyWhole } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, SidePanelComponent, SkeletonComponent } from '../../../../shared/ui';
import { errorText } from '../../trl-utils';

/**
 * Renewal notices to every trade whose licence ended and has not been renewed (TRL-T07): how many go by SMS and how many by
 * post, what they owe in all, and what one says, before they are sent.
 */
@Component({
  selector: 'app-trl-notices',
  standalone: true,
  imports: [ConfirmationComponent, SidePanelComponent, SkeletonComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="preview() ? 'Send ' + preview()!.count.toLocaleString('en-IN') + ' renewal notices' : 'Renewal notices'" (closed)="closed.emit()">
      @if (sent(); as s) {
        <pj-confirmation heading="Notices sent" refLabel="Notices" [reference]="s.count.toLocaleString('en-IN')">
          <p>{{ s.sms.toLocaleString('en-IN') }} by SMS and {{ s.post.toLocaleString('en-IN') }} by post. Each asks for the fee by {{ date(s.replyBy) }}, and each is on the trade's record.</p>
        </pj-confirmation>
      } @else if (preview(); as p) {
        <div class="trl-panel">
          <p>Each notice asks the trade to renew within {{ p.replyDays }} days{{ p.latePercent ? ' with the ' + p.latePercent + '% late fee' : '' }}, or to tell the city it has closed. Trades that do neither are checked on the next verification drive.</p>
          <dl class="pj-summary">
            <div class="pj-summary-row"><dt>By SMS</dt><dd>{{ p.sms.toLocaleString('en-IN') }}</dd></div>
            <div class="pj-summary-row"><dt>By post, no mobile on record</dt><dd>{{ p.post.toLocaleString('en-IN') }}</dd></div>
            <div class="pj-summary-row"><dt>Owed in all, with late fees</dt><dd>{{ money(p.owed) }}</dd></div>
          </dl>
          @if (p.example) {
            <h3 class="trl-h3">What a notice says</h3>
            <blockquote class="trl-quote">{{ p.example }}</blockquote>
            <p class="trl-note">Each trade's own number, name and amount go into its notice. Messages leave through the city's SMS service.</p>
          }
          @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
        </div>
      } @else if (problem()) {
        <p class="trl-problem" role="alert">{{ problem() }}</p>
      } @else {
        <div aria-busy="true"><pj-skeleton width="70%" /><pj-skeleton shape="block" height="140px" /></div>
      }
      <div pjPanelFoot class="trl-foot">
        @if (!sent() && preview()?.count) {
          <button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" (click)="send()">Send {{ preview()!.count.toLocaleString('en-IN') }} notices</button>
        }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class TrlNoticesComponent {
  readonly open = input(false);
  readonly closed = output<void>();
  readonly done = output<void>();
  private trl = inject(TrlService);
  readonly preview = signal<TrlNoticePreview | null>(null);
  readonly sent = signal<{ count: number; sms: number; post: number; replyBy: string } | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly money = moneyWhole;
  readonly date = dateText;

  constructor() {
    effect(() => {
      const open = this.open();
      untracked(() => {
        if (!open) return;
        this.preview.set(null);
        this.sent.set(null);
        this.problem.set('');
        this.trl.get<TrlNoticePreview>('/renewals/notices/preview').subscribe({ next: (p) => this.preview.set(p), error: (e) => this.problem.set(errorText(e)) });
      });
    });
  }

  send(): void {
    this.busy.set(true);
    this.problem.set('');
    this.trl.post<{ count: number; sms: number; post: number; replyBy: string }>('/renewals/notices', {}).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.sent.set(r);
        this.done.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
