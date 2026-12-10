import { Component, effect, input, output, signal, untracked } from '@angular/core';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';

/**
 * A side panel that takes a CSV file (chart of accounts, opening balances), shows how many rows it holds and hands the text
 * back. The screen that opened it sends it; the server checks every row and loads all or nothing.
 */
@Component({
  selector: 'app-fin-csv-load',
  standalone: true,
  imports: [SidePanelComponent, FieldComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="heading()" (closed)="closed.emit()">
      <div class="pj-form-stack">
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        <p>{{ help() }}</p>
        <p class="fin-note">First line of the file: <span class="pj-mono">{{ columns() }}</span></p>
        <ng-content></ng-content>
        <pj-field label="CSV file">
          <input class="pj-input" type="file" accept=".csv,text/csv" (change)="read($any($event.target))" />
        </pj-field>
        @if (rows()) { <p>{{ rows() }} rows read from {{ fileName() }}.</p> }
      </div>
      <div pjPanelFoot class="fin-foot">
        <button type="button" class="pj-btn pj-btn-main" [disabled]="!rows() || busy()" (click)="send.emit(text())">{{ busy() ? 'Checking the file…' : action() }}</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinCsvLoadComponent {
  readonly open = input(false);
  readonly heading = input.required<string>();
  readonly help = input('');
  readonly columns = input.required<string>();
  readonly action = input('Load the file');
  readonly busy = input(false);
  readonly problem = input('');
  readonly send = output<string>();
  readonly closed = output<void>();

  readonly text = signal('');
  readonly rows = signal(0);
  readonly fileName = signal('');

  constructor() {
    effect(() => {
      if (this.open()) return;
      untracked(() => {
        this.text.set('');
        this.rows.set(0);
        this.fileName.set('');
      });
    });
  }

  read(box: HTMLInputElement): void {
    const file = box.files?.[0];
    if (!file) return;
    file.text().then((text) => {
      this.text.set(text);
      this.fileName.set(file.name);
      this.rows.set(Math.max(0, text.split(/\r?\n/).filter((l) => l.trim()).length - 1));
    });
  }
}
