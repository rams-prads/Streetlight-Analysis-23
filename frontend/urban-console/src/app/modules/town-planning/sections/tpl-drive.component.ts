import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { TplDrive, TplDriveCase, TplOptions } from '../../../core/models/tpl.model';
import { TplService } from '../../../core/services/tpl.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText, plural } from '../../../shared/format/pj-format';
import { Ask, AskDialogComponent } from '../../../shared/register';
import { PJ_UI, PjSummaryRow, PjTone } from '../../../shared/ui';
import { UchCityMapComponent, UchMark } from '../../user-charges/parts/uch-city-map.component';
import { UchPhotoComponent } from '../../user-charges/parts/uch-parts';
import { DRIVE_RESULT, TplDriveReportComponent } from '../parts/tpl-drive-report.component';
import { driveTag } from '../tpl-registers';
import { num, rupees } from '../tpl-utils';

const RESULT_TONE: Record<string, PjTone> = { REMOVED: 'done', OWNER: 'done', NOT_DONE: 'problem' };

/** One removal drive: the day, who comes, the places to clear on the map, and the report filled in on the spot. */
@Component({
  selector: 'app-tpl-drive',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, IconComponent, TplDriveReportComponent, UchCityMapComponent, UchPhotoComponent],
  template: `
    <button type="button" class="pj-link uch-back" (click)="navigate.emit('drives')"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> All drives</button>
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="done.set('')">Dismiss</button></div> }
    @if (failed()) { <pj-error-state heading="We could not open this drive" (retry)="load()" /> }
    @else if (d(); as x) {
      <header class="uch-card tpl-case-head">
        <div class="tpl-case-name"><h1>{{ x.title }}</h1><p>{{ date(x.plannedOn) }}@if (x.wardNumber) {, ward {{ x.wardNumber }}} <span class="pj-mono">{{ x.driveNo }}</span></p></div>
        <div class="tpl-case-now"><pj-tag [tone]="tag().tone">{{ tag().text }}</pj-tag><span>{{ x.state === 'DONE' ? x.cleared + ' of ' + x.cases + ' cleared' : plural(x.cases, 'case') + ' to clear' }}</span></div>
      </header>
      <div class="tpl-plan">
        <div class="tpl-case-map">
          @if (reporting()) { <app-tpl-drive-report [drive]="x" (closed)="reported($event)" /> } @else {
            @if (marks().length) { <app-uch-city-map [marks]="marks()" [label]="'Map of the places on ' + x.title" height="min(46vh, 400px)" (go)="navigate.emit($event)" /> }
            <section class="uch-card" aria-labelledby="td-list"><h2 id="td-list">{{ x.state === 'DONE' ? 'What happened at each' : 'Cases on the list' }}</h2>
              <ul class="uch-lines">@for (c of x.list; track c.caseNo) {
                <li><div><button type="button" class="pj-row-link" (click)="navigate.emit('applications/' + c.caseNo)">{{ c.title }}</button><small>{{ c.person || 'Owner not known' }}, {{ c.caseNo }}</small>
                    @if (c.said) { <p class="tpl-said">{{ c.said }}</p> }
                    @if (c.goods.length) { <p class="ptx-muted tpl-said">Taken: {{ taken(c) }}</p> }</div>
                  <span class="tpl-said-do">@if (c.result) { <pj-tag [tone]="tones[c.result]">{{ said(c) }}</pj-tag>@if (num(c.cost)) { <b>{{ rupees(c.cost) }}</b> } } @else { <pj-tag tone="neutral">{{ c.stateText }}</pj-tag> }</span></li>
              }</ul></section>
            @if (x.photos.length) { <section class="uch-card" aria-labelledby="td-ph"><h2 id="td-ph">Photos after clearing</h2><div class="tpl-photos">@for (p of x.photos; track p) { <app-uch-photo [ref]="p" [alt]="'Photo of ' + x.title + ' after clearing'" /> }</div></section> }
          }
        </div>
        <div class="uch-side">
          <section class="uch-card" [class.tpl-do]="x.can.report || x.can.callOff" aria-labelledby="td-do"><h2 id="td-do">{{ x.can.report || x.can.callOff ? 'Next step' : 'Where it stands' }}</h2>
            @if (x.can.report && !reporting()) { <div class="tpl-act"><button type="button" class="pj-btn pj-btn-main" (click)="reporting.set(true)">Report the drive</button></div> }
            @if (reporting()) { <p>Fill in what happened at each place, then send it.</p> }
            @else if (stands()) { <p>{{ stands() }}</p> }
            @if (x.can.callOff) { <div class="tpl-act"><button type="button" class="pj-btn pj-btn-danger" (click)="asking.set(callOff(x))">Call it off</button></div> }</section>
          <section class="uch-card" aria-labelledby="td-about"><h2 id="td-about">About it</h2><pj-summary-list [rows]="about()" /></section>
          @if (goods()) { <button type="button" class="pj-btn pj-btn-secondary" (click)="navigate.emit('goods')">See the goods taken</button> }
        </div>
      </div>
    } @else { <pj-skeleton shape="block" height="120px" /><pj-skeleton shape="block" height="420px" /> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class TplDriveComponent implements OnInit {
  readonly o = input.required<TplOptions>();
  readonly no = input.required<string>();
  readonly navigate = output<string>();
  readonly api = inject(TplService);
  readonly d = signal<TplDrive | null>(null);
  readonly failed = signal(false);
  readonly done = signal('');
  readonly reporting = signal(false);
  readonly asking = signal<Ask | null>(null);
  readonly date = dateText;
  readonly plural = plural;
  readonly rupees = rupees;
  readonly num = (v: any) => num(v) || 0;
  readonly tones = RESULT_TONE;
  readonly tag = computed(() => driveTag(this.d()!));
  readonly goods = computed(() => this.d()!.list.some((c) => c.goods.length));
  readonly marks = computed<UchMark[]>(() => this.d()!.list.filter((c) => c.latitude != null).map((c) => ({ id: c.caseNo, kind: 'booking', icon: 'ri-truck-line', lat: c.latitude!, lng: c.longitude!, title: c.title, text: c.result ? this.said(c) : c.person || 'Owner not known', go: `applications/${c.caseNo}`, full: c.result === 'NOT_DONE' })));
  readonly about = computed<PjSummaryRow[]>(() => {
    const x = this.d()!, out: [string, string | null][] = [['Day', dateText(x.plannedOn)], ['Police', x.police], ['Team', x.team], ['Cost', this.num(x.cost) ? rupees(x.cost) : null], [x.state === 'CALLED_OFF' ? 'Called off because' : 'Note', x.note]];
    return out.filter(([, v]) => v).map(([label, value]) => ({ label, value: value! }));
  });
  readonly stands = computed(() => {
    const x = this.d()!;
    if (x.state === 'DONE') return 'This drive is over and reported.';
    if (x.state === 'CALLED_OFF') return 'It was called off. Its cases went back to the removal list.';
    return x.can.report ? '' : x.late ? 'The building inspector still has to report it.' : `It can be reported on ${dateText(x.plannedOn)}.`;
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.api.get<TplDrive>(`/drives/${encodeURIComponent(this.no())}`).subscribe({ next: (x) => this.d.set(x), error: () => this.failed.set(!this.d()) });
  }

  said(c: TplDriveCase): string {
    return DRIVE_RESULT.find((r) => r.value === c.result)?.text || '';
  }

  taken(c: TplDriveCase): string {
    return c.goods.map((g) => `${g.quantity} x ${g.item}`).join(', ');
  }

  callOff(x: TplDrive): Ask {
    return { heading: `Call off ${x.title}`, intro: 'Its cases go back to the removal list for another day.', path: `/drives/${encodeURIComponent(x.driveNo)}/call-off`, saveText: 'Call it off', danger: true, fields: [{ key: 'reason', label: 'Why', kind: 'long', min: 5 }] };
  }

  reported(text: string | null): void {
    this.reporting.set(false);
    if (text) this.finish(text);
  }

  answered(r: { text: string } | null): void {
    this.asking.set(null);
    if (r) this.finish(r.text);
  }

  private finish(text: string): void {
    this.done.set(text);
    this.load();
  }
}
