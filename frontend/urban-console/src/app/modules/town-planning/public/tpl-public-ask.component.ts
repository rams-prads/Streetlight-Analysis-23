import { Component, OnInit, computed, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute } from '@angular/router';
import { PtxI18nService } from '../../../core/services/ptx-i18n.service';
import { TplService } from '../../../core/services/tpl.service';
import { dateText } from '../../../shared/format/pj-format';
import { refusalText } from '../../../shared/register';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { rupees } from '../tpl-utils';

interface Fact { label: string; labelTe: string; value: string | number }
export interface PublicPaper { genuine: boolean; stands: boolean; what: string | null; whatTe: string | null; why: string | null; whyTe: string | null; facts: Fact[] }
interface Status {
  caseNo: string; kindText: string; kindTextTe: string; stateText: string; stateTextTe: string; openedOn: string; closedOn: string | null; dueOn: string | null; yourTurn: boolean; wardNumber: number | null; documentNo: string | null; validUntil: string | null;
  steps: { label: string; labelTe: string; done: boolean; now: boolean }[];
}

/** A fact as a person reads it: a day in words, money with its sign. */
export function factText(f: Fact, te = false): string {
  if (f.label === 'Amount') return rupees(String(f.value));
  return /^\d{4}-\d{2}-\d{2}/.test(String(f.value)) ? dateText(String(f.value), te ? 'te' : 'en') : String(f.value);
}

/** Two questions anyone may ask with what is printed on their paper: how an application stands, and whether a certificate is genuine. */
@Component({
  selector: 'app-tpl-public-ask',
  standalone: true,
  imports: [...PJ_UI, FormsModule],
  template: `
    <form class="uch-card tpl-public-form" (submit)="$event.preventDefault(); ask()" novalidate>
      <pj-field [label]="paper() ? L('Number on the paper', 'పత్రంపై ఉన్న సంఖ్య') : L('Application number', 'దరఖాస్తు సంఖ్య')"><input class="pj-input" name="no" maxlength="60" autocomplete="off" [(ngModel)]="no" /></pj-field>
      @if (paper()) { <pj-field [label]="L('Code beside it', 'పక్కన ఉన్న కోడ్')"><input class="pj-input" name="code" maxlength="20" autocomplete="off" [(ngModel)]="code" /></pj-field> }
      @else { <pj-field [label]="L('Last 4 digits of your mobile', 'మీ మొబైల్ చివరి 4 అంకెలు')"><input class="pj-input" name="code" maxlength="4" inputmode="numeric" autocomplete="off" [(ngModel)]="code" /></pj-field> }
      <button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()">{{ paper() ? L('Check it', 'పరిశీలించండి') : L('Show where it is', 'స్థితి చూపండి') }}</button>
    </form>
    <div class="tpl-public-answer" aria-live="polite">
      @if (problem()) { <p class="tpl-says bad">{{ problem() }}</p> }
      @if (found(); as r) {
        <section class="uch-card"><div class="tpl-says" [class.ok]="r.genuine && r.stands" [class.warn]="r.genuine && !r.stands" [class.bad]="!r.genuine"><h2>{{ heading(r) }}</h2><p>{{ r.genuine ? L(r.why || '', r.whyTe || '') : L('Check the number and the code again. If they are right, tell the city’s office.', 'సంఖ్య, కోడ్ మళ్లీ చూడండి. అవి సరైనవే అయితే నగర కార్యాలయానికి తెలియజేయండి.') }}</p></div>
          @if (r.facts.length) { <pj-summary-list [rows]="facts(r)" /> }</section>
      }
      @if (status(); as s) {
        <section class="uch-card"><div class="uch-block-head"><h2>{{ L(s.kindText, s.kindTextTe) }}</h2><pj-tag [tone]="s.closedOn ? 'done' : 'pending'">{{ L(s.stateText, s.stateTextTe) }}</pj-tag></div>
          @if (s.yourTurn) { <p class="tpl-says warn">{{ L('It waits for you. Sign in to see what is needed.', 'ఇది మీ కోసం వేచి ఉంది. ఏమి కావాలో చూడటానికి సైన్ ఇన్ చేయండి.') }}</p> }
          <div class="pj-cols even"><ol class="tpl-ladder">@for (x of s.steps; track x.label) { <li [class.over]="x.done" [class.now]="x.now" [class.ahead]="!x.done && !x.now" [attr.aria-current]="x.now ? 'step' : null"><h3>{{ L(x.label, x.labelTe) }}</h3></li> }</ol><pj-summary-list [rows]="stands(s)" /></div></section>
      }
    </div>
  `,
})
export class TplPublicAskComponent implements OnInit {
  /** Whether it checks a paper; otherwise it tells how an application stands. */
  readonly paper = input(false);
  private api = inject(TplService);
  private i18n = inject(PtxI18nService);
  private route = inject(ActivatedRoute).snapshot;
  readonly te = computed(() => this.i18n.lang() === 'te');
  no = '';
  code = '';
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly found = signal<PublicPaper | null>(null);
  readonly status = signal<Status | null>(null);

