import { HttpClient } from '@angular/common/http';
import { Component, effect, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { environment } from '../../../../environments/environment';
import { PJ_UI } from '../../../shared/ui';
import { dayText, errorText } from '../fnc-utils';

interface Notice { noticeNo: string; en: string; buildingName: string; address: string; servedOn: string; until: string; closed: boolean }

/** Where the code on a fire safety notice leads: what the city has on record under it, to hold next to the paper. */
@Component({
  selector: 'app-fnc-notice-check',
  standalone: true,
  imports: [...PJ_UI, FormsModule],
  template: `
    <div class="fnc-check">
      <form class="fnc-check-form" (submit)="$event.preventDefault(); look()"><pj-field label="Code on the notice"><input class="pj-input pj-mono" name="code" maxlength="40" autocomplete="off" [(ngModel)]="typed" /></pj-field><button type="submit" class="pj-btn pj-btn-main" [disabled]="busy() || !typed.trim()">Check</button></form>
      <div aria-live="polite">
        @if (problem()) { <div class="ptx-alert error"><div><strong>{{ problem() }}</strong> Check the code again. If it is right, the city did not send this notice.</div></div> }
        @if (found(); as f) {
          <section class="ptx-home-panel"><div class="fnc-line"><h2>{{ f.en }}</h2><pj-tag [tone]="f.closed ? 'neutral' : 'done'">{{ f.closed ? 'Genuine, and the case is closed' : 'Genuine' }}</pj-tag></div>
            <pj-summary-list [rows]="[{ label: 'Notice', value: f.noticeNo }, { label: 'Building', value: f.buildingName }, { label: 'Address', value: f.address }, { label: 'Given on', value: day(f.servedOn) }, { label: 'Time runs until', value: day(f.until) }]" /></section>
        }
      </div>
    </div>
  `,
})
export class FncNoticeCheckComponent {
  readonly code = input('');
  readonly asked = output<string>();
  private http = inject(HttpClient);
  readonly day = dayText;
  typed = '';
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly found = signal<Notice | null>(null);

  constructor() {
    effect(() => {
      const code = this.code();
      if (!code) return;
      this.typed = code;
      this.read(code);
    });
  }

  /** The same code again asks again; another one goes into the address, so the page can be shared. */
  look(): void {
    const code = this.typed.trim().toUpperCase();
    code === this.code() ? this.read(code) : this.asked.emit(code);
  }

  private read(code: string): void {
    this.busy.set(true);
    this.problem.set('');
    this.found.set(null);
    this.http.get<Notice>(`${environment.apiUrl}/fnc/public/notice/${encodeURIComponent(code)}`, { headers: { 'X-Silent-Request': 'true' } }).subscribe({ next: (n) => { this.busy.set(false); this.found.set(n); }, error: (e) => { this.busy.set(false); this.problem.set(errorText(e)); } });
  }
}
