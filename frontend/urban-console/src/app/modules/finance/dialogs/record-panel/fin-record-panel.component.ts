import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { Observable } from 'rxjs';
import { FinService } from '../../../../core/services/fin.service';
import { FieldComponent, PjSummaryRow, PjTone, SidePanelComponent, SkeletonComponent, SummaryListComponent, TagComponent } from '../../../../shared/ui';
import { errorText, saveBlob } from '../../fin-utils';

export interface FinRecordItem {
  title: string;
  sub?: string;
  amount?: string;
  tag?: { tone: PjTone; text: string } | null;
  voucher?: { id: string; number: string } | null;
  /** Buttons on this line. */
  actions?: FinRecordAction[];
}

export interface FinRecordAction {
  label: string;
  main?: boolean;
  /** Asks for a reason or remark first. */
  ask?: string;
  askOptional?: boolean;
  run?: (answer: string) => Observable<unknown>;
  download?: { path: string; query?: { [key: string]: any }; name: string };
  /** Anything else: the screen opens its own form. */
  open?: () => void;
}

export interface FinRecord {
  heading: string;
  tag?: { tone: PjTone; text: string } | null;
  warnings?: string[];
  rows: PjSummaryRow[];
  lists?: { title: string; empty?: string; items: FinRecordItem[] }[];
  actions?: FinRecordAction[];
  note?: string;
}

/** One record of a register in the side panel: what it is, its history, and what may be done with it. */
@Component({
  selector: 'app-fin-record-panel',
  standalone: true,
  imports: [SidePanelComponent, SummaryListComponent, TagComponent, FieldComponent, SkeletonComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="record()?.heading || 'Loading'" (closed)="closed.emit()">
      @if (record()?.tag; as t) { <pj-tag pjPanelTag [tone]="t.tone">{{ t.text }}</pj-tag> }
      <div class="fin-panel">
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        @if (record(); as r) {
          @for (w of r.warnings || []; track w) { <p class="fin-problem">{{ w }}</p> }
          <pj-summary-list [rows]="r.rows" />
          @for (list of r.lists || []; track list.title) {
            @if (list.items.length || list.empty) {
              <h3 class="fin-subhead">{{ list.title }}</h3>
              <ul class="fin-panel-lines">
                @for (x of list.items; track $index) {
                  <li>
                    <div><b>{{ x.title }}</b>@if (x.sub) { <span class="fin-note">{{ x.sub }}</span> }
                      @if (x.tag) { <pj-tag [tone]="x.tag.tone">{{ x.tag.text }}</pj-tag> }
                      @if (x.voucher) { <span class="fin-note"><button type="button" class="pj-link" (click)="voucher.emit(x.voucher.id)">{{ x.voucher.number }}</button></span> }
                      @if (x.actions?.length) { <span class="fin-foot">@for (a of x.actions; track a.label) { <button type="button" class="pj-btn pj-btn-secondary" [disabled]="busy()" (click)="start(a)">{{ a.label }}</button> }</span> }
                    </div>
                    @if (x.amount) { <div class="fin-panel-amount">{{ x.amount }}</div> }
                  </li>
                } @empty { <li><div class="fin-note">{{ list.empty }}</div></li> }
              </ul>
            }
          }
          @if (r.note) { <p class="fin-note">{{ r.note }}</p> }
          @if (asking(); as a) {
            <form class="fin-ask" id="fin-record-ask" (submit)="$event.preventDefault(); perform(a)" novalidate>
              <pj-field [label]="a.ask || ''" [optional]="!!a.askOptional"><input class="pj-input" name="answer" maxlength="500" [value]="answer()" (input)="answer.set($any($event.target).value)" /></pj-field>
            </form>
          }
        } @else if (!problem()) { <pj-skeleton shape="block" height="12rem" /> }
      </div>
      <div pjPanelFoot class="fin-foot">
        @if (asking(); as a) {
          <button type="submit" form="fin-record-ask" class="pj-btn pj-btn-main" [disabled]="busy()">{{ a.label }}</button>
          <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(null)">Go back</button>
        } @else {
          @for (a of record()?.actions || []; track a.label) {
            <button type="button" class="pj-btn" [class.pj-btn-main]="a.main" [class.pj-btn-secondary]="!a.main" [disabled]="busy()" (click)="start(a)">{{ a.label }}</button>
          }
          <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
        }
      </div>
    </pj-side-panel>
  `,
})
export class FinRecordPanelComponent {
  readonly path = input('');
  readonly describe = input.required<(data: any) => FinRecord>();
  readonly open = input(false);
  /** Changed by the screen after one of its own forms saves, so the record is read again. */
  readonly version = input(0);
  readonly closed = output<void>();
  readonly changed = output<void>();
  readonly voucher = output<string>();

  private fin = inject(FinService);
  private readonly data = signal<any>(null);
  readonly record = computed<FinRecord | null>(() => (this.data() ? this.describe()(this.data()) : null));
  readonly asking = signal<FinRecordAction | null>(null);
  readonly answer = signal('');
  readonly busy = signal(false);
  readonly problem = signal('');

  constructor() {
    effect(() => {
      const path = this.path();
      const open = this.open();
      this.version();
      untracked(() => {
        if (!open || !path) return;
        this.data.set(null);
        this.asking.set(null);
        this.problem.set('');
        this.load();
      });
    });
  }

  private load(): void {
    this.fin.get(this.path()).subscribe({ next: (d) => this.data.set(d), error: (e) => this.problem.set(errorText(e)) });
  }

  start(a: FinRecordAction): void {
    this.problem.set('');
    if (a.open) a.open();
    else if (a.download) {
      const d = a.download;
      this.fin.download(d.path, d.query).subscribe({ next: (b) => saveBlob(b, d.name), error: (e) => this.problem.set(errorText(e)) });
    } else if (a.ask) {
      this.answer.set('');
      this.asking.set(a);
    } else this.perform(a);
  }

  perform(a: FinRecordAction): void {
    if (a.ask && !a.askOptional && this.answer().trim().length < 5) {
      this.problem.set('Write a short reason first.');
      return;
    }
    this.busy.set(true);
    this.problem.set('');
    a.run!(this.answer().trim()).subscribe({
      next: () => {
        this.busy.set(false);
        this.asking.set(null);
        this.load();
        this.changed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