  ngOnInit(): void {
    // the code printed on a paper brings its number and code along
    this.no = this.route.paramMap.get('view') || '';
    this.code = this.route.queryParamMap.get('code') || '';
    if (this.paper() && this.no && this.code) this.ask();
  }

  L(en: string, te: string): string {
    return this.te() ? te : en;
  }

  ask(): void {
    const no = this.no.trim(), code = this.code.trim();
    this.found.set(null);
    this.status.set(null);
    this.problem.set(this.paper() ? (no.length > 3 && code.length > 3 ? '' : this.L('Type both the number and the code as printed.', 'ముద్రించిన సంఖ్య, కోడ్ రెండూ టైప్ చేయండి.')) : no.length > 3 && /^\d{4}$/.test(code) ? '' : this.L('Type the application number and the last four digits of the mobile given on it.', 'దరఖాస్తు సంఖ్య, అందులో ఇచ్చిన మొబైల్ చివరి నాలుగు అంకెలు టైప్ చేయండి.'));
    if (this.problem()) return;
    this.busy.set(true);
    const failed = (e: any) => { this.busy.set(false); this.problem.set(e?.status === 404 && this.te() ? 'ఈ సంఖ్య, ఈ నాలుగు అంకెలతో దరఖాస్తు లేదు. రెండూ సరిచూసి మళ్లీ ప్రయత్నించండి.' : refusalText(e)); };
    if (this.paper()) this.api.get<PublicPaper>('/paper', { no, code }).subscribe({ next: (r) => { this.busy.set(false); this.found.set(r); }, error: failed });
    else this.api.get<Status>('/status', { no, mobile: code }).subscribe({ next: (r) => { this.busy.set(false); this.status.set(r); }, error: failed });
  }

  heading(r: PublicPaper): string {
    if (!r.genuine) return this.L('This does not match the city’s records', 'ఇది నగర రికార్డులతో సరిపోలలేదు');
    return r.stands ? this.L(`Genuine: ${r.what}`, `అసలైనది: ${r.whatTe}`) : this.L(`Genuine, but it no longer stands: ${r.what}`, `అసలైనదే, కానీ ఇప్పుడు చెల్లదు: ${r.whatTe}`);
  }

  facts(r: PublicPaper): PjSummaryRow[] {
    return r.facts.map((f) => ({ label: this.L(f.label, f.labelTe), value: factText(f, this.te()) }));
  }

  stands(s: Status): PjSummaryRow[] {
    const day = (v: string | null) => (v ? dateText(v, this.te() ? 'te' : 'en') : '');
    return [
      { label: this.L('Application', 'దరఖాస్తు'), value: s.caseNo }, { label: this.L('Asked on', 'దరఖాస్తు తేదీ'), value: day(s.openedOn) }, { label: this.L('Next step due by', 'తదుపరి దశ గడువు'), value: day(s.dueOn) }, { label: this.L('Finished on', 'ముగిసిన తేదీ'), value: day(s.closedOn) },
      { label: this.L('Paper given', 'ఇచ్చిన పత్రం'), value: s.documentNo || '' }, { label: this.L('Valid until', 'చెల్లుబాటు'), value: day(s.validUntil) }, { label: this.L('Ward', 'వార్డు'), value: s.wardNumber ? `${s.wardNumber}` : '' },
    ].filter((r) => r.value);
  }
}
