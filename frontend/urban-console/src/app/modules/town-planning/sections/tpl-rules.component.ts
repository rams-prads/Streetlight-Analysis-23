import { Component, OnInit, computed, inject, input, signal } from '@angular/core';
import { map } from 'rxjs/operators';
import { TplOptions } from '../../../core/models/tpl.model';
import { TplService } from '../../../core/services/tpl.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText, plural } from '../../../shared/format/pj-format';
import { Ask, AskDialogComponent, refusalText } from '../../../shared/register';
import { PJ_UI, PjRegister } from '../../../shared/ui';
import { AREA_GROUP, RULE_TEXT, can, dayFrom } from '../tpl-utils';

interface Version { versionNo: number; state: string; orderNo: string | null; reason: string; effectiveFrom: string; proposedBy: string; proposedAt: string; decidedBy: string | null; decidedAt: string | null; decisionNote: string | null }
interface Change { what: string; was: string; now: string }

const ANSWER: Record<string, { text: string; icon: string }> = { YES: { text: 'Allowed', icon: 'ri-check-line' }, ASK: { text: 'If the officer agrees', icon: 'ri-question-line' }, NO: { text: 'Not allowed', icon: 'ri-close-line' } };
/** Each table of the set: the column that says "up to", and the values beside it. */
export const RULE_TABLES = [
  { key: 'heightByRoad', heading: 'Height, by the road in front', upTo: 'Road up to', unit: 'm', cols: ['Highest building'], units: ['m'], blank: [999, 10] },
  { key: 'gaps', heading: 'Gaps to leave, by the building’s height', upTo: 'Building up to', unit: 'm', cols: ['Front', 'Back', 'Each side'], units: ['m', 'm', 'm'], blank: [999, 3, 3, 3] },
  { key: 'cover', heading: 'Plot that may be covered, by its size', upTo: 'Plot up to', unit: 'sq m', cols: ['Covered'], units: ['%'], blank: [9999999, 50] },
  { key: 'floorAreaByRoad', heading: 'Built-up area, by the road in front', upTo: 'Road up to', unit: 'm', cols: ['Times the plot'], units: [''], blank: [999, 2] },
] as const;

/** "9 m", or that the row holds for anything larger. */
export function upToText(v: number, unit: string): string {
  return v >= 999 && (unit !== 'sq m' || v >= 999999) ? 'Anything above' : `${v.toLocaleString('en-IN')} ${unit}`;
}

