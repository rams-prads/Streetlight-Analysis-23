import { HttpClient, HttpParams } from '@angular/common/http';
import { Component, OnInit, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { environment } from '../../../../environments/environment';
import { TrlPublicCheck } from '../../../core/models/trl.model';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText } from '../../../shared/format/pj-format';

/**
 * Check a licence (TRL-T01): anyone types the number printed on a licence, or scans its code, and sees whether it is genuine
 * and in force. No sign-in is needed, and nothing personal is shown. Used on the trader's portal and on the public page.
 */
@Component({
  selector: 'app-trl-check',
  standalone: true,
  imports: [FormsModule, IconComponent],
  template: `
    <div class="trl-verify">
      <form class="trl-verify-form" (submit)="$event.preventDefault(); check()" novalidate>
        <label class="pj-sr-only" for="trl-check-in">Licence number</label>
        <input id="trl-check-in" class="pj-input" name="no" [(ngModel)]="number" placeholder="Licence number, such as TL-100757" autocomplete="off" maxlength="30" />
        <button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()">Check</button>
      </form>
      @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
      <div aria-live="polite">
        @if (result(); as r) {
          @if (!r.found) {
            <div class="trl-vres bad"><app-icon name="ri-error-warning-line" [size]="28"></app-icon>
              <div><h2>No licence with this number</h2><p>Check the number on the licence. If a shop shows no licence, you can tell the city through its grievance desk.</p></div>
            </div>
          } @else {
            <div class="trl-vres" [class.ok]="r.state === 'IN_FORCE'" [class.bad]="r.state !== 'IN_FORCE'">
              <app-icon [name]="r.state === 'IN_FORCE' ? 'ri-shield-check-line' : 'ri-error-warning-line'" [size]="28"></app-icon>
              <div>
                <h2>{{ heading(r) }}</h2>
                <dl class="trl-vres-list">
                  <dt>{{ r.vending ? 'Certificate' : 'Licence' }}</dt><dd class="pj-mono">{{ r.licenceNo }}</dd>
                  <dt>{{ r.vending ? 'Vendor' : 'Trade name' }}</dt><dd>{{ r.tradeName }}</dd>
                  <dt>{{ r.vending ? 'Vends' : 'Trade' }}</dt><dd>{{ r.vending ? (r.trade || '').replace('Street vendor: ', '') : r.trade }}</dd>
                  <dt>Place</dt><dd>{{ r.place }}</dd>
                  <dt>{{ r.state === 'IN_FORCE' || r.state === 'NOT_STARTED' ? 'Valid' : r.state === 'SUSPENDED' ? 'Licence year to' : 'Ended' }}</dt><dd>{{ validText(r) }}</dd>
                </dl>
                <p class="trl-note">Issued by {{ r.city }}.</p>
              </div>
            </div>
          }
        }
      </div>
    </div>
  `,
})
export class TrlCheckComponent implements OnInit {
  /** The city whose register is checked. */
  readonly tenantId = input.required<string>();
  /** A number to check at once, from a scanned code. */
  readonly initial = input<string>('');
  private http = inject(HttpClient);
  number = '';
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly result = signal<TrlPublicCheck | null>(null);

  ngOnInit(): void {
    if (this.initial()) {
      this.number = this.initial();
      this.check();
    }
  }

  check(): void {
    const no = this.number.trim();
    if (no.length < 3) {
      this.problem.set('Type the licence number printed on the licence.');
      return;
    }
    this.busy.set(true);
    this.problem.set('');
    const params = new HttpParams().set('tenant', this.tenantId());
    this.http.get<TrlPublicCheck>(`${environment.apiUrl}/trl/public/licences/${encodeURIComponent(no)}`, { params }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.result.set(r);
      },
      error: () => {
        this.busy.set(false);
        this.problem.set('The check could not be made just now. Try again in a minute.');
      },
    });
  }

  heading(r: TrlPublicCheck): string {
    if (r.vending) {
      return r.state === 'IN_FORCE' ? 'This certificate of vending is genuine and in force'
        : r.state === 'CANCELLED' ? 'This certificate of vending was cancelled by the city' : 'This certificate of vending has ended';
    }
    switch (r.state) {
      case 'IN_FORCE':
        return 'This licence is genuine and in force';
      case 'NOT_STARTED':
        return 'This temporary licence is genuine; it starts later';
      case 'CLOSED':
        return 'This licence is closed';
      case 'NOT_RENEWED':
        return 'This licence has ended and was not renewed';
      case 'SUSPENDED':
        return 'This licence is suspended; the trade may not run for now';
      case 'CANCELLED':
        return 'This licence was cancelled by the city';
      default:
        return 'This licence has ended';
    }
  }

  validText(r: TrlPublicCheck): string {
    if (r.state === 'CLOSED' && r.closedOn) return dateText(r.closedOn);
    if (r.state === 'IN_FORCE' || r.state === 'NOT_STARTED') return r.validFrom ? `${dateText(r.validFrom)} to ${dateText(r.validTo)}` : `To ${dateText(r.validTo)}`;
    return r.validTo ? dateText(r.validTo) : '';
  }
}
