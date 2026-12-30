import { Directive, OnInit, inject, input, output, signal } from '@angular/core';
import { InvOptions } from '../../../core/models/inv.model';
import { InvService } from '../../../core/services/inv.service';
import { dateText } from '../../../shared/format/pj-format';
import { Ask } from '../../../shared/register';
import { PjSummaryRow } from '../../../shared/ui';
import { can, count, num, qty, rupees } from '../inv-utils';

/** What every page of one record does: opens it, asks for the next step, says what was done and opens it again. */
@Directive()
export abstract class InvRecord<T> implements OnInit {
  readonly o = input.required<InvOptions>();
  readonly no = input.required<string>();
  readonly navigate = output<string>();
  readonly api = inject(InvService);
  readonly r = signal<T | null>(null);
  readonly failed = signal(false);
  readonly done = signal('');
  readonly asking = signal<Ask | null>(null);
  readonly num = num;
  readonly count = count;
  readonly qty = qty;
  readonly rupees = rupees;
  readonly date = dateText;

  protected abstract readonly list: string;
  /** Runs each time the record has been read. */
  protected opened(_x: T): void { /* most pages need nothing more */ }

  get path(): string {
    return `/${this.list}/${encodeURIComponent(this.no())}`;
  }

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.api.get<T>(this.path).subscribe({ next: (x) => { this.opened(x); this.r.set(x); }, error: () => this.failed.set(!this.r()) });
  }

  may(...k: string[]): boolean {
    return can(this.o(), ...k);
  }

  answered(r: { text: string } | null): void {
    this.asking.set(null);
    if (!r) return;
    this.done.set(r.text);
    this.load();
  }

  /** Rows for the list of facts; what is empty is left out. */
  protected rows(...all: [string, unknown, boolean?][]): PjSummaryRow[] {
    return all.filter(([, v]) => v != null && v !== '' && v !== false).map(([label, v, mono]) => ({ label, value: String(v), mono: !!mono }));
  }
}
