import { Component, inject, input, model, output, signal } from '@angular/core';
import { InvService } from '../../../core/services/inv.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { compressPhoto, dataUrlToBlob } from '../../../shared/device/device';
import { refusalText } from '../../../shared/register';

export interface InvPaper { ref: string; name: string }

/** Photos and papers to go with what is being recorded: taken with a phone's camera or chosen, and sent at once. */
@Component({
  selector: 'app-inv-papers',
  standalone: true,
  imports: [IconComponent],
  template: `
    <div class="inv-papers">
      <label class="pj-btn pj-btn-secondary inv-file"><app-icon name="ri-camera-line" [size]="18"></app-icon> {{ busy() ? 'Adding…' : label() }}<input type="file" accept="image/*,application/pdf" [disabled]="busy() || papers().length >= most()" (change)="add($any($event.target))" /></label>
      @for (p of papers(); track p.ref) { <button type="button" class="inv-chip" [attr.aria-label]="'Take off ' + p.name" (click)="off(p.ref)">{{ p.name }} <app-icon name="ri-close-line" [size]="16"></app-icon></button> }
      @if (problem()) { <p class="uch-bad" role="alert">{{ problem() }}</p> }
    </div>
  `,
})
export class InvPapersComponent {
  readonly label = input('Add a photo or paper');
  readonly most = input(5);
  readonly papers = model<InvPaper[]>([]);
  /** True while a file is on its way, so that nothing is saved without it. */
  readonly waiting = output<boolean>();
  private api = inject(InvService);
  readonly busy = signal(false);
  readonly problem = signal('');

  async add(el: HTMLInputElement): Promise<void> {
    const file = el.files?.[0];
    if (!file || this.busy()) return;
    const over = (text = '') => { this.busy.set(false); this.waiting.emit(false); this.problem.set(text); el.value = ''; };
    this.problem.set('');
    this.busy.set(true);
    this.waiting.emit(true);
    try {
      const photo = file.type.startsWith('image/'), blob = photo ? dataUrlToBlob(await compressPhoto(file)) : file;
      this.api.upload(blob, photo ? `${file.name.replace(/\.\w+$/, '')}.jpg` : file.name).subscribe({
        next: (r) => { this.papers.update((all) => [...all, { ref: r.ref, name: file.name }]); over(); }, error: (e) => over(`Not added: ${refusalText(e)}`),
      });
    } catch {
      over('Not added: the photo could not be read');
    }
  }

  off(ref: string): void {
    this.papers.update((all) => all.filter((p) => p.ref !== ref));
  }
}
