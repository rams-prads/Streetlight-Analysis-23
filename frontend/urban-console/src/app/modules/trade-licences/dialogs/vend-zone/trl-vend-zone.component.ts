import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';
import { FormsModule } from '@angular/forms';
import { TrlDraw, TrlZoneDetail, TrlZoneKind } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { dateText } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, FieldComponent, PjTone, SidePanelComponent, SkeletonComponent, TagComponent } from '../../../../shared/ui';
import { errorText, inSentence } from '../../trl-utils';

/**
 * One vending zone (TRL-T23, T24): its spots, hours and the committee's decisions about it. Where more vendors wait than a
 * restricted zone has free spots, the spots go by lottery, with spots kept for women, SC and ST vendors and vendors with a
 * disability; the seed is shown so anyone can run the draw again. A change to the zone records the committee's decision.
 */
@Component({
  selector: 'app-trl-vend-zone',
  standalone: true,
  imports: [RouterLink, FormsModule, ConfirmationComponent, FieldComponent, SidePanelComponent, SkeletonComponent, TagComponent],
  template: `
    <pj-side-panel class="trl-wide-panel" [open]="open()" [heading]="z()?.name || 'Zone'" (closed)="closed.emit()">
      @if (z()) { <pj-tag pjPanelTag [tone]="tone()">{{ z()!.kindText }}</pj-tag> }
      @if (z(); as k) {
        <div class="trl-panel">
          <p class="trl-note"><span class="pj-mono">{{ k.code }}</span>, ward {{ k.ward?.number }}, {{ k.ward?.name }}. {{ k.hours }}.</p>
          <p class="trl-note"><a class="pj-link" routerLink="/gis" [queryParams]="{ view: 'vending', focus: 'vendzone:' + k.code }">See the zone and its spots on the City Map</a></p>
          @if (k.kind === 'NONE') {
            <p class="trl-now-line">No vending here.{{ k.held ? ' ' + k.held + ' certified vendors still have to move.' : '' }}</p>
          } @else {
            <p class="trl-now-line">{{ k.held }} of {{ k.spots }} spots taken; {{ k.free }} free, {{ k.waiting }} {{ k.waiting === 1 ? 'vendor waits' : 'vendors wait' }}.</p>
            <div class="trl-drive-bar" role="img" [attr.aria-label]="k.held + ' of ' + k.spots + ' spots taken'"><i [style.width.%]="k.spots ? (k.held / k.spots) * 100 : 0"></i></div>
          }

          @if (draw(); as d) {
            <pj-confirmation heading="Spots drawn" refLabel="Seed" [reference]="d.seed + ''"><p>{{ done() }}</p></pj-confirmation>
          }
          @if (k.drawNeeded && !draw()) {
            <h3 class="trl-h3">{{ k.free }} spots for {{ k.waiting }} vendors</h3>
            <p>More vendors wait than there are spots, so the spots go by lottery.{{ keptText() }}</p>
            @if (canManage()) {
              <p><button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" (click)="runDraw()">Draw {{ k.free }} spots</button></p>
            }
          }
          @if (draw() || k.lastDraw; as d) {
            <h3 class="trl-h3">{{ draw() ? 'The draw' : 'The last draw' }}, {{ date(d.drawnOn) }}</h3>
            <ul class="trl-lottery" aria-label="Winners">
              @for (w of d.winners; track w.surveyNo) {
                <li [class.kept]="!!w.kept" [title]="w.name + (w.kept ? ', kept spot' : ', open draw')"><b>{{ w.surveyNo.split('-').pop() }}</b><span>{{ w.name }}</span><small>Spot {{ w.spot }}</small></li>
              }
            </ul>
            <p class="trl-note">Numbers in saffron won a kept spot. {{ d.spots }} spots among {{ d.entrants }} vendors, drawn by {{ d.drawnBy }} with seed
              <span class="pj-mono">{{ d.seed }}</span>: the same seed gives the same winners. Each winner now holds a certificate of vending.</p>
          }

          @if (k.decisions.length) {
            <h3 class="trl-h3">What the committee decided</h3>
            <ol class="trl-events">
              @for (d of k.decisions; track d.refNo) { <li><time [attr.datetime]="d.on">{{ date(d.on) }}</time><span>{{ d.text }} <span class="pj-mono trl-muted">{{ d.refNo }}</span></span></li> }
            </ol>
          }

          @if (canManage()) {
            <details class="trl-move" [open]="changing()" (toggle)="changing.set($any($event.target).open)">
              <summary>Record a change the committee decided</summary>
              <div class="trl-grid2">
                <pj-field label="Kind of zone">
                  <select class="pj-input" name="kind" [(ngModel)]="form.kind">
                    <option value="FREE">Free to vend</option><option value="RESTRICTED">Restricted</option><option value="NONE">No vending</option>
                  </select>
                </pj-field>
                @if (form.kind !== 'NONE') {
                  <pj-field label="Spots"><input class="pj-input short" type="number" min="1" name="spots" [(ngModel)]="form.spots" /></pj-field>
                }
                <pj-field label="Hours"><input class="pj-input" name="hours" maxlength="150" [(ngModel)]="form.hours" /></pj-field>
                <pj-field label="Decided on"><input class="pj-input" type="date" name="on" [max]="today()" [(ngModel)]="form.decidedOn" /></pj-field>
              </div>
              <pj-field label="The decision" hint="As the minutes record it">
                <textarea class="pj-input" name="decision" rows="2" maxlength="1000" [(ngModel)]="form.decision"></textarea>
              </pj-field>
              <p><button type="button" class="pj-btn pj-btn-secondary" [disabled]="busy()" (click)="change()">Record the change</button></p>
            </details>
          }
          @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
          @if (done() && !draw()) { <p class="trl-done" role="status">{{ done() }}</p> }
        </div>
      } @else if (problem()) {
        <p class="trl-problem" role="alert">{{ problem() }}</p>
      } @else {
        <div aria-busy="true"><pj-skeleton width="60%" /><pj-skeleton shape="block" height="200px" /></div>
      }
      <div pjPanelFoot class="trl-foot"><button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button></div>
    </pj-side-panel>
  `,
})
export class TrlVendZoneComponent {
  readonly open = input(false);
  readonly code = input.required<string>();
  readonly permissions = input<string[]>([]);
  readonly today = input<string>('');
  readonly closed = output<void>();
  readonly changed = output<void>();
  private trl = inject(TrlService);
  readonly z = signal<TrlZoneDetail | null>(null);
  readonly draw = signal<TrlDraw | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly done = signal('');
  readonly changing = signal(false);
  readonly date = dateText;
  form = { kind: 'FREE' as TrlZoneKind, spots: 0, hours: '', decidedOn: '', decision: '' };

