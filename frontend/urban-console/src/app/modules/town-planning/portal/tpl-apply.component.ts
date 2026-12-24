import { Component, computed, inject, input, output, signal } from '@angular/core';
import { TplKind, TplOptions } from '../../../core/models/tpl.model';
import { KeycloakAuthService } from '../../../core/services/keycloak.service';
import { PtxI18nService } from '../../../core/services/ptx-i18n.service';
import { TplService } from '../../../core/services/tpl.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { Ask, AskDialogComponent, refusalText } from '../../../shared/register';
import { openAsk } from '../tpl-fields';

export const KIND_ICON: Record<string, string> = {
  CERTIFICATE: 'ri-file-shield-2-line', LAND_USE: 'ri-swap-box-line', LAYOUT: 'ri-layout-grid-line', PLOTS: 'ri-layout-column-line', LRS: 'ri-file-edit-line', BRS: 'ri-building-2-line', HOARDING: 'ri-advertisement-line', TOWER: 'ri-signal-tower-line', ILLEGAL: 'ri-alarm-warning-line', ENCROACH: 'ri-barricade-line',
};

/** Every permission and certificate a person may ask for; each opens its own form, and the application opens once it is sent. */
@Component({
  selector: 'app-tpl-apply',
  standalone: true,
  imports: [AskDialogComponent, IconComponent],
  template: `
    @if (problem()) { <div class="ptx-alert ptx-notice error" role="alert"><span>{{ problem() }}</span></div> }
    <ul class="tpl-kinds">@for (k of kinds(); track k.kind) {
      <li><button type="button" class="uch-card" (click)="open(k)"><app-icon [name]="icon[k.kind] || 'ri-file-add-line'" [size]="28"></app-icon><b>{{ (te() && k.nameTe) || k.name }}</b><span>{{ (te() && k.aboutTe) || k.about }}</span></button></li>
    }</ul>
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="sent($event)" /> }
  `,
})
export class TplApplyComponent {
  readonly o = input.required<TplOptions>();
  readonly navigate = output<string>();
  readonly api = inject(TplService);
  private i18n = inject(PtxI18nService);
  private auth = inject(KeycloakAuthService);
  readonly te = computed(() => this.i18n.lang() === 'te');
  readonly kinds = computed(() => this.o().kinds.filter((k) => k.open));
  readonly icon = KIND_ICON;
  readonly asking = signal<Ask | null>(null);
  readonly problem = signal('');

  open(k: TplKind): void {
    this.problem.set('');
    this.api.get<any>(`/case-kinds/${k.kind}/form`).subscribe({ next: (f) => this.asking.set(openAsk(f, { person: this.auth.userProfile()?.name }, this.te())), error: (e) => this.problem.set(refusalText(e)) });
  }

  /** What was sent opens by itself: its fee or its next step is there. */
  sent(r: { answer: any } | null): void {
    this.asking.set(null);
    if (r) this.navigate.emit(`applications/${r.answer.caseNo}`);
  }
}
