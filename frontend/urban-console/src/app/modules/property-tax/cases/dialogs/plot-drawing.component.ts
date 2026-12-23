import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { MergePreview, SplitPreview } from '../../../../core/models/ptx-more.model';
import { PtxService } from '../../../../core/services/ptx.service';
import { sqyd } from '../../assessment/floor-words';
import { PtxPlotMapComponent } from '../../shared/ptx-plot-map.component';
import { errorText } from '../../ptx-utils';

type Cut = { start: [number, number]; end: [number, number] };

/** One plot after drawing: its outline and its share of the area on record. */
export interface DrawnPlot {
  outline: any;
  areaSqyd: number;
}

/**
 * Splits a plot by cutting it on the map, or shows the plots being merged as one (SRS PTX-FR-003). One property number cuts;
 * two or more join. The areas come from the record, shared as drawn, so the parts always add up.
 */
@Component({
  selector: 'app-plot-drawing',
  standalone: true,
  imports: [PtxPlotMapComponent],
  template: `
    @if (shapes().length) {
      <app-ptx-plot-map [shapes]="shapes()" [cutting]="split() && !busy()" [label]="split() ? 'The plot, in ' + shapes().length + ' parts' : 'The plots joined together'" (cut)="add($event)" />
    }
    <p class="ptx-muted" role="status">{{ note() }}</p>
    @if (error()) { <p class="ptx-alert warn" role="alert">{{ error() }}</p> }
    @if (cuts().length) {
      <div class="ptx-row">
        <button type="button" class="ptx-btn sm" (click)="undo()" [disabled]="busy()">Undo the last cut</button>
        <button type="button" class="ptx-btn sm ghost" (click)="clear()" [disabled]="busy()">Clear the cuts</button>
      </div>
    }
  `,
})
export class PlotDrawingComponent {
  readonly upins = input.required<string[]>();
  /** The plots as drawn; empty when there is nothing drawn to use. */
  readonly drawn = output<DrawnPlot[]>();
  private ptx = inject(PtxService);
  readonly split = computed(() => this.upins().length === 1);
  readonly cuts = signal<Cut[]>([]);
  readonly shapes = signal<any[]>([]);
  readonly busy = signal(false);
  readonly error = signal('');
  readonly note = signal('');
  private asked = 0;

  constructor() {
    effect(() => {
      const upins = this.upins();
      untracked(() => {
        this.cuts.set([]);
        this.shapes.set([]);
        this.note.set('');
        this.error.set('');
        this.drawn.emit([]);
        if (upins.length === 1) this.cutPlot([]);
        else if (upins.length > 1) this.join(upins);
      });
    });
  }

  add(cut: Cut): void {
    this.cutPlot([...this.cuts(), cut]);
  }

  undo(): void {
    this.cutPlot(this.cuts().slice(0, -1));
  }

  clear(): void {
    this.cutPlot([]);
  }

  private cutPlot(lines: Cut[]): void {
    this.ask(this.ptx.post<SplitPreview>('/parcels/split-preview', { upin: this.upins()[0], lines }), (r) => {
      this.cuts.set(lines);
      this.shapes.set(r.parts.map((p) => p.outline));
      this.note.set(`${lines.length ? `${r.parts.length} parts: ${r.parts.map((p) => sqyd(p.areaSqyd)).join(', ')}.` : 'Cut the plot here, or type the parts below.'} ${sqyd(r.recordAreaSqyd)} on record.${r.approximate ? ' The outline is a sample, not a survey.' : ''}`);
      this.drawn.emit(lines.length ? r.parts : []);
    });
  }

  private join(upins: string[]): void {
    this.ask(this.ptx.post<MergePreview>('/parcels/merge-preview', { upins }), (r) => {
      if (!r.outline) {
        this.note.set(`${r.missing.join(', ')} ${r.missing.length === 1 ? 'has' : 'have'} no plot outline on the map. ${sqyd(r.areaSqyd)} together on record.`);
        return;
      }
      this.shapes.set([r.outline]);
      this.note.set(`${sqyd(r.areaSqyd)} together on record.${r.touching ? '' : ' These plots do not touch each other: check the property numbers.'}${r.approximate ? ' The outlines are samples, not a survey.' : ''}`);
      this.drawn.emit([{ outline: r.outline, areaSqyd: r.areaSqyd }]);
    });
  }

  private ask<T>(call: import('rxjs').Observable<T>, done: (r: T) => void): void {
    const id = ++this.asked;
    this.busy.set(true);
    this.error.set('');
    call.subscribe({
      next: (r) => {
        if (id !== this.asked) return;
        this.busy.set(false);
        done(r);
      },
      error: (e) => {
        if (id !== this.asked) return;
        this.busy.set(false);
        this.error.set(errorText(e));
      },
    });
  }
}
