import { Component, Input } from '@angular/core';
import { GrvAccess } from '../../../core/models/grv.model';
import { GrvStatusLookupComponent } from '../parts/grv-status-lookup.component';

/** The desk and the call centre answer "what do I owe" and "where is my application" from the live records (SRS GRV-FR-025). */
@Component({
  selector: 'app-grv-status-find',
  standalone: true,
  imports: [GrvStatusLookupComponent],
  template: `
    <div class="ptx-card grv-lookup">
      <app-grv-status-lookup [staff]="true" />
    </div>`,
})
export class GrvStatusFindComponent {
  @Input() access!: GrvAccess;
}
