import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { TrlCertificate } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { SidePanelComponent, SkeletonComponent } from '../../../../shared/ui';
import { TrlCertificateComponent } from '../../shared/trl-certificate.component';
import { errorText } from '../../trl-utils';

/** A licence in force, as it prints, with a button to print it. `path` is where the certificate is read from. */
@Component({
  selector: 'app-trl-certificate-panel',
  standalone: true,
  imports: [SidePanelComponent, SkeletonComponent, TrlCertificateComponent],
  template: `
    <pj-side-panel class="trl-wide-panel" [open]="open()" [heading]="'Licence ' + licenceNo()" (closed)="closed.emit()">
      @if (problem()) {
        <p class="trl-problem" role="alert">{{ problem() }}</p>
      } @else if (cert(); as c) {
        <app-trl-certificate [cert]="c" />
      } @else {
        <div aria-busy="true"><pj-skeleton width="60%" height="28px" /><pj-skeleton shape="block" height="320px" /></div>
      }
      <div pjPanelFoot class="trl-foot">
        <button type="button" class="pj-btn pj-btn-main" [disabled]="!cert()" (click)="print()">Print the licence</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class TrlCertificatePanelComponent {
  readonly open = input(false);
  readonly licenceNo = input.required<string>();
  readonly path = input.required<string>();
  readonly closed = output<void>();
  private trl = inject(TrlService);
  readonly cert = signal<TrlCertificate | null>(null);
  readonly problem = signal('');

  constructor() {
    effect(() => {
      const open = this.open();
      const path = this.path();
      untracked(() => {
        if (!open) return;
        this.problem.set('');
        this.cert.set(null);
        this.trl.get<TrlCertificate>(path).subscribe({ next: (c) => this.cert.set(c), error: (e) => this.problem.set(errorText(e)) });
      });
    });
  }

  print(): void {
    document.body.classList.add('ptx-printing');
    window.print();
    document.body.classList.remove('ptx-printing');
  }
}
