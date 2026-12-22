import { Component, inject, input, model, output, signal } from '@angular/core';
import { GrvService } from '../../../core/services/grv.service';
import { FieldComponent } from '../../../shared/ui';
import { saveBlob } from '../../property-tax/ptx-utils';
import { compressPhoto, dataUrlToBlob, grvErrorText } from '../grv-utils';

/** Downloads a stored letter or document with the sign-in (a plain link cannot send it). */
export function downloadStored(grv: GrvService, ref: string, name: string, failed: (text: string) => void): void {
  grv.photo(ref).subscribe({ next: (b) => saveBlob(b, `${name}.${ref.split('.').pop()}`), error: () => failed('The document could not be opened.') });
}

/** One scanned letter or document: a PDF, or a photo of the paper, sent as soon as it is chosen. */
@Component({
  selector: 'app-grv-scan-file',
  standalone: true,
  imports: [FieldComponent],
  template: `
    <pj-field [label]="label()" [optional]="optional()" [error]="error() || problem()" [hint]="busy() ? 'Adding the file…' : ref() ? 'Added: ' + name() : 'A PDF, or a photo of the paper, up to 5 MB'">
      <input class="pj-input" type="file" accept="application/pdf,image/*" (change)="attach($event)" />
    </pj-field>`,
})
export class GrvScanFileComponent {
  readonly label = input('Scanned letter');
  readonly optional = input(true);
  /** What the form around it wants to say, for example that it is missing. */
  readonly problem = input('');
  readonly ref = model('');
  readonly working = output<boolean>();
  private grv = inject(GrvService);
  readonly busy = signal(false);
  readonly name = signal('');
  readonly error = signal('');

  private wait(on: boolean): void {
    this.busy.set(on);
    this.working.emit(on);
  }

  async attach(ev: Event): Promise<void> {
    const el = ev.target as HTMLInputElement;
    const file = el.files?.[0];
    if (!file) return;
    this.wait(true);
    this.error.set('');
    this.ref.set('');
    const fail = (text: string) => { this.wait(false); el.value = ''; this.error.set(text); };
    try {
      const image = file.type.startsWith('image/');
      this.grv.upload(image ? dataUrlToBlob(await compressPhoto(file)) : file, image ? 'scan.jpg' : file.name).subscribe({
        next: (r) => { this.name.set(file.name); this.ref.set(r.ref); this.wait(false); },
        error: (e) => fail(`The file was not added: ${grvErrorText(e)}`),
      });
    } catch (e: any) {
      fail(e?.message || 'The file could not be read.');
    }
  }
}