  readonly canManage = computed(() => this.permissions().includes('vending.manage'));
  readonly tone = computed<PjTone>(() => ({ FREE: 'done', RESTRICTED: 'pending', NONE: 'problem' } as Record<string, PjTone>)[this.z()?.kind ?? 'FREE']);
  readonly keptText = computed(() => {
    const kept = (this.z()?.keptPlan ?? []).filter((k) => k.count);
    if (!kept.length) return '';
    return ' Kept first: ' + kept.map((k) => `${k.count} for ${inSentence(k.label)}`).join(', ') + '.';
  });

  constructor() {
    effect(() => {
      const open = this.open();
      const code = this.code();
      untracked(() => {
        if (!open || !code) return;
        this.z.set(null);
        this.draw.set(null);
        this.problem.set('');
        this.done.set('');
        this.changing.set(false);
        this.load(code);
      });
    });
  }

  private load(code: string): void {
    this.trl.get<TrlZoneDetail>(`/vending/zones/${encodeURIComponent(code)}`).subscribe({
      next: (k) => {
        this.z.set(k);
        this.form = { kind: k.kind, spots: k.spots, hours: k.hours, decidedOn: this.today(), decision: '' };
      },
      error: (e) => this.problem.set(errorText(e)),
    });
  }

  runDraw(): void {
    const k = this.z();
    if (!k) return;
    this.busy.set(true);
    this.problem.set('');
    this.trl.post<{ draw: TrlDraw; message: string }>(`/vending/zones/${encodeURIComponent(k.code)}/draw`).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.draw.set(r.draw);
        this.done.set(r.message);
        this.load(k.code);
        this.changed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }

  change(): void {
    const k = this.z();
    if (!k) return;
    if (this.form.decision.trim().length < 10) return this.problem.set('Write the decision as the minutes record it.');
    this.busy.set(true);
    this.problem.set('');
    this.trl.post<{ zone: TrlZoneDetail; message: string }>(`/vending/zones/${encodeURIComponent(k.code)}/change`, {
      kind: this.form.kind, spots: this.form.kind === 'NONE' ? 0 : this.form.spots, hours: this.form.hours.trim(),
      decidedOn: this.form.decidedOn, decision: this.form.decision.trim(),
    }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.z.set(r.zone);
        this.changing.set(false);
        this.done.set(r.message);
        this.changed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
