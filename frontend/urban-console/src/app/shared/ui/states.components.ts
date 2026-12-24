import { AfterViewInit, Component, ElementRef, computed, effect, input, output, viewChild } from '@angular/core';
import { IconComponent } from '../components/icon/icon.component';

/**
 * Confirmation panel (spec section 5): shown after something is sent or paid. A full-width green panel with the receipt or
 * reference number in mono, then what happens next and a download link (the projected content). The title takes focus so
 * screen readers announce the outcome at once.
 *
 *   <pj-confirmation heading="Payment received" refLabel="Your receipt number" [reference]="receiptNo">
 *     <p>We have sent the receipt to your mobile.</p> <a class="pj-link" [href]="pdf">Download the receipt (PDF)</a>
 *   </pj-confirmation>
 */
@Component({
  selector: 'pj-confirmation',
  standalone: true,
  host: { class: 'pj-confirmation' },
  template: `
    <div class="pj-confirmation-panel">
      <h2 #title class="pj-confirmation-title" tabindex="-1">{{ heading() }}</h2>
      @if (reference()) {
        <p class="pj-confirmation-ref-label">{{ refLabel() }}<span class="pj-confirmation-ref">{{ reference() }}</span></p>
      }
    </div>
    <ng-content></ng-content>
  `,
})
export class ConfirmationComponent implements AfterViewInit {
  readonly heading = input.required<string>();
  readonly refLabel = input<string>('Your reference number');
  readonly reference = input<string>('');
  /** Moves focus to the title when shown (on by default, as it follows the person's own action). */
  readonly autofocus = input<boolean>(true);
  private title = viewChild.required<ElementRef<HTMLElement>>('title');

  ngAfterViewInit(): void {
    if (this.autofocus()) this.title().nativeElement.focus();
  }
}

/**
 * Empty state (spec section 5): an icon, a one-line headline naming the space, one sentence and one action (projected).
 *
 *   <pj-empty-state icon="ri-file-list-3-line" heading="No bills yet" text="Bills appear here once the half-year is billed." />
 */
@Component({
  selector: 'pj-empty-state',
  standalone: true,
  imports: [IconComponent],
  host: { class: 'pj-empty' },
  template: `
    <span class="pj-empty-icon"><app-icon [name]="icon()" [size]="24"></app-icon></span>
    <p class="pj-empty-title">{{ heading() }}</p>
    @if (text()) { <p class="pj-empty-text">{{ text() }}</p> }
    <ng-content></ng-content>
  `,
})
export class EmptyStateComponent {
  readonly icon = input<string>('ri-inbox-line');
  readonly heading = input.required<string>();
  readonly text = input<string>('');
}

/**
 * Error state (spec section 5): what failed, that the person's work is safe, what to do, a "Try again" button, and the
 * help desk contact from the city's settings when it has one. Announced as an alert when it appears.
 *
 *   <pj-error-state heading="We could not load the properties" (retry)="load()" [phone]="city.contactPhone" />
 */
@Component({
  selector: 'pj-error-state',
  standalone: true,
  imports: [IconComponent],
  host: { class: 'pj-error-state', role: 'alert' },
  template: `
    <p class="pj-error-title"><app-icon name="ri-error-warning-line" [size]="24"></app-icon><span>{{ heading() }}</span></p>
    <p>{{ te() && safeText() === SAFE ? 'మీరు ఇచ్చిన వివరాలు పోలేదు.' : safeText() }}</p>
    <p>{{ te() && todo() === TODO ? 'ఇంటర్నెట్ కనెక్షన్ చూసి మళ్లీ ప్రయత్నించండి.' : todo() }}</p>
    <button type="button" class="pj-btn pj-btn-secondary" (click)="retry.emit()">
      <app-icon name="ri-refresh-line" [size]="20"></app-icon> {{ te() ? 'మళ్లీ ప్రయత్నించండి' : 'Try again' }}
    </button>
    @if (contact()) { <p class="pj-error-contact">If it keeps happening, contact the help desk: {{ contact() }}</p> }
  `,
})
export class ErrorStateComponent {
  /** What failed, plainly: "We could not load the properties". */
  readonly heading = input.required<string>();
  protected readonly SAFE = 'Nothing you entered has been lost.';
  protected readonly TODO = 'Check your connection and try again.';
  readonly safeText = input<string>(this.SAFE);
  readonly todo = input<string>(this.TODO);
  /** Telugu, on a citizen's page. */
  readonly te = input(false);
  /** The help desk phone and email from the city's settings; the line is left out when there are none. */
  readonly phone = input<string | null | undefined>('');
  readonly email = input<string | null | undefined>('');
  readonly retry = output<void>();

  readonly contact = computed(() => [this.phone(), this.email()].filter((v) => !!v && String(v).trim()).join(' · '));
}

/** One problem in a form: the id of the field it belongs to, and what to do about it. */
export interface PjFormError {
  fieldId: string;
  text: string;
}

/**
 * Error summary (spec section 8): when a form is sent with problems, a box at the top lists each one as a link to its
 * field, takes focus and is announced. Each field also shows its own error (pj-field [error]).
 *
 *   <pj-error-summary [errors]="errors()" />
 */
