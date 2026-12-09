import { Component, input, output } from '@angular/core';
import { TrlPaid } from '../../../../core/models/trl.model';
import { SidePanelComponent } from '../../../../shared/ui';
import { TrlPayBoxComponent } from '../../portal/trl-pay-box.component';

/** Paying an approved application's fee from My licences; the licence shows the moment it is paid. */
@Component({
  selector: 'app-trl-pay-panel',
  standalone: true,
  imports: [SidePanelComponent, TrlPayBoxComponent],
  template: `
    <pj-side-panel class="trl-wide-panel" [open]="open()" [heading]="title()" (closed)="closed.emit()">
      @if (open()) { <app-trl-pay-box [applicationNo]="applicationNo()" [amount]="amount()" (done)="paid.emit($event)" /> }
      <div pjPanelFoot class="trl-foot"><button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button></div>
    </pj-side-panel>
  `,
})
export class TrlPayPanelComponent {
  readonly open = input(false);
  readonly applicationNo = input.required<string>();
  readonly title = input<string>('Pay the licence fee');
  readonly amount = input.required<number>();
  readonly closed = output<void>();
  readonly paid = output<TrlPaid>();
}
