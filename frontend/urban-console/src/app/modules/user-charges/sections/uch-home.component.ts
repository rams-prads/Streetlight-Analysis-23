import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { UchMoney, UchOptions } from '../../../core/models/uch.model';
import { UchService } from '../../../core/services/uch.service';
import { PJ_UI, PjTask } from '../../../shared/ui';
import { can, cityWhen, num, rupees, rupeesShort } from '../uch-utils';

interface Queue { page: string; state: string | null; text: string; count: number; late: number }
interface Home {
  queues: Queue[];
  today: { received: UchMoney; receipts: number };
  month?: { received: UchMoney; billed: UchMoney; bills: number; accounts: number };
  parking?: { places: number; bays: number; taken: number; percent: number | null; received: UchMoney };
  coming?: { page: string; no: string; title: string; place: string; startsAt: string; endsAt: string; people: number }[];
}

/** The key each list keeps its buttons under, when it is not `state`. */
const GROUP_KEY: Record<string, string> = { rates: 'status', overdue: 'group', leases: 'month', 'day-close': 'status' };

/** Staff home (SRS UCH-FR-022): what waits for this person first, then the money, the parking and what is coming up. */
@Component({
  selector: 'app-uch-home',
  standalone: true,
  imports: [...PJ_UI],
  template: `
    @if (failed()) { <pj-error-state heading="We could not load your home page" (retry)="load()" /> }
    @else if (d(); as h) {
      <div class="uch-home">
        <section class="uch-block" aria-labelledby="uh-wait">
          <h2 id="uh-wait">Needs your attention</h2>
          @if (tasks().length) { <pj-task-list [tasks]="tasks()" (open)="openTask($event)" /> }
          @else { <pj-empty-state icon="ri-checkbox-circle-line" heading="Nothing is waiting for you" text="New work appears here as it comes in." /> }
        </section>
        <div class="uch-side">
          <section class="uch-block" aria-labelledby="uh-money">
            <h2 id="uh-money">Money</h2>
            <div class="pj-figures uch-figures">
              <pj-figure label="Received today" [value]="short(h.today.received)" [exact]="rupees(h.today.received)" [context]="h.today.receipts + (h.today.receipts === 1 ? ' receipt' : ' receipts')" />
              @if (h.month; as m) {
                <pj-figure label="Received this month" [value]="short(m.received)" [exact]="rupees(m.received)" context="From every charge and fine" />
                <pj-figure label="Waste bills for this month" [value]="short(m.billed)" [exact]="rupees(m.billed)" [context]="m.bills + ' of ' + m.accounts + ' accounts billed'" />
              }
            </div>
          </section>
          @if (h.parking; as p) {
            <section class="uch-block" aria-labelledby="uh-park">
              <div class="uch-block-head"><h2 id="uh-park">Parking now</h2><button type="button" class="pj-link" (click)="navigate.emit('parking')">All places</button></div>
              <div class="uch-card">
                <pj-progress [label]="p.taken + ' of ' + p.bays + ' bays taken at ' + p.places + ' places'" [value]="p.percent || 0" />
                <p class="ptx-muted">{{ rupees(p.received) }} received from parking this month.</p>
              </div>
            </section>
          }
          @if (h.coming; as rows) {
            <section class="uch-block" aria-labelledby="uh-next">
              <h2 id="uh-next">In the next seven days</h2>
              @if (rows.length) {
                <ul class="uch-lines">@for (c of rows; track c.no) { <li><div><button type="button" class="pj-row-link" (click)="navigate.emit(c.page + '?search=' + c.no)">{{ c.title }}</button><small>{{ c.place }}, {{ c.people }} people</small></div><span>{{ when(c.startsAt) }}</span></li> }</ul>
              } @else { <p class="ptx-muted">No bookings or road events in the next seven days.</p> }
            </section>
          }
        </div>
      </div>
    } @else { <pj-skeleton shape="block" height="320px" /> }
  `,
})
export class UchHomeComponent implements OnInit {
  readonly o = input.required<UchOptions>();
  readonly navigate = output<string>();
  private api = inject(UchService);
  readonly d = signal<Home | null>(null);
  readonly failed = signal(false);
  readonly rupees = rupees;
  readonly short = (v: UchMoney) => ((num(v) || 0) < 100000 ? rupees(v) : rupeesShort(v));
  readonly when = cityWhen;
  /** Only pages this person can open are offered. */
  readonly tasks = computed<PjTask[]>(() => (this.d()?.queues || []).map((q, i) => ({
    id: String(i), label: q.text[0].toUpperCase() + q.text.slice(1), ...(q.late ? { tag: `${q.count}, ${q.late} late`, tone: 'problem' as const } : { count: q.count }),
  })));

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.api.get<Home>('/home').subscribe({ next: (h) => this.d.set(h), error: () => this.failed.set(true) });
  }

  openTask(t: PjTask): void {
    const q = this.d()!.queues[Number(t.id)];
    this.navigate.emit(q.state ? `${q.page}?${GROUP_KEY[q.page] || 'state'}=${q.state}` : q.page);
  }

  protected readonly can = can;
}
