import { Component, input, output } from '@angular/core';
import { RouterLink } from '@angular/router';
import { TrlAccess } from '../../../core/models/trl.model';
import { TrlApplyComponent } from './trl-apply.component';
import { TrlCheckComponent } from './trl-check.component';
import { TrlMyComponent } from './trl-my.component';

/** The trader's side of Trade Licences: their licences, applying for one, and checking any licence. No staff menus. */
@Component({
  selector: 'app-trl-portal',
  standalone: true,
  imports: [RouterLink, TrlApplyComponent, TrlCheckComponent, TrlMyComponent],
  template: `
    <nav class="trl-portal-tabs no-print" aria-label="Trade licences">
      @for (t of tabs; track t.section) {
        <a [routerLink]="['/modules/trl', t.section]" [attr.aria-current]="current() === t.section ? 'page' : null">{{ t.label }}</a>
      }
    </nav>
    @switch (current()) {
      @case ('apply') { <app-trl-apply [access]="access()" (navigate)="navigate.emit($event)" /> }
      @case ('check') {
        <h1 class="trl-portal-h1">Check a trade licence</h1>
        <p class="trl-portal-lead">Type the number printed on a licence, or scan its code with a phone's camera.</p>
        <app-trl-check [tenantId]="access().tenantId" />
      }
      @default {
        <h1 class="trl-portal-h1">My licences</h1>
        <app-trl-my [access]="access()" (navigate)="navigate.emit($event)" />
      }
    }
  `,
})
export class TrlPortalComponent {
  readonly access = input.required<TrlAccess>();
  readonly section = input<string>('mine');
  readonly navigate = output<string>();
  readonly tabs = [
    { section: 'mine', label: 'My licences' },
    { section: 'apply', label: 'Apply for a licence' },
    { section: 'check', label: 'Check a licence' },
  ];
  current(): string {
    return this.tabs.some((t) => t.section === this.section()) ? this.section() : 'mine';
  }
}
