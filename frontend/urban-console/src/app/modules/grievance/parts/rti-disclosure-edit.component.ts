import { Component, OnChanges, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RtiDisclosure, RtiUnit } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { FieldComponent } from '../../../shared/ui';
import { grvErrorText } from '../grv-utils';

/** Editing one Section 4(1)(b) item (GRV-G25): its text, the latest copy, a link, whether it is published, and its yearly review. */
@Component({
  selector: 'app-rti-disclosure-edit',
  standalone: true,
  imports: [FormsModule, FieldComponent],
  template: `
    <div class="grv-form">
      <pj-field label="What is published" hint="A plain summary; citizens read it on the portal" [error]="error() && !f.summary.trim() ? 'Write a summary.' : ''">
        <textarea class="pj-input" rows="5" maxlength="5000" [(ngModel)]="f.summary"></textarea>
      </pj-field>
      <pj-field label="Latest copy" [optional]="true" [hint]="uploading() ? 'Adding the file…' : f.documentRef ? 'A copy is attached; adding another replaces it' : 'PDF, 5 MB at most'">
        <input class="pj-input" type="file" accept="application/pdf,image/*" (change)="attach($event)" />
      </pj-field>
      <pj-field label="Link" [optional]="true" hint="Where it is published elsewhere, starting https://">
        <input class="pj-input" type="url" [(ngModel)]="f.link" autocomplete="off" />
      </pj-field>
      @if (cityWide()) {
        <pj-field label="Kept by">
          <select class="pj-input" [(ngModel)]="f.unitCode">
            @for (u of units(); track u.code) { <option [value]="u.code">{{ i18n.name(u) }}</option> }
          </select>
        </pj-field>
      }
      <label class="pj-choice"><input type="checkbox" [(ngModel)]="f.published" /><span>Published on the citizen portal</span></label>
      <label class="pj-choice"><input type="checkbox" [(ngModel)]="f.reviewed" /><span>Reviewed today: next review in a year</span></label>
      @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
      <div class="pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="save()" [disabled]="busy() || uploading()" [attr.aria-busy]="busy()">Save</button>
      </div>
    </div>
  `,
})
export class RtiDisclosureEditComponent implements OnChanges {
  readonly item = input.required<RtiDisclosure>();
  readonly units = input<RtiUnit[]>([]);
  readonly cityWide = input(false);
  readonly saved = output<RtiDisclosure>();
  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly busy = signal(false);
  readonly uploading = signal(false);
  readonly error = signal('');
  f: any = {};

  ngOnChanges(): void {
    const d = this.item();
    this.f = { summary: d.summary || '', documentRef: d.documentRef, link: d.link || '', unitCode: d.unitCode || '', published: d.published !== false, reviewed: false };
    this.error.set('');
  }

  attach(ev: Event): void {
    const input = ev.target as HTMLInputElement;
    const file = input.files?.[0];
    if (!file) return;
    this.uploading.set(true);
    this.grv.upload(file, file.name).subscribe({
      next: (r) => {
        this.f.documentRef = r.ref;
        this.uploading.set(false);
      },
      error: (e) => {
        this.uploading.set(false);
        input.value = '';
        this.error.set(`The file was not added: ${grvErrorText(e)}`);
      },
    });
  }

  save(): void {
    const f = this.f;
    if (!f.summary.trim()) {
      this.error.set('Write what is published before saving.');
      return;
    }
    if (f.link && !/^https?:\/\//.test(f.link.trim())) {
      this.error.set('The link has to start with https://.');
      return;
    }
    const body: any = { summary: f.summary.trim(), documentRef: f.documentRef || null, link: f.link.trim() || null, published: f.published, reviewed: f.reviewed };
    if (this.cityWide()) body.unitCode = f.unitCode || null;
    this.busy.set(true);
    this.error.set('');
    this.grv.patch<RtiDisclosure>(`/rti/disclosures/${this.item().id}`, body).subscribe({
      next: (d) => {
        this.busy.set(false);
        this.saved.emit(d);
      },
      error: (e) => {
        this.busy.set(false);
        this.error.set(`Not saved: ${grvErrorText(e)}`);
      },
    });
  }
}
