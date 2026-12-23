import { Component, computed, inject, input } from '@angular/core';
import { Router } from '@angular/router';
import { WaterAccess } from '../../../../core/models/water.model';
import { WaterService } from '../../../../core/services/water.service';
import { WorkRegisterComponent } from '../../../../shared/register';
import { WaterPhotoComponent } from '../../dialogs/water-photo.component';
import { Kind, serviceSpec } from './service-registers';

/** One of the lists in service-registers.ts, with the photo and papers of the open record. */
@Component({
  selector: 'app-water-service-list',
  standalone: true,
  imports: [WaterPhotoComponent, WorkRegisterComponent],
  template: `
    <ng-template #more let-x>
      @if (spec().photo?.(x); as ref) { <div class="wtr-photos"><app-water-photo [ref]="ref" alt="Photo on the record" /></div> }
      @for (ref of x.replyDocuments || []; track ref; let i = $index) { <div class="wtr-photos"><app-water-photo [ref]="ref" [alt]="'Paper ' + (i + 1) + ' with the reply'" /></div> }
    </ng-template>
    <pj-work-register [spec]="spec()" [api]="water" [more]="more" />
  `,
})
export class WaterServiceListComponent {
  readonly access = input.required<WaterAccess>();
  readonly kind = input.required<Kind>();
  readonly water = inject(WaterService);
  private readonly router = inject(Router);
  readonly spec = computed(() => serviceSpec(this.kind(), this.access(), this.water, () => void this.router.navigate(['/modules/wtr/approvals'])));
}
