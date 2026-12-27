import { AfterViewInit, Component, ElementRef, HostListener, inject, input, output, signal, viewChild } from '@angular/core';
import { BpmService } from '../../../core/services/bpm.service';
import { refusalText } from '../../../shared/register';
import { FieldComponent } from '../../../shared/ui';
import { BpmApplication, at } from '../bpm-utils';

/** Signing the undertakings: the owner reads them and enters the code sent to their phone. At the office they can sign on paper. */
@Component({
  selector: 'app-bpm-sign',
  standalone: true,
  imports: [FieldComponent],
  template: `
    <div class="ptx-modal-backdrop" (click)="cancel()"></div>
    <section class="ptx-modal" role="dialog" aria-modal="true" aria-labelledby="bs-title">
      <div class="ptx-modal-head"><h2 #title id="bs-title" tabindex="-1">{{ staff() ? 'The owner signs the undertakings' : 'Sign the undertakings' }}</h2></div>
      <div class="ptx-modal-body">
        <form class="bpm-sign" (submit)="$event.preventDefault(); sign()" novalidate>
          <p>{{ a().applicantName }}, for {{ a().projectName }}:</p>
          <ol>@for (u of a().site?.undertaking?.items || []; track u.code) { <li>{{ u.en }}</li> }</ol>
          @if (sent(); as t) {
            <p role="status">{{ t }}</p>
            <pj-field label="Code of 6 digits" [error]="problem()"><input #code class="pj-input bpm-code" inputmode="numeric" autocomplete="one-time-code" maxlength="6" [value]="typed()" (input)="typed.set($any($event.target).value.replace(re, ''))" /></pj-field>
          } @else if (problem()) { <p class="bpm-sign-bad" role="alert">{{ problem() }}</p> }
        </form>
      </div>
      <div class="ptx-modal-foot pj-btn-row">
        @if (sent()) {
          <button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()" (click)="sign()">Sign</button>
          <button type="button" class="pj-btn pj-btn-tertiary" [disabled]="busy()" (click)="send()">Send another code</button>
        } @else {
          @if (staff()) { <button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" (click)="give({ onPaper: true }, 'The undertakings are signed on paper.')">Signed on paper in front of me</button> }
          <button type="button" class="pj-btn" [class.pj-btn-main]="!staff()" [class.pj-btn-secondary]="staff()" [disabled]="busy()" [attr.aria-busy]="busy()" (click)="send()">{{ staff() ? 'Send a code to the owner' : 'I agree, send me a code' }}</button>
        }
        <button type="button" class="pj-btn pj-btn-secondary" [disabled]="busy()" (click)="cancel()">Go back</button>
      </div>
    </section>
  `,
  styles: `
    h2:focus { outline: none; }
    .bpm-sign { display: grid; gap: var(--pj-space-4); }
    .bpm-sign p { margin: 0; }
    .bpm-sign ol { display: grid; gap: var(--pj-space-3); margin: 0; padding-left: var(--pj-space-5); }
    .bpm-code { max-width: 11rem; font-size: var(--pj-text-heading); letter-spacing: 0.2em; font-variant-numeric: tabular-nums; }
    .bpm-sign-bad { color: var(--pj-problem-ink); font-weight: var(--pj-weight-bold); }
  `,
})
export class BpmSignComponent implements AfterViewInit {
  readonly a = input.required<BpmApplication>();
  readonly staff = input(false);
  readonly closed = output<{ text: string; answer: BpmApplication } | null>();
  private bpm = inject(BpmService);
  private title = viewChild.required<ElementRef<HTMLElement>>('title');
  private code = viewChild<ElementRef<HTMLInputElement>>('code');
  readonly re = /\D/g;
  readonly sent = signal('');
  readonly typed = signal('');
  readonly problem = signal('');
  readonly busy = signal(false);

  ngAfterViewInit(): void {
    this.title().nativeElement.focus();
  }

  send(): void {
    this.busy.set(true);
    this.problem.set('');
    this.bpm.post<{ sentTo: string; minutes: number; devCode?: string }>(at(this.a(), 'sign/code')).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.typed.set('');
        this.sent.set(r.devCode ? `Code sent to ${r.sentTo}. Test system: the code is ${r.devCode}.` : `Code sent to ${r.sentTo}. It works for ${r.minutes} minutes.`);
        setTimeout(() => this.code()?.nativeElement.focus());
      },
      error: (e) => this.failed(e),
    });
  }

  sign(): void {
    if (this.busy() || !this.sent()) return;
    if (!/^\d{6}$/.test(this.typed())) return this.problem.set('Enter the 6 digits of the code');
    this.give({ code: this.typed() }, this.staff() ? 'The undertakings are signed. The fee can be paid now.' : 'Signed. You can go on.');
  }

  give(body: any, text: string): void {
    this.busy.set(true);
    this.problem.set('');
    this.bpm.post<BpmApplication>(at(this.a(), 'sign'), body).subscribe({ next: (x) => { this.busy.set(false); this.closed.emit({ text, answer: x }); }, error: (e) => this.failed(e) });
  }

  private failed(e: any): void {
    this.busy.set(false);
    this.problem.set(refusalText(e));
  }

  /** Closes this form only: without preventDefault the browser would also close a side panel it was opened from. */
  @HostListener('document:keydown.escape', ['$event'])
  escape(event: Event): void {
    event.preventDefault();
    this.cancel();
  }

  cancel(): void {
    if (!this.busy()) this.closed.emit(null);
  }
}
