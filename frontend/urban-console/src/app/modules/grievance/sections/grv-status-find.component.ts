import { Component, Input } from '@angular/core';
import { GrvAccess } from '../../../core/models/grv.model';
import { GrvGuidesComponent } from '../parts/grv-guides.component';
import { GrvStatusLookupComponent } from '../parts/grv-status-lookup.component';

/** The desk and the call centre answer "what do I owe" and "where is my application" from the live records (SRS GRV-FR-025). */
@Component({
  selector: 'app-grv-status-find',
  standalone: true,
  imports: [GrvStatusLookupComponent, GrvGuidesComponent],
  template: `
    <div class="pj-cols even">
      <section class="ptx-card" aria-label="Look up a number"><app-grv-status-lookup [staff]="true" /></section>
      <section class="ptx-card" aria-labelledby="grv-guides-h">
        <h2 id="grv-guides-h" class="grv-card-title">Guides and papers to bring</h2>
        <app-grv-guides />
      </section>
    </div>`,
})
export class GrvStatusFindComponent {
  @Input() access!: GrvAccess;
}
