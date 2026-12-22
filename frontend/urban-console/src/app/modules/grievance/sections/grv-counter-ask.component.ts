import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { GrvAccess } from '../../../core/models/grv.model';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { GrvService } from '../../../core/services/grv.service';
import { PJ_UI } from '../../../shared/ui';
import { grvErrorText } from '../grv-utils';
import { SERVICES } from '../knowledge-utils';
import { GrvFacesComponent } from '../parts/grv-faces.component';

/** The question put to people as they leave a counter (SRS GRV-FR-030). Stays on the same service, ready for the next person. */
@Component({
  selector: 'app-grv-counter-ask',
  standalone: true,
  imports: [...PJ_UI, FormsModule, GrvFacesComponent],
  template: `
    <section class="ptx-home-panel grv-counter-ask">
      <div class="grv-form">
        <pj-field label="The visit was about"><select class="pj-input" name="module" [(ngModel)]="module">@for (s of services; track s.code) { <option [value]="s.code">{{ s.text }}</option> }</select></pj-field>
        <pj-field label="Ward they live in" [optional]="true">
          <select class="pj-input" name="ward" [(ngModel)]="ward"><option value="">Not known</option>@for (w of access.wards; track w.wardId) { <option [value]="w.wardId">{{ w.wardNumber }} · {{ w.wardName }}</option> }</select>
        </pj-field>
        <fieldset class="grv-question">
          <legend>How was your visit today? <span lang="te">ఈ రోజు మీ సందర్శన ఎలా ఉంది?</span></legend>
          <app-grv-faces [(value)]="level" [disabled]="busy()" />
        </fieldset>
        <pj-field label="Anything they want to add" [optional]="true"><textarea class="pj-input" rows="2" maxlength="1000" name="comment" [(ngModel)]="comment"></textarea></pj-field>
        @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
        <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="save()" [disabled]="busy()" [attr.aria-busy]="busy()">Save the answer</button>
          @if (count()) { <span role="status">Saved. {{ count() }} since you opened this page.</span> }</div>
        <p class="ptx-cell-note">Nothing about the person is kept, only the answer.</p>
      </div>
    </section>`,
})
export class GrvCounterAskComponent implements OnInit {
  @Input() access!: GrvAccess;
  private grv = inject(GrvService);
  readonly i18n = inject(GrvI18nService);
  readonly services = SERVICES;
  readonly level = signal('');
  readonly busy = signal(false);
  readonly error = signal('');
  readonly count = signal(0);
  module = '';
  ward = '';
  comment = '';

  ngOnInit(): void {
    this.module = this.services[0].code;
  }

  save(): void {
    this.error.set(this.level() ? '' : 'Choose one of the three faces.');
    if (!this.level()) return;
    this.busy.set(true);
    this.grv.post('/feedback/counter', { moduleCode: this.module, wardId: this.ward || null, level: this.level(), comment: this.comment.trim() || null }).subscribe({
      next: () => { this.busy.set(false); this.count.update((n) => n + 1); this.level.set(''); this.comment = ''; this.ward = ''; },
      error: (e) => { this.busy.set(false); this.error.set(grvErrorText(e)); },
    });
  }
}
