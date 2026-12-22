import { Component, ViewEncapsulation, inject, input, model } from '@angular/core';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { HAPPINESS } from '../grv-utils';

/** The three faces: happy, neither, unhappy. The same question everywhere the city asks how it did. */
@Component({
  selector: 'app-grv-faces',
  standalone: true,
  imports: [IconComponent],
  styleUrl: './grv-faces.component.scss',
  encapsulation: ViewEncapsulation.None,
  template: `
    <div class="grv-moods">
      @for (h of moods; track h.level) {
        <button type="button" class="grv-mood-btn" [class]="h.level.toLowerCase()" [attr.aria-pressed]="value() === h.level" [disabled]="disabled()" (click)="value.set(h.level)">
          <app-icon [name]="h.icon" [size]="32"></app-icon> {{ i18n.L(h.en, h.te) }}</button>
      }
    </div>`,
})
export class GrvFacesComponent {
  readonly value = model<any>('');
  readonly disabled = input(false);
  readonly i18n = inject(GrvI18nService);
  readonly moods = HAPPINESS;
}
