import { Component, OnInit, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { InvItem, InvRequestRow } from '../../../core/models/inv.model';
import { InvService } from '../../../core/services/inv.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { refusalText } from '../../../shared/register';
import { TagComponent } from '../../../shared/ui';
import { newKey } from '../../water/water-utils';
import { dayFrom, qty, requestTag, unitWord } from '../inv-utils';
import { InvPickComponent } from './inv-pick.component';

/**
 * The stores' part of a job, on the page of the module the job belongs to (SRS INV-FR-004, 008): what was asked for it and where that stands, and a short form
 * to ask for more. It shows nothing when the stores are not in use, or this person may not see them.
 */
@Component({
  selector: 'app-inv-job-material',
  standalone: true,
  imports: [FormsModule, IconComponent, InvPickComponent, TagComponent],
  template: `
    @if (on() && (requests().length || mayAsk())) {
      <section class="job" [attr.aria-label]="title">
        <h3>{{ title }}</h3>
        @if (said()) { <p class="said" role="status"><app-icon name="ri-checkbox-circle-line" [size]="18"></app-icon> {{ said() }}</p> }
        @if (requests().length) {
          <ul class="asked">@for (r of requests(); track r.requestNo) { <li><span><b>{{ r.items.join('; ') }}</b><small>{{ r.requestNo }}@if (r.storeName) {, {{ r.storeName }}}</small></span><pj-tag [tone]="tag(r).tone">{{ tag(r).text }}</pj-tag></li> }</ul>
        }
        @if (mayAsk() && !asking()) { <button type="button" class="pj-btn pj-btn-secondary fit" (click)="start()"><app-icon name="ri-store-2-line" [size]="18"></app-icon> {{ requests().length ? 'Ask for more' : 'Ask the stores' }}</button> }
        @if (asking()) {
          <form (submit)="$event.preventDefault(); send()" novalidate>
            <app-inv-pick label="Find an item to add" [without]="codes()" (picked)="add($event)" />
            <ul class="lines">@for (l of lines(); track l.x.code; let i = $index) {
              <li><span><b>{{ l.x.name }}</b><small [class.bad]="l.x.free <= 0">{{ l.x.free > 0 ? n(l.x.free, l.x.unit) + ' free to give' : 'None left: it will have to be bought' }}</small></span>
                <label><input class="pj-input" type="number" inputmode="decimal" min="0.001" step="any" [name]="'q' + l.x.code" [attr.aria-label]="'How much ' + l.x.name + ', in ' + l.x.unit" [attr.aria-invalid]="tried() && !(l.quantity! > 0)" [ngModel]="l.quantity" (ngModelChange)="set(i, $event)" /> {{ word(l.x.unit, l.quantity) }}</label>
                <button type="button" class="pj-btn pj-btn-tertiary" [attr.aria-label]="'Take off ' + l.x.name" (click)="off(i)">Remove</button></li>
            }</ul>
            <label class="tick"><input type="checkbox" name="urgent" [(ngModel)]="urgent" /> <span>Urgent: work has stopped without it</span></label>
            @if (problem()) { <p class="bad" role="alert">{{ problem() }}</p> }
            <div class="pj-btn-row"><button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()">Send the request</button><button type="button" class="pj-btn pj-btn-tertiary" [disabled]="busy()" (click)="asking.set(false)">Cancel</button></div>
          </form>
        }
      </section>
    }
  `,
  styles: [`
    :host { display: contents; }
    .job { flex: none; display: grid; gap: var(--pj-space-3); padding: var(--pj-space-5); border: 1px solid var(--pj-line); border-radius: var(--pj-radius-md); background: var(--pj-surface); }
    h3 { margin: 0; font-size: var(--pj-text-lead); color: var(--pj-navy); }
    form { display: grid; gap: var(--pj-space-3); min-width: 0; }
    .fit { justify-self: start; }
    ul { margin: 0; padding: 0; list-style: none; }
    li { display: flex; flex-wrap: wrap; align-items: center; gap: var(--pj-space-2) var(--pj-space-3); min-height: var(--pj-touch-min); padding: var(--pj-space-2) 0; border-top: 1px solid var(--pj-line); }
    li:first-child { border-top: 0; }
    li > span { flex: 1 1 12rem; min-width: 0; }
    small { display: block; color: var(--pj-slate); }
    li label { display: flex; align-items: center; gap: var(--pj-space-2); }
    li .pj-input { width: 6.5rem; min-height: var(--pj-touch-min); text-align: right; }
    .job label { flex-direction: row; font-size: inherit; font-weight: var(--pj-weight-regular); }
    .tick { display: flex; align-items: center; gap: var(--pj-space-2); min-height: var(--pj-touch-min); }
    .tick input { width: 20px; height: 20px; }
    .said { display: flex; gap: var(--pj-space-2); margin: 0; color: var(--pj-teal-ink); }
    .bad { margin: 0; color: var(--pj-problem-ink); }
  `],
})
export class InvJobMaterialComponent implements OnInit {
  readonly jobType = input.required<string>();
  readonly jobRef = input.required<string>();
  /** The job still takes material. */
  readonly open = input(true);
  readonly asked = output<void>();
  private api = inject(InvService);
  private pick = viewChild(InvPickComponent);
  readonly title = 'Material from the stores';
  readonly on = signal(false);
  readonly requests = signal<InvRequestRow[]>([]);
  readonly lines = signal<{ x: InvItem; quantity: number | null }[]>([]);
  readonly asking = signal(false);
  readonly tried = signal(false);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly said = signal('');
  readonly codes = computed(() => this.lines().map((l) => l.x.code));
  private canAsk = signal(false);
  private department = '';
  readonly mayAsk = computed(() => this.open() && this.canAsk());
  readonly n = qty;
  readonly word = unitWord;
  readonly tag = requestTag;
  urgent = false;
  private key = newKey();

  ngOnInit(): void {
    this.load();
  }

  private load(): void {
    this.api.get<{ on: boolean; department: string | null; canAsk: boolean; requests: InvRequestRow[] }>(`/jobs/${this.jobType()}/${encodeURIComponent(this.jobRef())}`).subscribe({
      next: (r) => { this.department = r.department || ''; this.canAsk.set(!!r.canAsk && !!r.department); this.requests.set(r.requests); this.on.set(r.on); },
      error: () => this.on.set(false), // not this person's to see, or the city does not use the stores
    });
  }

  start(): void {
    this.lines.set([]);
    this.tried.set(false);
    this.problem.set('');
    this.said.set('');
    this.urgent = false;
    this.key = newKey();
    this.asking.set(true);
    setTimeout(() => this.pick()?.focus());
  }

  add(x: InvItem): void {
    this.lines.update((all) => [...all, { x, quantity: null }]);
  }

  set(i: number, v: number | null): void {
    this.lines.update((all) => all.map((l, k) => (k === i ? { ...l, quantity: v } : l)));
  }

  off(i: number): void {
    this.lines.update((all) => all.filter((_, k) => k !== i));
  }

  send(): void {
    this.tried.set(true);
    if (this.busy()) return;
    this.problem.set(!this.lines().length ? 'Add at least one item.' : this.lines().some((l) => !(l.quantity! > 0)) ? 'Enter how much of each item you need.' : '');
    if (this.problem()) return;
    this.busy.set(true);
    this.api.post<{ requestNo: string }>('/requests', { department: this.department, jobType: this.jobType(), jobRef: this.jobRef(), neededBy: dayFrom(this.urgent ? 0 : 1), urgent: this.urgent, clientKey: this.key,
      lines: this.lines().map((l) => ({ item: l.x.code, quantity: l.quantity })) }).subscribe({
      next: (r) => { this.busy.set(false); this.asking.set(false); this.said.set(`Request ${r.requestNo} is sent. You are told when it is kept aside for you.`); this.load(); this.asked.emit(); },
      error: (e) => { this.busy.set(false); this.problem.set(refusalText(e)); },
    });
  }
}