/** Building rules: the set in force as tables anyone can read, every set before it, and a new set written in the same tables and sent to the Commissioner. */
@Component({
  selector: 'app-tpl-rules',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, IconComponent],
  template: `
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="done.set('')">Dismiss</button></div> }
    @if (problem()) { <div class="ptx-alert ptx-notice error" role="alert"><span>{{ problem() }}</span></div> }
    @let r = list;
    <div class="uch-split tpl-rules">
      <section class="uch-block" aria-label="Sets of rules">
        <pj-filter-bar searchLabel="Search the sets" placeholder="Order, reason or number" [(query)]="r.search" (search)="r.reload()" [showFilters]="false" />
        @if (r.failed()) { <pj-error-state heading="We could not load the rules" (retry)="r.load()" /> } @else {
          <ul class="uch-pick" [attr.aria-busy]="r.loading()">
            @if (first()) { <li><button type="button" [attr.aria-pressed]="!picked()" (click)="now()"><b>As the city started</b><span>In force until the first change</span></button></li> }
            @for (v of r.rows(); track v.versionNo) { <li><button type="button" [attr.aria-pressed]="picked()?.versionNo === v.versionNo" [disabled]="editing()" (click)="open(v)"><b>From {{ date(v.effectiveFrom) }}</b><span>{{ v.orderNo || v.reason }}</span><pj-tag [tone]="state[v.state].tone">{{ state[v.state].text }}</pj-tag></button></li> }
          </ul>
          @if (r.total() > r.limit()) { <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="set" many="sets" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" /> }
        }
      </section>
      @if (rules(); as s) {
        <div class="uch-side">
          <section class="uch-card">
            <div class="uch-block-head"><h2>{{ editing() ? 'A new set of rules' : picked() ? 'From ' + date(picked()!.effectiveFrom) : 'In force now' }}</h2>
              <div class="pj-btn-row">
                @if (editing()) { <button type="button" class="pj-btn pj-btn-main" (click)="send()">Check and send it</button><button type="button" class="pj-btn pj-btn-secondary" (click)="stop()">Stop, change nothing</button> }
                @else {
                  @if (picked()?.state === 'PROPOSED' && may('rules.approve')) { <button type="button" class="pj-btn pj-btn-main" (click)="asking.set(decideAsk(true))">Approve</button><button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(decideAsk(false))">Refuse</button> }
                  @if (picked()?.state === 'PROPOSED' && may('rules.propose')) { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(takeBack())">Take it back</button> }
                  @if (may('rules.propose') && picked()?.state !== 'PROPOSED' && !waiting()) { <button type="button" class="pj-btn pj-btn-main" (click)="edit()">Propose a change</button> }
                }
              </div></div>
            @if (editing()) { <p class="ptx-muted">Change what is new and leave the rest. Nothing changes until the Commissioner approves it.</p> }
            @else if (picked(); as v) { <p>{{ v.reason }}</p><p class="ptx-muted">Proposed by {{ v.proposedBy }}@if (v.decidedBy) {, decided by {{ v.decidedBy }}}@if (v.decisionNote) {: {{ v.decisionNote }}}</p> }
            @if (waiting() && may('rules.propose') && !editing() && picked()?.state !== 'PROPOSED') { <p class="ptx-muted">A set is already with the Commissioner. The next can be written once it is decided.</p> }
            @if (s.isSample && !editing()) { <p class="tpl-rough"><app-icon name="ri-information-line" [size]="16"></app-icon> Heights, gaps and cover are samples until the city gives its own tables.</p> }
            @if (!editing() && changes().length) { <h3>What it changes</h3><ul class="tpl-diff">@for (c of changes(); track c.what) { <li><b>{{ c.what }}</b><span><s>{{ c.was }}</s><app-icon name="ri-arrow-right-line" [size]="14"></app-icon>{{ c.now }}</span></li> }</ul> }
          </section>
          <div class="tpl-tables" [class.editing]="editing()">
            @for (t of tables; track t.key) {
              <section class="uch-card" [attr.aria-label]="t.heading"><h3>{{ t.heading }}</h3>
                @if (s[t.key]?.length) {
                  <div class="pj-table-wrap"><table class="pj-table"><thead><tr><th scope="col">{{ t.upTo }}</th>@for (c of t.cols; track c) { <th scope="col" class="pj-num">{{ c }}</th> }@if (editing()) { <th><span class="pj-sr-only">Remove</span></th> }</tr></thead>
                    <tbody>@for (row of s[t.key]; track $index; let i = $index) { <tr>
                      <th scope="row">@if (editing() && upTo(row[0], t.unit) !== 'Anything above') { <input class="pj-input tpl-num" type="number" step="any" [attr.aria-label]="t.upTo + ', ' + t.unit" [value]="row[0]" (change)="put(t.key, i, 0, $any($event.target).value)" /> {{ t.unit }} } @else { {{ upTo(row[0], t.unit) }} }</th>
                      @for (c of t.cols; track c; let j = $index) { <td class="pj-num">@if (editing()) { <input class="pj-input tpl-num" type="number" step="any" min="0" [attr.aria-label]="c + ', ' + upTo(row[0], t.unit)" [value]="row[j + 1]" (change)="put(t.key, i, j + 1, $any($event.target).value)" /> } @else { {{ row[j + 1] }}{{ t.units[j] === '%' ? '%' : t.units[j] ? ' ' + t.units[j] : '' }} }</td> }
                      @if (editing()) { <td class="pj-num">@if (s[t.key].length > 1 && upTo(row[0], t.unit) !== 'Anything above') { <button type="button" class="pj-btn pj-btn-tertiary" (click)="drop(t.key, i)" [attr.aria-label]="'Remove ' + upTo(row[0], t.unit)"><app-icon name="ri-delete-bin-line" [size]="18"></app-icon></button> }</td> }</tr> }</tbody></table></div>
                } @else { <p class="ptx-muted">No limit of its own; height, gaps and cover decide it.</p> }
                @if (editing()) { <button type="button" class="pj-btn pj-btn-secondary tpl-add" (click)="addRow(t)">{{ s[t.key]?.length ? 'Add a row' : 'Set a limit' }}</button> }
              </section>
            }
          </div>
          <section class="uch-card" aria-labelledby="tr-uses"><h3 id="tr-uses">What may stand in each zone</h3>
            <div class="pj-table-wrap"><table class="pj-table tpl-matrix"><thead><tr><th scope="col">Building</th>@for (z of s.zones; track z.code) { <th scope="col">{{ z.name }}</th> }<th scope="col" class="pj-num">Parking for 100 sq m</th></tr></thead>
              <tbody>@for (u of s.uses; track u.code; let i = $index) { <tr><th scope="row">{{ u.name }}</th>
                @for (z of s.zones; track z.code; let j = $index) { <td [class]="z.uses[u.code]">@if (editing()) { <select class="pj-input" [attr.aria-label]="u.name + ' in ' + z.name" (change)="setUse(j, u.code, $any($event.target).value)">@for (a of answers; track a) { <option [value]="a" [selected]="z.uses[u.code] === a">{{ answer[a].text }}</option> }</select> } @else { <span [title]="answer[z.uses[u.code]].text"><app-icon [name]="answer[z.uses[u.code]].icon" [size]="18"></app-icon><span class="pj-sr-only">{{ answer[z.uses[u.code]].text }}</span></span> }</td> }
                <td class="pj-num">@if (editing()) { <input class="pj-input tpl-num" type="number" step="any" min="0" [attr.aria-label]="'Parking for ' + u.name" [value]="u.parkingPer100Sqm" (change)="setParking(i, $any($event.target).value)" /> } @else { {{ u.parkingPer100Sqm }} }</td></tr> }</tbody></table></div>
            <p class="ptx-muted tpl-legend">@for (a of answers; track a) { <span [class]="a"><app-icon [name]="answer[a].icon" [size]="16"></app-icon> {{ answer[a].text }}</span> }</p></section>
          <section class="uch-card" aria-labelledby="tr-dist"><h3 id="tr-dist">Distances to keep</h3>
            @for (g of groups(); track g.name) {
              <h4>{{ g.name }}</h4>
              <ul class="tpl-dist">@for (k of g.kinds; track k.code) { <li><div><b>{{ k.name }}</b><small>{{ k.source }}@if (k.status === 'SAMPLE') { <span class="tpl-sample">Sample</span> }</small></div>
                @if (editing() && metresOf(k); as cells) { <div class="tpl-dist-edit">@for (c of cells; track c.at) { <label>{{ c.text }}<input class="pj-input tpl-num" type="number" step="any" min="0" [value]="c.value" (change)="setDistance(k.code, c.at, $any($event.target).value)" /> m</label> }</div> }
                @else { <span>{{ k.limitText }}</span> }</li> }</ul>
            }
          </section>
        </div>
      } @else { <pj-skeleton shape="block" height="520px" /> }
    </div>
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class TplRulesComponent implements OnInit {
  readonly o = input.required<TplOptions>();
  readonly api = inject(TplService);
  readonly list = new PjRegister<Version>((q) => this.api.get('/rules', q), {});
  readonly picked = signal<Version | null>(null);
  private readonly kept = signal<any>(null);
  private readonly draft = signal<any>(null);
  readonly changes = signal<Change[]>([]);
  readonly waiting = signal(false);
  readonly asking = signal<Ask | null>(null);
  readonly done = signal('');
  readonly problem = signal('');
  readonly tables = RULE_TABLES;
  readonly state = RULE_TEXT;
  readonly answer = ANSWER;
  readonly answers = ['YES', 'ASK', 'NO'];
  readonly date = dateText;
  readonly upTo = upToText;
  readonly editing = computed(() => !!this.draft());
  readonly rules = computed(() => this.draft() || this.kept());
  readonly first = computed(() => !this.list.loading() && !this.list.narrowed() && !this.list.rows().some((v) => ['IN_FORCE', 'REPLACED'].includes(v.state)));
  readonly groups = computed(() => Object.entries(AREA_GROUP).map(([g, name]) => ({ name, kinds: (this.rules()?.protected || []).filter((k: any) => k.group === g) })).filter((g) => g.kinds.length));

  ngOnInit(): void {
    this.list.load();
    this.now();
  }

  may(key: string): boolean {
    return can(this.o(), key);
  }

  now(): void {
    this.picked.set(null);
    this.changes.set([]);
    this.api.get('/rules/now').subscribe({ next: (r) => { this.kept.set(r); this.waiting.set(!!r.waiting); }, error: (e) => this.problem.set(refusalText(e)) });
  }

  open(v: Version): void {
    this.problem.set('');
    this.api.get(`/rules/${v.versionNo}`).subscribe({ next: (r) => { this.picked.set(v); this.kept.set(r.rules); this.changes.set(r.changes || []); }, error: (e) => this.problem.set(refusalText(e)) });
  }

  /** A change starts from what is in force, whichever set is on screen. */
  edit(): void {
    this.api.get('/rules/now').subscribe({ next: (r) => { this.picked.set(null); this.changes.set([]); this.draft.set(structuredClone(r)); }, error: (e) => this.problem.set(refusalText(e)) });
  }

  stop(): void {
    this.draft.set(null);
    this.now();
  }

  private change(f: (d: any) => void): void {
    const d = structuredClone(this.draft());
    f(d);
    this.draft.set(d);
  }

  put(key: string, row: number, col: number, v: string): void {
    this.change((d) => { d[key][row][col] = Number(v); });
  }

  drop(key: string, row: number): void {
    this.change((d) => d[key].splice(row, 1));
  }

  /** The new row goes just above the one that holds for anything larger. */
  addRow(t: (typeof RULE_TABLES)[number]): void {
    this.change((d) => {
      const rows: number[][] = d[t.key] || (d[t.key] = []);
      if (!rows.length) rows.push([...t.blank]);
      else rows.splice(rows.length - 1, 0, [(rows[rows.length - 2]?.[0] || 0) + 1, ...rows[rows.length - 1].slice(1)]);
    });
  }

  setUse(zone: number, use: string, v: string): void {
    this.change((d) => { d.zones[zone].uses[use] = v; });
  }

  setParking(i: number, v: string): void {
    this.change((d) => { d.uses[i].parkingPer100Sqm = Number(v); });
  }

  /** The distances of one kind that can be typed, each with what it is for. */
  metresOf(k: any): { at: string; text: string; value: number }[] {
    const unit = ({ SIZE: 'hectares', WIDTH: 'm wide', VOLTAGE: 'kV' } as any)[k.by] || '';
    const own = k.limits ? k.limits.map((l: any, i: number) => ({ at: `limits.${i}`, text: l.grade ? `${l.grade[0]}${l.grade.slice(1).toLowerCase()} risk` : l.below ? `Below ${l.below} ${unit}` : l.upTo ? `Up to ${l.upTo} ${unit}` : 'Others', value: l.m })) : [{ at: 'm', text: 'Keep', value: k.m }];
    return k.beyond ? [...own, { at: 'beyond', text: 'Then with permission', value: k.beyond.m }] : own;
  }

  setDistance(code: string, at: string, v: string): void {
    this.change((d) => {
      const k = d.protected.find((x: any) => x.code === code), [name, i] = at.split('.');
      if (name === 'limits') k.limits[Number(i)].m = Number(v);
      else if (name === 'beyond') k.beyond.m = Number(v);
      else k.m = Number(v);
    });
  }

  send(): void {
    const { version, from, waiting, ...rules } = this.draft();
    this.problem.set('');
    this.asking.set({
      heading: 'Send the new rules', intro: 'The Commissioner approves them. Applications still open are checked again on the day they start.', path: '/rules', saveText: 'Send to the Commissioner',
      fields: [{ key: 'effectiveFrom', label: 'In force from', kind: 'date', min: dayFrom(0), value: dayFrom(1) }, { key: 'orderNo', label: 'Government order', kind: 'text', optional: true }, { key: 'reason', label: 'Why they change', kind: 'long', min: 5 }],
      preview: {
        ready: (v) => !!v['effectiveFrom'],
        load: (b) => this.api.post<{ changes: Change[] }>('/rules/compare', { rules, effectiveFrom: b.effectiveFrom, reason: 'compare' }).pipe(map(({ changes }) => ({
          rows: changes.slice(0, 8).map((c) => ({ label: c.what, value: `${c.was} becomes ${c.now}` })), problem: changes.length ? undefined : 'Nothing is different from the rules on that day.', note: changes.length > 8 ? `and ${plural(changes.length - 8, 'more change')}` : undefined,
        }))),
      },
      body: (v) => ({ ...v, rules }),
    });
  }

  decideAsk(approve: boolean): Ask {
    const v = this.picked()!;
    return { heading: approve ? 'Approve these rules' : 'Refuse these rules', intro: approve ? `They apply from ${dateText(v.effectiveFrom)}. Applications still open are checked again.` : undefined, path: `/rules/${v.versionNo}/decide`, saveText: approve ? 'Approve' : 'Refuse', danger: !approve,
      fields: [{ key: 'note', label: approve ? 'Note' : 'Why', kind: 'long', optional: approve, min: 5 }], body: (x) => ({ approve, note: x['note'] || null }) };
  }

  takeBack(): Ask {
    return { heading: 'Take this proposal back', path: `/rules/${this.picked()!.versionNo}/take-back`, saveText: 'Take it back', danger: true, fields: [{ key: 'reason', label: 'Why', kind: 'long', min: 5 }] };
  }

  answered(r: { text: string; answer: any } | null): void {
    this.asking.set(null);
    if (!r) return;
    this.done.set(r.text);
    this.draft.set(null);
    this.list.load();
    this.now();
  }
}
