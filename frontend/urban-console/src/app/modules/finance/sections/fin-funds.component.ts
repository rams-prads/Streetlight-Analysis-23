import { Component, input } from '@angular/core';
import { FinAccess } from '../../../core/models/fin.model';
import { FinCodeListComponent } from './fin-code-list.component';

/** Funds and functions (FIN-F02 first part): whose money it is, and what civic function it is for. */
@Component({
  selector: 'app-fin-funds',
  standalone: true,
  imports: [FinCodeListComponent],
  template: `
    <div class="fin-two">
      <app-fin-code-list path="/funds" noun="fund" heading="Funds" about="Money kept apart, each with its own voucher numbers"
        [canManage]="access().permissions.includes('masters.manage')" />
      <app-fin-code-list path="/functions" noun="function" heading="Functions" about="The civic work money is earned or spent on"
        [canManage]="access().permissions.includes('masters.manage')" />
    </div>
  `,
})
export class FinFundsComponent {
  readonly access = input.required<FinAccess>();
}
