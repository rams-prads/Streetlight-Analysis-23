import { Component, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RtiDocument, RtiInput } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { FieldComponent } from '../../../shared/ui';
import { grvErrorText } from '../grv-utils';

/** A department's answer to a PIO's question (GRV-FR-022): in words, with documents, or that it does not hold the information. */
@Component({
  selector: 'app-rti-input-answer',
  standalone: true,
  imports: [FormsModule, FieldComponent],
  template: `
    <div class="grv-form">
      <fieldset class="pj-choices">
        <legend>Your answer</legend>
        <label class="pj-choice"><input type="radio" name="rti-held" [value]="true" [(ngModel)]="held" /><span>We hold it: here it is</span></label>
        <label class="pj-choice"><input type="radio" name="rti-held" [value]="false" [(ngModel)]="held" /><span>We do not hold it</span></label>
      </fieldset>
      <pj-field [label]="held ? 'The information' : 'Who may hold it, if you know'" [hint]="held ? 'The PIO reads it and decides what goes to the applicant' : ''">
        <textarea class="pj-input" rows="4" maxlength="5000" [(ngModel)]="answer"></textarea></pj-field>
      @if (held) {
        <pj-field label="Documents" [optional]="true" [hint]="uploading() ? 'Adding the file…' : 'PDF or photos, 5 MB each'">
          <input class="pj-input" type="file" accept="application/pdf,image/*" (change)="attach($event)" /></pj-field>
        @if (documents().length) {
          <ul class="rti-docs">@for (d of documents(); track d.ref) { <li>{{ d.name }} <button type="button" class="pj-link" (click)="remove(d)">Remove</button></li> }</ul>
        }
      }
      @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
      <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="save()" [disabled]="busy() || uploading()" [attr.aria-busy]="busy()">Send to the PIO</button></div>
    </div>`,
})
export class RtiInputAnswerComponent {
  readonly question = input.required<RtiInput>();
  readonly saved = output<RtiInput>();
  private grv = inject(GrvService);
  readonly busy = signal(false);
  readonly uploading = signal(false);
  readonly error = signal('');
  readonly documents = signal<RtiDocument[]>([]);
  held = true;
  answer = '';

  attach(ev: Event): void {
    const el = ev.target as HTMLInputElement;
    const file = el.files?.[0];
    if (!file) return;
    this.uploading.set(true);
    this.error.set('');
    this.grv.upload(file, file.name).subscribe({
      next: (r) => { this.uploading.set(false); el.value = ''; this.documents.update((l) => [...l, { ref: r.ref, name: file.name.slice(0, 150) }]); },
      error: (e) => { this.uploading.set(false); el.value = ''; this.error.set(`The file was not added: ${grvErrorText(e)}`); },
    });
  }

  remove(d: RtiDocument): void {
    this.documents.update((l) => l.filter((x) => x !== d));
  }

  save(): void {
    if (this.answer.trim().length < 3) {
      this.error.set(this.held ? 'Write the information, or say what the documents are.' : 'Say who may hold it, or that you do not know.');
      return;
    }
    this.busy.set(true);
    this.error.set('');
    this.grv.post<RtiInput>(`/rti/inputs/${this.question().id}/answer`, { held: this.held, answer: this.answer.trim(), documents: this.held ? this.documents() : [] }).subscribe({
      next: (i) => { this.busy.set(false); this.saved.emit(i); },
      error: (e) => { this.busy.set(false); this.error.set(`Not sent: ${grvErrorText(e)}`); },
    });
  }
}
