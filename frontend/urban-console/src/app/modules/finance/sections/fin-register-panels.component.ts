import { Component, input } from '@angular/core';
import { FinFormPanelComponent } from '../dialogs/form-panel/fin-form-panel.component';
import { FinPickPanelComponent } from '../dialogs/pick-panel/fin-pick-panel.component';
import { FinRecord, FinRecordPanelComponent } from '../dialogs/record-panel/fin-record-panel.component';
import { FinVoucherPanelComponent } from '../dialogs/voucher-panel/fin-voucher-panel.component';
import { FinRegisterScreen } from './fin-register-screen';

/** The side panels of a register screen. The record panel comes first so that a form opened from it lies on top. */
@Component({
  selector: 'app-fin-panels',
  standalone: true,
  imports: [FinFormPanelComponent, FinPickPanelComponent, FinRecordPanelComponent, FinVoucherPanelComponent],
  template: `
    @let s = screen();
    <app-fin-record-panel [path]="s.recordPath()" [describe]="describe()" [open]="s.recordOpen()" [version]="s.version()" (closed)="s.recordOpen.set(false)" (changed)="s.refresh()" (voucher)="s.openVoucher($event)" />
    <app-fin-form-panel [form]="s.form()" [open]="s.formOpen()" (closed)="s.formOpen.set(false)" (saved)="s.saved($event)" />
    <app-fin-pick-panel [pick]="s.pick()" [open]="s.pickOpen()" (closed)="s.pickOpen.set(false)" (saved)="s.saved($event)" />
    <app-fin-voucher-panel [voucherId]="s.voucherId()" [open]="s.voucherOpen()" (closed)="s.voucherOpen.set(false)" (changed)="s.refresh()" (show)="s.openVoucher($event)" (edit)="s.voucherOpen.set(false)" />
  `,
})
export class FinPanelsComponent {
  readonly screen = input.required<FinRegisterScreen>();
  readonly describe = input<(data: any) => FinRecord>(() => ({ heading: '', rows: [] }));
}
