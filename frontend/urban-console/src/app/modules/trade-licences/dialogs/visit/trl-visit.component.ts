import { Component, OnDestroy, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { TrlInspection, TrlInspectionsSetup, TrlProofStatus, TrlWhere } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { dateText, timeText } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, FieldComponent, PjTone, SidePanelComponent, SkeletonComponent, TagComponent } from '../../../../shared/ui';
import { errorText } from '../../trl-utils';

type Result = 'TRADING' | 'NOT_A_TRADE' | 'NOT_FOUND';
type Photo = { name: string; ref: string; takenAt: string; latitude?: number; longitude?: number };

/**
 * One visit (TRL-T14, T12). The inspector answers the checklist at the place, yes or no, with a note for anything wrong and
 * photos, and the phone's position; or, at a place that may be unlicensed, says what was found. The licensing officer reads
 * the report here, and moves a visit still to be made to another day or inspector.
 */
@Component({
  selector: 'app-trl-visit',
  standalone: true,
  imports: [FormsModule, RouterLink, IconComponent, ConfirmationComponent, FieldComponent, SidePanelComponent, SkeletonComponent, TagComponent],
  template: `
    <pj-side-panel class="trl-wide-panel" [open]="open()" [heading]="v()?.name || 'Visit'" (closed)="closed.emit()">
      @if (v()) { <pj-tag pjPanelTag [tone]="tone()">{{ stateText() }}</pj-tag> }
      @if (v(); as k) {
        <div class="trl-panel">
          <p class="trl-note">{{ k.kindText }}.
            @if (k.licenceNo) { Licence <a class="pj-link pj-mono" [routerLink]="['/modules/trl/trades', k.licenceNo]">{{ k.licenceNo }}</a>, {{ k.trade }}, }
            @else if (k.suspect) { Case <span class="pj-mono">{{ k.suspect.ref }}</span>, {{ k.suspect.score }} of 5 records agree, }
            ward {{ k.ward?.number }}{{ k.place ? ', ' + k.place : '' }}.</p>
          @if (k.status === 'DUE' && k.shop) {
            <p class="trl-note"><a class="pj-link" [href]="k.shop.directions" target="_blank" rel="noopener noreferrer">Directions to the place</a>
              @if (k.shop.approximate) { (its position on the map is only approximate) }</p>
          }

          @if (k.status === 'DUE') {
            <p class="trl-now-line">{{ dueLine(k) }}</p>
            @if (k.lastVisit; as l) {
              <p class="trl-note">Last visit {{ date(l.on) }} by {{ l.by }}: {{ l.findings ? l.findings + (l.findings === 1 ? ' finding' : ' findings') : 'all clear' }}. Visited {{ k.every }}.</p>
            }
            @if (!canReport() && k.questions.length) {
              <h3 class="trl-h3">What the inspector checks</h3>
              <ul class="trl-steps">@for (q of k.questions; track q) { <li>{{ q }}</li> }</ul>
            }
          }

          @if (done()) {
            <pj-confirmation [heading]="doneHeading()" refLabel="Visit" [reference]="k.licenceNo || k.suspect?.ref || ''"><p>{{ done() }}</p></pj-confirmation>
          }

          <!-- the report, once sent -->
          @if (k.status === 'DONE') {
            <p class="trl-now-line">{{ k.resultText }}, {{ date(k.doneOn) }}{{ k.doneAt ? ' at ' + time(k.doneAt) : '' }}, by {{ k.inspectorName }}.</p>
            @if (k.answers.length) {
              <ul class="trl-answers" aria-label="Checklist">
                @for (a of k.answers; track a.question) {
                  <li [class.no]="!a.ok"><app-icon [name]="a.ok ? 'ri-checkbox-circle-line' : 'ri-close-circle-line'" [size]="20"></app-icon>
                    <span>{{ a.question }}</span><b>{{ a.ok ? 'Yes' : 'No' }}</b></li>
                }
              </ul>
            }
            @if (k.note) { <blockquote class="trl-quote">{{ k.note }}</blockquote> }
            @if (k.proof; as p) {
              <p class="trl-note"><pj-tag [tone]="proofTone(p.status)">{{ p.statusText }}</pj-tag>
                @if (p.distanceM !== null) { {{ p.distanceM.toLocaleString('en-IN') }} m from the shop. }
                @if (p.accuracyM !== null) { Position good to {{ p.accuracyM }} m. }
                @if (p.placed) { The shop's position on the map was set from this visit. }</p>
              @if (p.reason) { <blockquote class="trl-quote">{{ p.reason }}</blockquote> }
            }
            @if (k.photos.length) {
              <div class="trl-photos">
                @for (p of k.photos; track p.ref) {
                  <button type="button" class="trl-photo" (click)="openPhoto(p.ref)"><app-icon name="ri-image-line" [size]="18"></app-icon>{{ p.name }}{{ p.takenAt ? ', ' + time(p.takenAt) : '' }}</button>
                }
              </div>
            }
          }

          <!-- the inspector's form at the place -->
          @if (k.status === 'DUE' && canReport() && !done()) {
            <form class="pj-form-stack trl-visit-form" id="trl-visit-form" (submit)="$event.preventDefault(); send()" novalidate>
              @if (k.questions.length) {
                <fieldset class="trl-fieldset">
                  <legend>At the place</legend>
                  @for (q of k.questions; track q; let i = $index) {
                    <div class="trl-yn" role="group" [attr.aria-label]="q">
                      <p>{{ q }}</p>
                      <div>
                        <button type="button" class="yes" [attr.aria-pressed]="answers()[i] === true" (click)="answer(i, true)">Yes</button>
                        <button type="button" class="no" [attr.aria-pressed]="answers()[i] === false" (click)="answer(i, false)">No</button>
                      </div>
                    </div>
                  }
                </fieldset>
              } @else if (k.kind === 'DRIVE_LAPSED') {
                <fieldset class="trl-fieldset">
                  <legend>This licence was not renewed. What you found</legend>
                  <label class="pj-choice"><input type="radio" name="result" value="TRADING" [(ngModel)]="result" /><span>The trade is still running</span></label>
                  <label class="pj-choice"><input type="radio" name="result" value="NOT_FOUND" [(ngModel)]="result" /><span>It has closed or moved</span></label>
                </fieldset>
              } @else {
                <fieldset class="trl-fieldset">
                  <legend>What you found</legend>
                  <label class="pj-choice"><input type="radio" name="result" value="TRADING" [(ngModel)]="result" /><span>A trade is running here without a licence</span></label>
                  <label class="pj-choice"><input type="radio" name="result" value="NOT_A_TRADE" [(ngModel)]="result" /><span>No trade: a house, or the record is wrong</span></label>
                  <label class="pj-choice"><input type="radio" name="result" value="NOT_FOUND" [(ngModel)]="result" /><span>Nothing at the place, or it has closed</span></label>
                </fieldset>
                @if (result === 'TRADING') {
                  <div class="trl-grid2">
                    <pj-field label="The trade you found">
                      <select class="pj-input" name="trade" [(ngModel)]="tradeId">
                        <option value="">Choose the trade</option>
                        @for (t of setup()?.trades ?? []; track t.id) { <option [value]="t.id">{{ t.name }}</option> }
                      </select>
                    </pj-field>
                    <pj-field label="Name on the board" hint="If there is one"><input class="pj-input" name="sign" maxlength="150" [(ngModel)]="sign" /></pj-field>
                  </div>
                  <p class="trl-note">The owner is told to apply within {{ replyDays() }} days. The first fee then carries a one-time penalty for trading without a licence.</p>
                }
              }
              @if (k.asksRoadWidth) {
                <pj-field label="Road width in front, in feet, if you measured it" [hint]="'On record: ' + k.roadWidthFt + ' ft. The fee follows the road.'">
                  <input class="pj-input short" type="number" min="1" max="1000" name="roadWidth" [(ngModel)]="roadWidth" />
                </pj-field>
              }
              <pj-field [label]="findings() ? 'What was wrong' : 'Your note'" [hint]="findings() ? 'Goes to the licensing officer with the report' : 'Anything the office should know'">
                <textarea class="pj-input" name="note" rows="3" maxlength="2000" [(ngModel)]="note"></textarea>
              </pj-field>
              <div class="trl-attach">
                <label class="pj-btn pj-btn-secondary trl-file-btn"><app-icon name="ri-camera-line" [size]="18"></app-icon>
                  {{ photos().length ? 'Add another photo' : 'Add a photo' }}
                  <input type="file" accept="image/jpeg,image/png,image/webp" capture="environment" (change)="attach($event)" /></label>
                <button type="button" class="pj-btn pj-btn-tertiary" (click)="locate()"><app-icon name="ri-map-pin-line" [size]="18"></app-icon>
                  {{ point() ? 'Place recorded' : 'Record where I am' }}</button>
                @if (photos().length) { <p class="trl-note">{{ photos().length }} {{ photos().length === 1 ? 'photo' : 'photos' }} added.</p> }
                @if (where()) { <p class="trl-note" role="status">{{ where() }}</p> }
              </div>
              @if (check(); as c) {
                <p class="trl-note" role="status"><pj-tag [tone]="proofTone(c.status)">{{ c.statusText }}</pj-tag> {{ checkText(c) }}</p>
                @if (c.needsReason) {
                  <pj-field label="Why are you not at the place?" hint="Goes to the licensing officer with the report">
                    <textarea class="pj-input" name="awayReason" rows="2" maxlength="500" [(ngModel)]="awayReason"></textarea>
                  </pj-field>
                  @if (c.canMove) {
                    <label class="pj-choice"><input type="checkbox" name="moveShop" [(ngModel)]="moveShop" [disabled]="!c.accuracyOk" />
                      <span>The shop is here: move it on the map to where I am</span></label>
                    @if (!c.accuracyOk) { <p class="trl-note">Moving it needs a position good to {{ c.goodAccuracyM }} m. Record again in the open.</p> }
                  }
                }
              } @else if (!point()) {
                <p class="trl-note">Record where you are, so the report shows the visit was made at the place.</p>
              }
              @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
            </form>
          }

          <!-- the officer moves a visit still to be made -->
          @if (k.status === 'DUE' && canAssign() && !done()) {
            <details class="trl-move" [open]="moving()" (toggle)="moving.set($any($event.target).open)">
              <summary>Move to another day or inspector</summary>
              <div class="trl-grid2">
                <pj-field label="Inspector">
                  <select class="pj-input" name="who" [(ngModel)]="who">
                    @for (p of setup()?.inspectors ?? []; track p.username) { <option [value]="p.username">{{ p.name }}</option> }
                  </select>
                </pj-field>
                <pj-field label="Day"><input class="pj-input" type="date" name="day" [min]="today()" [(ngModel)]="day" /></pj-field>
              </div>
              <p><button type="button" class="pj-btn pj-btn-secondary" [disabled]="busy()" (click)="move()">Move the visit</button></p>
              @if (moveProblem()) { <p class="trl-problem" role="alert">{{ moveProblem() }}</p> }
            </details>
          }
        </div>
      } @else if (problem()) {
        <p class="trl-problem" role="alert">{{ problem() }}</p>
      } @else {
        <div aria-busy="true"><pj-skeleton width="60%" /><pj-skeleton shape="block" height="220px" /></div>
      }
      <div pjPanelFoot class="trl-foot">
        @if (v()?.status === 'DUE' && canReport() && !done()) {
          <button type="submit" form="trl-visit-form" class="pj-btn pj-btn-main" [disabled]="busy()">Send the report</button>
        }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class TrlVisitComponent implements OnDestroy {
  readonly open = input(false);
  readonly visitId = input.required<string>();
  readonly permissions = input<string[]>([]);
  readonly setup = input<TrlInspectionsSetup | null>(null);
  readonly replyDays = input<number>(15);
  readonly closed = output<void>();
  readonly changed = output<void>();
  private trl = inject(TrlService);
  readonly v = signal<TrlInspection | null>(null);
  readonly answers = signal<(boolean | null)[]>([]);
  readonly photos = signal<Photo[]>([]);
  readonly point = signal<{ latitude: number; longitude: number; accuracyM: number } | null>(null);
  readonly check = signal<TrlWhere | null>(null);
  readonly where = signal('');
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly moveProblem = signal('');
  readonly moving = signal(false);
  readonly done = signal('');
  readonly doneHeading = signal('');
  readonly date = dateText;
  readonly time = timeText;
  result: Result | '' = '';
  tradeId = '';
  sign = '';
  note = '';
  awayReason = '';
  roadWidth: number | null = null;
  moveShop = false;
  who = '';
  day = '';
  private urls: string[] = [];

  readonly canReport = computed(() => this.permissions().includes('inspections.report'));
  readonly canAssign = computed(() => this.permissions().includes('inspections.assign'));
  readonly findings = computed(() => this.answers().filter((a) => a === false).length);
  readonly today = computed(() => this.setup()?.today ?? '');
  readonly tone = computed<PjTone>(() => {
    const k = this.v();
    if (!k) return 'neutral';
    if (k.status === 'DONE') return k.findings ? 'pending' : 'done';
    return k.dueOn < this.today() ? 'problem' : 'info';
  });
  readonly stateText = computed(() => {
    const k = this.v();
    if (!k) return '';
    if (k.status === 'DONE') return k.resultText;
    return k.dueOn < this.today() ? 'Overdue' : 'To visit';
  });

  constructor() {
    effect(() => {
      const open = this.open();
      const id = this.visitId();
      untracked(() => {
        if (!open || !id) return;
        this.v.set(null);
        this.problem.set('');
        this.moveProblem.set('');
        this.done.set('');
        this.moving.set(false);
        this.photos.set([]);
        this.point.set(null);
        this.where.set('');
        this.check.set(null);
        this.awayReason = '';
        this.roadWidth = null;
        this.moveShop = false;
        this.result = '';
        this.tradeId = '';
        this.sign = '';
        this.note = '';
        this.trl.get<TrlInspection>(`/inspections/${id}`).subscribe({
          next: (k) => {
            this.v.set(k);
            this.answers.set(k.questions.map(() => null));
            this.who = k.inspector;
            this.day = k.dueOn;
            this.tradeId = k.suspect?.categoryId ?? '';
            this.sign = k.suspect?.signText ?? '';
          },
          error: (e) => this.problem.set(errorText(e)),
        });
      });
    });
  }

  ngOnDestroy(): void {
    this.urls.forEach((u) => URL.revokeObjectURL(u));
  }

  dueLine(k: TrlInspection): string {
    const when = k.dueOn < this.today() ? `Was due ${dateText(k.dueOn)}` : k.dueOn === this.today() ? 'Due today' : `Due ${dateText(k.dueOn)}`;
    return `${when}, ${k.inspectorName}. ${k.risk === 'HIGH' ? 'High' : k.risk === 'MEDIUM' ? 'Medium' : 'Low'} risk.`;
  }

  answer(i: number, ok: boolean): void {
    this.answers.update((a) => a.map((x, j) => (j === i ? ok : x)));
  }

  attach(event: Event): void {
    const input = event.target as HTMLInputElement;
    for (const file of Array.from(input.files ?? [])) {
      const takenAt = new Date().toISOString();
      this.trl.upload(file, '/inspections/uploads').subscribe({
        next: (r) => {
          this.photos.update((p) => [...p, { name: `Photo ${p.length + 1}`, ref: r.ref, takenAt }]);
          this.stamp(r.ref);
        },
        error: (e) => this.problem.set(errorText(e)),
      });
    }
    input.value = '';
  }

  /** The place a photo was taken, when the phone can say. */
  private stamp(ref: string): void {
    if (!('geolocation' in navigator)) return;
    navigator.geolocation.getCurrentPosition(
      (p) => this.photos.update((all) => all.map((x) => (x.ref === ref ? { ...x, latitude: p.coords.latitude, longitude: p.coords.longitude } : x))),
      () => undefined,
      { enableHighAccuracy: true, timeout: 15000 },
    );
  }

  locate(): void {
    if (!('geolocation' in navigator)) return this.where.set('This device cannot give its position.');
    this.where.set('Finding where you are…');
    navigator.geolocation.getCurrentPosition(
      (p) => {
        this.point.set({ latitude: p.coords.latitude, longitude: p.coords.longitude, accuracyM: Math.round(p.coords.accuracy) });
        this.where.set(`Recorded, to within ${Math.round(p.coords.accuracy)} m.`);
        this.compare();
      },
      () => this.where.set('The position was not given. The report can be sent without it, and will say so.'),
      { enableHighAccuracy: true, timeout: 15000 },
    );
  }

  /** Asks what the recorded position means for this visit: at the place, away from it, or the first position taken. */
  private compare(): void {
    const k = this.v();
    const at = this.point();
    if (!k || !at) return;
    this.check.set(null);
    this.trl.post<TrlWhere>(`/inspections/${k.id}/where`, at).subscribe({
      next: (c) => {
        this.check.set(c);
        if (!c.canMove || !c.accuracyOk) this.moveShop = false;
      },
      error: (e) => this.problem.set(errorText(e)),
    });
  }

  checkText(c: TrlWhere): string {
    if (c.status === 'ON_SITE') return `${c.distanceM} m from the shop.`;
    if (c.status === 'FIRST_FIX') {
      return c.willLearn ? 'The map has only a rough position for this shop; yours will be kept as its position.'
        : `The map has only a rough position for this shop. A position good to ${c.goodAccuracyM} m would be kept as its position.`;
    }
    const how = c.distanceM !== null ? `${c.distanceM.toLocaleString('en-IN')} m from the shop` : 'outside the shop’s ward';
    return `You are ${how}.`;
  }

  proofTone(status: TrlProofStatus): PjTone {
    return status === 'ON_SITE' ? 'done' : status === 'AWAY' ? 'problem' : status === 'FIRST_FIX' ? 'info' : 'neutral';
  }

  send(): void {
    const k = this.v();
    if (!k) return;
    this.problem.set('');
    let body: object;
    if (k.questions.length) {
      const missing = this.answers().findIndex((a) => a === null);
      if (missing >= 0) return this.problem.set(`Answer every question first: ${k.questions[missing]}.`);
      if (this.findings() && this.note.trim().length < 3) return this.problem.set('Say what was wrong: it goes to the licensing officer.');
      body = { answers: k.questions.map((q, i) => ({ question: q, ok: this.answers()[i] })) };
    } else if (k.kind === 'DRIVE_LAPSED') {
      if (!this.result) return this.problem.set('Say whether the trade is still running there.');
      if (this.result === 'NOT_FOUND' && this.note.trim().length < 3) return this.problem.set('Say what you saw at the place.');
      body = { result: this.result };
    } else {
      if (!this.result) return this.problem.set('Say what you found at the place.');
      if (this.result === 'TRADING' && !this.tradeId) return this.problem.set('Choose the trade you found.');
      if (this.result !== 'TRADING' && this.note.trim().length < 3) return this.problem.set('Say what you saw, so the case can be closed.');
      body = { result: this.result, categoryId: this.tradeId || null, signText: this.sign.trim() || null };
    }
    if (this.check()?.needsReason && this.awayReason.trim().length < 5) return this.problem.set('Say why you are not at the place.');
    this.busy.set(true);
    this.trl.post<{ inspection: TrlInspection; message: string }>(`/inspections/${k.id}/report`, {
      ...body, note: this.note.trim() || null, photos: this.photos(), ...(this.point() ?? {}),
      awayReason: this.awayReason.trim() || null, moveShop: this.moveShop, roadWidthFt: this.roadWidth || null,
    }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.v.set(r.inspection);
        this.doneHeading.set('Report sent');
        this.done.set(r.message);
        this.changed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }

  move(): void {
    const k = this.v();
    if (!k) return;
    this.moveProblem.set('');
    if (!this.day) return this.moveProblem.set('Choose the day.');
    this.busy.set(true);
    this.trl.post<{ inspection: TrlInspection; message: string }>(`/inspections/${k.id}/assign`, { inspector: this.who, dueOn: this.day }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.v.set(r.inspection);
        this.moving.set(false);
        this.doneHeading.set('Visit moved');
        this.done.set(r.message);
        this.changed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.moveProblem.set(errorText(e));
      },
    });
  }

  openPhoto(ref: string): void {
    const k = this.v();
    if (!k) return;
    const tab = window.open('', '_blank');
    this.trl.blob(`/inspections/${k.id}/photos/${ref}`).subscribe({
      next: (b) => {
        const url = URL.createObjectURL(b);
        this.urls.push(url);
        if (tab) tab.location.href = url;
      },
      error: (e) => {
        tab?.close();
        this.problem.set(errorText(e));
      },
    });
  }
}
