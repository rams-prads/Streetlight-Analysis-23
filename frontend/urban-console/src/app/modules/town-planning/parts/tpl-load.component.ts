import { Component, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TplService } from '../../../core/services/tpl.service';
import { refusalText } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';

/** The shapes of a map file, or why it cannot be read. */
export function readShapes(text: string): { features: any[]; problem: string } {
  try {
    const x = JSON.parse(text), features = x?.type === 'FeatureCollection' ? x.features : x?.type === 'Feature' ? [x] : null;
    if (!Array.isArray(features)) return { features: [], problem: 'This is not a GeoJSON file. Ask for the layer saved as GeoJSON.' };
    if (!features.length) return { features: [], problem: 'The file has no shapes in it.' };
    const flat = (c: any): number[] => (typeof c?.[0] === 'number' ? c : flat(c?.[0] || [])), first = flat(features[0]?.geometry?.coordinates);
    if (Math.abs(first[0]) > 180 || Math.abs(first[1]) > 90) return { features: [], problem: 'The file is not in latitude and longitude (WGS 84). Save it again in that system.' };
    return { features, problem: '' };
  } catch {
    return { features: [], problem: 'This file could not be read. Choose a GeoJSON file.' };
  }
}

/** The server takes the shapes back as the collection they came in. */
export function asCollection(features: any[]): { type: 'FeatureCollection'; features: any[] } {
  return { type: 'FeatureCollection', features };
}

/** Reads a map file from the planning authority into a draft plan, or into the protected areas. The file is read here and its shapes are sent. */
@Component({
  selector: 'app-tpl-load',
  standalone: true,
  imports: [...PJ_UI, FormsModule],
  template: `
    <pj-side-panel [open]="open()" [heading]="what() === 'areas' ? 'Load protected areas from a file' : 'Load a map file into this draft'" (closed)="open.set(false)">
      <form class="tpl-load" (submit)="$event.preventDefault(); send()" novalidate>
        <p class="ptx-muted">A GeoJSON file, as every mapping program saves. {{ what() === 'areas' ? 'Each shape needs a name.' : 'Shapes with the same number replace the ones before them.' }}</p>
        <pj-field [label]="what() === 'areas' ? 'What the shapes are' : 'Which layer it is'" [error]="kindError()"><select class="pj-input" name="kind" [(ngModel)]="kind"><option value="">Choose</option>@for (k of kinds(); track k.code) { <option [value]="k.code">{{ k.name }}</option> }</select></pj-field>
        <pj-field label="File" [error]="fileError()"><input class="pj-input" type="file" accept=".geojson,.json,application/geo+json,application/json" (change)="read($any($event.target).files[0])" /></pj-field>
        @if (features().length) { <p role="status"><b>{{ features().length }}</b> {{ features().length === 1 ? 'shape' : 'shapes' }} in {{ name() }}</p> }
        @if (what() === 'plan') { <label class="uch-tick"><input type="checkbox" name="whole" [(ngModel)]="whole" /> <span>This is the whole layer: take out what is not in the file</span></label> }
        <label class="uch-tick"><input type="checkbox" name="surveyed" [(ngModel)]="surveyed" /> <span>These were measured on the ground</span></label>
        @if (what() === 'areas') { <pj-field label="Where the file is from" [error]="reasonError()"><input class="pj-input" name="reason" maxlength="500" [(ngModel)]="reason" /></pj-field> }
        @if (problem()) { <p class="uch-bad" role="alert">{{ problem() }}</p> }
        @if (result(); as r) { <div class="ptx-alert" [class.ok]="!r.problemCount" role="status"><div><p>{{ r.message }}</p>@if (r.problems?.length) { <ul class="uch-dots">@for (p of r.problems; track $index) { <li>{{ p }}</li> }</ul> }</div></div> }
      </form>
      <div pjPanelFoot class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()" (click)="send()">Load it</button><button type="button" class="pj-btn pj-btn-secondary" (click)="open.set(false)">Close</button></div>
    </pj-side-panel>
  `,
})
export class TplLoadComponent {
  readonly what = input<'areas' | 'plan'>('plan');
  readonly planNo = input('');
  readonly kinds = input<{ code: string; name: string }[]>([]);
  readonly loaded = output<void>();
  private api = inject(TplService);
  readonly open = signal(false);
  readonly busy = signal(false);
  readonly features = signal<any[]>([]);
  readonly name = signal('');
  readonly result = signal<any>(null);
  readonly problem = signal('');
  readonly kindError = signal('');
  readonly fileError = signal('');
  readonly reasonError = signal('');
  kind = '';
  whole = false;
  surveyed = false;
  reason = '';

  show(): void {
    this.features.set([]);
    this.result.set(null);
    this.problem.set('');
    this.fileError.set('');
    this.open.set(true);
  }

  async read(f?: File): Promise<void> {
    this.features.set([]);
    this.result.set(null);
    if (!f) return;
    const r = f.size > 25 * 1024 * 1024 ? { features: [], problem: 'The file is over 25 MB. Load it in parts.' } : readShapes(await f.text());
    this.fileError.set(r.problem);
    this.features.set(r.features);
    this.name.set(f.name);
  }

  send(): void {
    this.kindError.set(this.kind ? '' : 'Choose what it is');
    if (!this.features().length && !this.fileError()) this.fileError.set('Choose the file');
    this.reasonError.set(this.what() === 'areas' && this.reason.trim().length < 5 ? 'Say where it is from' : '');
    if (this.kindError() || this.fileError() || this.reasonError()) return;
    this.busy.set(true);
    this.problem.set('');
    const features = asCollection(this.features());
    const file = this.what() === 'areas' ? this.api.post('/areas/file', { kind: this.kind, features, surveyed: this.surveyed, reason: this.reason.trim() })
      : this.api.post(`/plans/${encodeURIComponent(this.planNo())}/file`, { layer: this.kind, features, whole: this.whole, surveyed: this.surveyed });
    file.subscribe({ next: (r) => { this.busy.set(false); this.result.set(r); this.loaded.emit(); }, error: (e) => { this.busy.set(false); this.problem.set(refusalText(e)); } });
  }
}
