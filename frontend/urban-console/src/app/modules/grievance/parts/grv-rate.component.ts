import { Component, OnInit, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Page } from '../../../core/models/ptx.model';
import { GrvAsk } from '../../../core/models/grv.model';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { GrvService } from '../../../core/services/grv.service';
import { FieldComponent } from '../../../shared/ui';
import { grvErrorText } from '../grv-utils';
import { GrvFacesComponent } from './grv-faces.component';

/**
 * The one question about a payment or an application (SRS GRV-FR-030). It shows only when the city can take the answer, so it can
 * sit on any module's confirmation page: nothing appears for staff, or where Grievance is not in use.
 */
@Component({
  selector: 'app-grv-rate',
  standalone: true,
  imports: [FormsModule, FieldComponent, GrvFacesComponent],
  host: { class: 'grv-rate' },
  template: `
    @if (done()) { <p role="status">{{ i18n.L('Thank you. This helps the city do better.', 'ధన్యవాదాలు. ఇది నగరం మెరుగుపడటానికి సహాయపడుతుంది.') }}</p> }
    @else if (open()) {
      <fieldset class="no-print">
        <legend>{{ question() || i18n.L('How did it go?', 'ఎలా జరిగింది?') }}</legend>
        <app-grv-faces [(value)]="level" [disabled]="busy()" />
        @if (level()) {
          <pj-field [label]="i18n.L('Anything to add', 'ఇంకేమైనా చెప్పాలా')" [optional]="true"><textarea class="pj-input" rows="2" maxlength="1000" name="comment" [(ngModel)]="comment"></textarea></pj-field>
          @if (error()) { <p class="pj-field-error" role="alert">{{ error() }}</p> }
          <button type="button" class="pj-btn pj-btn-secondary" (click)="send()" [disabled]="busy()" [attr.aria-busy]="busy()">{{ i18n.L('Send', 'పంపండి') }}</button>
        }
      </fieldset>
    }`,
})
export class GrvRateComponent implements OnInit {
  readonly kind = input.required<'PAYMENT' | 'APPLICATION'>();
  readonly reference = input.required<string>();
  readonly question = input('');
  /** Already known to be waiting for an answer: no need to ask the server first. */
  readonly known = input(false);
  readonly sent = output<void>();
  private grv = inject(GrvService);
  readonly i18n = inject(GrvI18nService);
  readonly open = signal(false);
  readonly done = signal(false);
  readonly busy = signal(false);
  readonly error = signal('');
  readonly level = signal('');
  comment = '';

  ngOnInit(): void {
    if (this.known()) this.open.set(true);
    else this.grv.get<Page<GrvAsk>>('/feedback/asks', { search: this.reference(), limit: 1 }).subscribe({ next: (p) => this.open.set(p.total > 0), error: () => this.open.set(false) });
  }

  send(): void {
    this.busy.set(true);
    this.error.set('');
    this.grv.post('/feedback', { kind: this.kind(), reference: this.reference(), level: this.level(), comment: this.comment.trim() || null }).subscribe({
      next: () => { this.busy.set(false); this.done.set(true); this.sent.emit(); },
      error: (e) => { this.busy.set(false); this.error.set(grvErrorText(e)); },
    });
  }
}