@Component({
  selector: 'pj-error-summary',
  standalone: true,
  template: `
    @if (errors().length) {
      <div #box class="pj-error-summary" role="alert" tabindex="-1" [attr.aria-labelledby]="titleId">
        <h2 class="pj-error-summary-title" [id]="titleId">There is a problem</h2>
        <ul>
          @for (e of errors(); track e.fieldId) {
            <li><a class="pj-link" [href]="'#' + e.fieldId" (click)="go($event, e.fieldId)">{{ e.text }}</a></li>
          }
        </ul>
      </div>
    }
  `,
})
export class ErrorSummaryComponent {
  private static next = 0;
  readonly titleId = `pj-error-summary-${++ErrorSummaryComponent.next}`;
  readonly errors = input<PjFormError[]>([]);
  private box = viewChild<ElementRef<HTMLElement>>('box');

  constructor() {
    // every time the list of problems is shown again (a new attempt to send), focus moves to it
    effect(() => {
      if (this.errors().length) queueMicrotask(() => this.box()?.nativeElement.focus());
    });
  }

  go(event: Event, fieldId: string): void {
    event.preventDefault();
    const field = document.getElementById(fieldId);
    if (!field) return;
    field.scrollIntoView({ block: 'center' });
    field.focus();
  }
}

/**
 * Skeleton (spec section 5): grey shapes in the final layout while content loads, so nothing jumps when it arrives.
 * Hidden from screen readers; mark the loading region aria-busy="true" instead.
 *
 *   <pj-skeleton width="60%" />  <pj-skeleton shape="block" />
 */
@Component({
  selector: 'pj-skeleton',
  standalone: true,
  host: {
    class: 'pj-skeleton',
    'aria-hidden': 'true',
    '[class.block]': "shape() === 'block'",
    '[class.circle]': "shape() === 'circle'",
    '[style.width]': 'width()',
    '[style.height]': 'height() || null',
  },
  template: ``,
})
export class SkeletonComponent {
  readonly shape = input<'line' | 'block' | 'circle'>('line');
  readonly width = input<string>('100%');
  readonly height = input<string>('');
}

/**
 * Skeleton rows for a table while it loads: <tbody pjSkeletonRows [rows]="5" [columns]="5"></tbody>. The first column gets
 * two lines, like the identity column it stands in for.
 */
@Component({
  selector: 'tbody[pjSkeletonRows]',
  standalone: true,
  imports: [SkeletonComponent],
  host: { 'aria-hidden': 'true' },
  template: `
    @for (r of rowList(); track r) {
      <tr class="pj-skeleton-row">
        @for (c of columnList(); track c) {
          <td [class.pj-col-md]="hideFrom().md.includes(c)" [class.pj-col-lg]="hideFrom().lg.includes(c)">
            @if (c === 0) { <pj-skeleton width="70%" /><pj-skeleton width="40%" height="0.75em" style="margin-top: 0.375rem" /> }
            @else { <pj-skeleton [width]="c % 2 ? '60%' : '45%'" /> }
          </td>
        }
      </tr>
    }
  `,
})
export class SkeletonRowsComponent {
  readonly rows = input<number>(5);
  readonly columns = input<number>(4);
  /** Column indexes that only show from 768px (md) or 1024px (lg), matching the real table's columns. */
  readonly hideFrom = input<{ md: number[]; lg: number[] }>({ md: [], lg: [] });
  readonly rowList = computed(() => Array.from({ length: Math.max(0, this.rows()) }, (_, i) => i));
  readonly columnList = computed(() => Array.from({ length: Math.max(1, this.columns()) }, (_, i) => i));
}

/**
 * The 3px progress line for an action in progress (spec section 5), placed under the top bar or at the top of a panel.
 * A moving line while active; with reduced motion, a still one.
 */
@Component({
  selector: 'pj-progress-line',
  standalone: true,
  host: {
    class: 'pj-progress-line',
    '[class.active]': 'active()',
    role: 'progressbar',
    '[attr.aria-hidden]': '!active()',
    '[attr.aria-label]': 'label()',
  },
  template: ``,
})
export class ProgressLineComponent {
  readonly active = input<boolean>(false);
  readonly label = input<string>('Working on it');
}

/**
 * The head of each step in a step-by-step form (spec section 5): a Back link, "Step 2 of 5" and the step's question as the
 * title. The title takes focus on each new step so screen readers announce where the person is.
 *
 *   <pj-step-head [step]="2" [of]="5" heading="Who owns the property?" (back)="prev()" />
 */
@Component({
  selector: 'pj-step-head',
  standalone: true,
  imports: [IconComponent],
  host: { class: 'pj-step-head' },
  template: `
    @if (step() > 1 || showBack()) {
      <button type="button" class="pj-link pj-step-back" (click)="back.emit()">
        <app-icon name="ri-arrow-left-s-line" [size]="20"></app-icon>{{ backLabel() }}
      </button>
    }
    <span class="pj-step-count">{{ countText() || 'Step ' + step() + ' of ' + of() }}</span>
    <h2 #title class="pj-step-title" tabindex="-1">{{ heading() }}</h2>
  `,
})
export class StepHeadComponent {
  readonly step = input.required<number>();
  readonly of = input.required<number>();
  readonly heading = input.required<string>();
  /** Show Back on the first step too (to leave the form). */
  readonly showBack = input<boolean>(false);
  /** For screens in another language: the Back link and the "Step 2 of 5" line. */
  readonly backLabel = input<string>('Back');
  readonly countText = input<string>('');
  readonly back = output<void>();
  private title = viewChild.required<ElementRef<HTMLElement>>('title');
  private seen = false;

  constructor() {
    effect(() => {
      this.step();
      this.heading();
      const el = this.title().nativeElement;
      // not on first render (the page's own heading comes first), then on every step change
      if (this.seen) queueMicrotask(() => el.focus());
      this.seen = true;
    });
  }
}
