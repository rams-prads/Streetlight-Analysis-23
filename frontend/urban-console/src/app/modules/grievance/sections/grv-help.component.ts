import { Component, inject, output } from '@angular/core';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { GrvChatComponent } from '../parts/grv-chat.component';
import { GrvGuidesComponent } from '../parts/grv-guides.component';

/** Help for citizens (SRS GRV-FR-026): ask the assistant, or read the guides beside it. */
@Component({
  selector: 'app-grv-help',
  standalone: true,
  imports: [GrvChatComponent, GrvGuidesComponent],
  template: `
    <div class="pj-citizen">
      <div>
        <h1 class="pj-citizen-title">{{ L('Help and answers', 'సహాయం, సమాధానాలు') }}</h1>
        <p class="pj-citizen-lead">{{ L('Ask in your own words, or find a guide. Answers about your dues and applications are read live.', 'మీ మాటల్లో అడగండి, లేదా మార్గదర్శి చూడండి. మీ బకాయిలు, దరఖాస్తుల సమాధానాలు ప్రస్తుత రికార్డుల నుంచి వస్తాయి.') }}</p>
      </div>
      <div class="pj-cols even">
        <section class="pj-citizen-section"><h2>{{ L('Ask a question', 'ప్రశ్న అడగండి') }}</h2><app-grv-chat (navigate)="navigate.emit($event)" /></section>
        <section class="pj-citizen-section"><h2>{{ L('Guides', 'మార్గదర్శకాలు') }}</h2><div><app-grv-guides [reader]="true" /></div></section>
      </div>
    </div>`,
})
export class GrvHelpComponent {
  readonly navigate = output<string>();
  private i18n = inject(GrvI18nService);
  readonly L = (en: string, te?: string) => this.i18n.L(en, te);
}
