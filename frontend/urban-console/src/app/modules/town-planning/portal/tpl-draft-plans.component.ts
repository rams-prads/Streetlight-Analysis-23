import { Component, OnInit, computed, inject, input, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { TplOptions, TplPlan } from '../../../core/models/tpl.model';
import { PtxI18nService } from '../../../core/services/ptx-i18n.service';
import { TplService } from '../../../core/services/tpl.service';
import { dateText } from '../../../shared/format/pj-format';
import { Ask, AskDialogComponent } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { UchPapersComponent } from '../../user-charges/parts/uch-parts';
import { TplMapComponent } from '../parts/tpl-map.component';

type Open = TplPlan & { refType: 'PLAN' | 'CASE' | 'ROAD'; mine: { objectionNo: string; text: string; state: string; answer: string | null; createdAt: string }[] };

const OBJECT_AT = { PLAN: (no: string) => `/plans/${no}/objections`, CASE: (no: string) => `/cases/${no}/object`, ROAD: (no: string) => `/road-works/${no}/object` };
/** An objection to a plan, a public notice or a road to be widened. */
export function objectAsk(p: { refType: 'PLAN' | 'CASE' | 'ROAD'; planNo: string; name: string; nameTe: string | null }, te = false): Ask {
  const L = (en: string, t: string) => (te ? t : en);
  return {
    heading: L('Send an objection', 'అభ్యంతరం పంపండి'), intro: L(`About ${p.name}. The planning office answers each one.`, `${p.nameTe || p.name} గురించి. ప్రతి అభ్యంతరానికి కార్యాలయం జవాబిస్తుంది.`), path: OBJECT_AT[p.refType](encodeURIComponent(p.planNo)), saveText: L('Send it', 'పంపండి'), te,
    fields: [
      { key: 'person', label: L('Your name', 'మీ పేరు'), kind: 'text', min: 3 }, { key: 'mobile', label: L('Mobile number', 'మొబైల్ నంబరు'), kind: 'mobile', hint: L('The answer is sent here', 'జవాబు ఇక్కడికి వస్తుంది') },
      { key: 'text', label: L('What you object to, and why', 'మీ అభ్యంతరం, కారణం'), kind: 'long', min: 10 }, { key: 'at', label: L('The place it is about', 'దేని గురించిన స్థలం'), kind: 'shape', shape: 'point', optional: true },
    ],
    body: ({ at, ...v }) => ({ ...v, longitude: at?.coordinates?.[0] ?? null, latitude: at?.coordinates?.[1] ?? null }),
  };
}

/** Plans open for objections, each on a map with what it changes; an objection is sent from here and its answer comes back here. */
@Component({
  selector: 'app-tpl-draft-plans',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, RouterLink, TplMapComponent, UchPapersComponent],
  template: `
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span></div> }
    @if (failed()) { <pj-error-state [te]="te()" [heading]="L('We could not load the plans', 'ప్రణాళికలు తెరవలేకపోయాం')" (retry)="load()" /> }
    @else if (rows(); as plans) {
      @for (p of plans; track p.planNo) {
        <article class="uch-card tpl-open-plan" [attr.aria-labelledby]="'p-' + p.planNo">
          <div class="uch-block-head"><h2 [id]="'p-' + p.planNo">{{ (te() && p.nameTe) || p.name }}</h2><pj-tag tone="pending">{{ L('Object until', 'అభ్యంతరాల గడువు') }} {{ date(p.objectionsUntil!, lang()) }}</pj-tag></div>
          <div class="tpl-open-cols">
            <app-tpl-map [marked]="p.features" [browse]="true" [te]="te()" [start]="{ landUse: false, areas: false }" [label]="p.name" height="min(56vh, 440px)" />
            <div class="uch-side">
              @if ((te() && p.aboutTe) || p.about; as about) { <p>{{ about }}</p> }
              <h3>{{ L('What it changes', 'మార్పులు') }}</h3>
              <ul class="uch-dots">@for (f of p.features.slice(0, 8); track f.id) { <li><b>{{ f.name || f.key }}</b>: {{ L(f.change, f.changeTe) }}</li> }</ul>
              @if (p.features.length > 8) { <p class="ptx-muted">{{ L('and ' + (p.features.length - 8) + ' more on the map', 'మ్యాప్‌పై మరో ' + (p.features.length - 8)) }}</p> }
              @if (p.papers.length) { <h3>{{ L('Papers', 'పత్రాలు') }}</h3><app-uch-papers [papers]="p.papers" /> }
              @if (!o().username) { <p><a class="pj-btn pj-btn-main" routerLink="/modules/tpl/draft-plans">{{ L('Sign in to object', 'అభ్యంతరం చెప్పడానికి సైన్ ఇన్ చేయండి') }}</a></p> }
              @if (canObject()) { <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="asking.set(object(p, te()))">{{ L('Send an objection', 'అభ్యంతరం పంపండి') }}</button></div> }
              @if (p.mine.length) { <h3>{{ L('What you sent', 'మీరు పంపినవి') }}</h3><ul class="uch-lines">@for (m of p.mine; track m.objectionNo) { <li><div><b>{{ m.text }}</b><small>{{ m.objectionNo }}, {{ date(m.createdAt, lang()) }}. {{ m.answer || L('Not answered yet', 'ఇంకా జవాబు రాలేదు') }}</small></div></li> }</ul> }
            </div>
          </div>
        </article>
      } @empty { <pj-empty-state icon="ri-discuss-line" [heading]="L('No plan is open for objections now', 'ఇప్పుడు అభ్యంతరాల కోసం ప్రణాళికలు లేవు')" [text]="L('When the city changes its plan, it appears here with the last day to object.', 'నగరం ప్రణాళికను మార్చినప్పుడు, చివరి తేదీతో ఇక్కడ కనిపిస్తుంది.')" /> }
    } @else { <pj-skeleton shape="block" height="460px" /> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="sent($event)" /> }
  `,
})
export class TplDraftPlansComponent implements OnInit {
  readonly o = input.required<TplOptions>();
  readonly api = inject(TplService);
  private i18n = inject(PtxI18nService);
  readonly te = computed(() => this.i18n.lang() === 'te');
  readonly lang = computed<'en' | 'te'>(() => (this.te() ? 'te' : 'en'));
  readonly canObject = computed(() => this.o().can.includes('portal.use'));
  readonly rows = signal<Open[] | null>(null);
  readonly failed = signal(false);
  readonly done = signal('');
  readonly asking = signal<Ask | null>(null);
  readonly date = dateText;
  readonly object = objectAsk;

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.api.get<Open[]>('/open-plans').subscribe({ next: (x) => this.rows.set(x), error: () => this.failed.set(true) });
  }

  L(en: string, te: string): string {
    return this.te() ? te : en;
  }

  sent(r: { text: string } | null): void {
    this.asking.set(null);
    if (!r) return;
    this.done.set(r.text);
    this.load();
  }
}
