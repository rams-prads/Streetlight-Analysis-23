import { Component, computed, effect, input, inject, output, signal, untracked } from '@angular/core';
import { TrlRelocation } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { dateText } from '../../../../shared/format/pj-format';
import { SidePanelComponent, TagComponent } from '../../../../shared/ui';
import { errorText } from '../../trl-utils';

/** A move of vendors between zones (TRL-T26): who has moved, and marking each one as they do. Their certificate keeps its number. */
@Component({
  selector: 'app-trl-relocation',
  standalone: true,
  imports: [SidePanelComponent, TagComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="r() ? 'From ' + r()!.from : 'Move'" (closed)="closed.emit()">
      @if (r(); as k) {
        <div class="trl-panel">
          <p class="trl-now-line">To {{ k.to }}, by {{ date(k.moveBy) }}.</p>
          <p class="trl-note">Notice given {{ date(k.noticeOn) }}@if (k.decision) {, decision <span class="pj-mono">{{ k.decision }}</span>}.
            A vendor can appeal the move to the grievance and dispute committee.</p>
          <ul class="trl-movers">
            @for (p of k.vendors; track p.vendorId) {
              <li>
                <div><b>{{ p.name }}</b><span class="trl-sub pj-mono">{{ p.covNo }}</span></div>
                @if (p.movedOn) { <pj-tag tone="done">Moved {{ date(p.movedOn) }}</pj-tag> }
                @else if (canManage()) { <button type="button" class="pj-btn pj-btn-secondary" [disabled]="busy()" (click)="moved(p.vendorId)">Has moved</button> }
                @else { <pj-tag tone="pending">Still to move</pj-tag> }
              </li>
            }
          </ul>
          @if (message()) { <p class="trl-done" role="status">{{ message() }}</p> }
          @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
        </div>
      }
      <div pjPanelFoot class="trl-foot"><button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button></div>
    </pj-side-panel>
  `,
})
export class TrlRelocationComponent {
  readonly open = input(false);
  readonly relocation = input<TrlRelocation | null>(null);
  readonly permissions = input<string[]>([]);
  readonly closed = output<void>();
  readonly changed = output<void>();
  private trl = inject(TrlService);
  readonly r = signal<TrlRelocation | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly message = signal('');
  readonly date = dateText;
  readonly canManage = computed(() => this.permissions().includes('vending.manage'));

  constructor() {
    effect(() => {
      const open = this.open();
      const r = this.relocation();
      untracked(() => {
        if (!open) return;
        this.r.set(r);
        this.problem.set('');
        this.message.set('');
      });
    });
  }

  moved(vendorId: string): void {
    const k = this.r();
    if (!k) return;
    this.busy.set(true);
    this.problem.set('');
    this.trl.post<{ message: string }>(`/vending/relocations/${k.id}/moved`, { vendorId }).subscribe({
      next: (res) => {
        this.busy.set(false);
        this.message.set(res.message);
        this.r.set({ ...k, vendors: k.vendors.map((p) => (p.vendorId === vendorId ? { ...p, movedOn: new Date().toISOString().slice(0, 10) } : p)) });
        this.changed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
