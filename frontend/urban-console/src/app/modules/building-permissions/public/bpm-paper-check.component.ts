import { HttpClient } from '@angular/common/http';
import { Component, effect, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { environment } from '../../../../environments/environment';
import { PJ_UI, PjTone } from '../../../shared/ui';
import { m3 } from '../bpm-site';
import { dayText, errorText, sqm } from '../bpm-utils';

interface Paper {
  permitNo?: string; projectName?: string; address?: string; floors?: number; heightM?: number; builtUpSqm?: number; approvedAt?: string; validUntil?: string; seal?: string; ocNo?: string | null; valid?: boolean;
  certificate?: { certificateNo: string; partName: string | null; issuedAt: string; conditions: string | null; areaSqm: number } | null;
  rain?: { certificateNo: string; address: string; holdsM3: number; rechargeM3: number; issuedAt: string; validTo: string; valid: boolean; seal: string };
}

/** Where the code on a permit or a certificate leads: what the city has on record under it, to hold next to the paper. */
@Component({
  selector: 'app-bpm-paper-check',
  standalone: true,
  imports: [...PJ_UI, FormsModule],
  template: `
    <div class="bpm-check">
      <form class="bpm-check-form" (submit)="$event.preventDefault(); look()"><pj-field label="Code on the paper"><input class="pj-input pj-mono" name="code" maxlength="40" autocomplete="off" [(ngModel)]="typed" /></pj-field><button type="submit" class="pj-btn pj-btn-main" [disabled]="busy() || !typed.trim()">Check</button></form>
      <div aria-live="polite">
        @if (problem()) { <div class="ptx-alert error"><div><strong>{{ problem() }}</strong> Check the code again. If it is right, the city did not give this paper.</div></div> }
        @if (found(); as f) {
          <section class="ptx-home-panel"><div class="bpm-line"><h2>{{ f.heading }}</h2><pj-tag [tone]="f.tone">{{ f.state }}</pj-tag></div><pj-summary-list [rows]="f.rows" /><p class="bpm-small">The seal here has to be the same as the one printed on the paper.</p></section>
        }
      </div>
    </div>
  `,
})
export class BpmPaperCheckComponent {
  readonly code = input('');
  readonly asked = output<string>();
  private http = inject(HttpClient);
  typed = '';
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly found = signal<{ heading: string; state: string; tone: PjTone; rows: { label: string; value: string }[] } | null>(null);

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
    this.http.get<Paper>(`${environment.apiUrl}/bpm/verify/${encodeURIComponent(code)}`, { headers: { 'X-Silent-Request': 'true' } }).subscribe({ next: (p) => { this.busy.set(false); this.found.set(paperShown(p)); }, error: (e) => { this.busy.set(false); this.problem.set(errorText(e)); } });
  }
}

/** What the record says, in the order it stands on the paper. */
export function paperShown(p: Paper): { heading: string; state: string; tone: PjTone; rows: { label: string; value: string }[] } {
  const row = (label: string, value: string | null | undefined) => (value ? [{ label, value }] : []);
  if (p.rain) {
    const r = p.rain;
    return { heading: 'Rainwater harvesting certificate', state: r.valid ? 'Genuine and in force' : 'Genuine, but no longer in force', tone: r.valid ? 'done' : 'problem',
      rows: [...row('Certificate', r.certificateNo), ...row('Building', r.address), ...row('Holds', m3(r.holdsM3)), ...row('Goes into the ground', `About ${m3(r.rechargeM3)} a year`), ...row('Issued on', dayText(r.issuedAt)), ...row('Good until', dayText(r.validTo)), ...row('Seal', r.seal)] };
  }
  const c = p.certificate;
  return { heading: c ? 'Occupancy certificate' : 'Building permit', state: p.valid ? 'Genuine and in force' : 'Genuine, but no longer in force', tone: p.valid ? 'done' : 'problem',
    rows: [...row(c ? 'Certificate' : 'Permit', c ? c.certificateNo : p.permitNo), ...row('Permit', c ? p.permitNo : ''), ...row('Building', p.projectName), ...row('Address', p.address), ...row('Part', c?.partName), ...row('Size', `${p.floors} ${p.floors === 1 ? 'floor' : 'floors'}, ${p.heightM} m, ${sqm(c ? c.areaSqm : p.builtUpSqm!)}`),
      ...row(c ? 'Issued on' : 'Given on', dayText((c ? c.issuedAt : p.approvedAt)!)), ...row('Good until', c ? '' : dayText(p.validUntil!)), ...row('Conditions', c?.conditions), ...row('Seal', p.seal)] };
}
