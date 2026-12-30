import { Component, ElementRef, OnDestroy, inject, input, output, signal, viewChild } from '@angular/core';
import { InvScan } from '../../../core/models/inv.model';
import { InvService } from '../../../core/services/inv.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { refusalText } from '../../../shared/register';
import { linkOf } from '../inv-registers';

/** Where a scanned or typed code leads. */
export function scanLink(x: InvScan): string {
  switch (x.kind) {
    case 'ITEM': return `items/${x.code}`;
    case 'SHELF': return `stock?store=${x.store}&bin=${x.code}`;
    case 'REQUEST': return `requests/${x.code}`;
    case 'SLIP': return linkOf('slip', x.code);
    case 'PURCHASE': case 'ORDER': case 'RECEIPT': return linkOf(x.kind.toLowerCase(), x.code);
    case 'TRANSFER': return linkOf('transfer', x.code);
    default: return `tools/${x.code}`;
  }
}

/**
 * One box for every code in a store (SRS INV-FR-002, 008): a hand scanner types into it, a person can type, and where the browser can read
 * codes itself the camera can be used from here. A phone's own camera opens the same pages.
 */
@Component({
  selector: 'app-inv-scan',
  standalone: true,
  imports: [IconComponent],
  template: `
    <form class="inv-scan" [class.big]="big()" (submit)="$event.preventDefault(); find(box.value)">
      <label [for]="id">Scan or type a code</label>
      <div class="inv-scan-row">
        <input #box class="pj-input" type="text" autocomplete="off" autocapitalize="characters" [id]="id" [placeholder]="holder()" [attr.aria-describedby]="problem() ? id + '-no' : null" [attr.aria-invalid]="!!problem()" (input)="problem.set('')" />
        <button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()">{{ action() }}</button>
        @if (camera) { <button type="button" class="pj-btn pj-btn-secondary" (click)="filming() ? stop() : film()"><app-icon name="ri-qr-scan-2-line" [size]="20"></app-icon> {{ filming() ? 'Stop the camera' : 'Use the camera' }}</button> }
      </div>
      @if (problem()) { <p class="uch-bad" role="alert" [id]="id + '-no'">{{ problem() }}</p> }
      <video #view class="inv-scan-view" [hidden]="!filming()" muted playsinline aria-label="What the camera sees"></video>
    </form>
  `,
})
export class InvScanComponent implements OnDestroy {
  readonly big = input(false);
  readonly holder = input('Item, shelf, request or slip');
  readonly action = input('Open');
  readonly found = output<string>();
  private api = inject(InvService);
  private view = viewChild.required<ElementRef<HTMLVideoElement>>('view');
  private box = viewChild.required<ElementRef<HTMLInputElement>>('box');
  readonly id = `inv-scan-${Math.random().toString(36).slice(2, 8)}`;
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly filming = signal(false);
  readonly camera = typeof window !== 'undefined' && 'BarcodeDetector' in window && !!navigator.mediaDevices?.getUserMedia;
  private stream: MediaStream | null = null;
  private timer: ReturnType<typeof setTimeout> | null = null;

  find(code: string): void {
    if (this.busy()) return;
    if (!code.trim()) { this.problem.set('Scan a label, or type its code'); return; }
    this.busy.set(true);
    this.api.get<InvScan>('/scan', { code: code.trim() }).subscribe({
      next: (x) => { this.busy.set(false); this.stop(); this.box().nativeElement.value = ''; this.found.emit(scanLink(x)); },
      error: (e) => { this.busy.set(false); this.problem.set(refusalText(e)); if (this.filming()) this.look(1500); },
    });
  }

  async film(): Promise<void> {
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } });
      const v = this.view().nativeElement;
      v.srcObject = this.stream;
      this.filming.set(true);
      await v.play();
      this.look(0);
    } catch {
      this.stop();
      this.problem.set('The camera could not be opened. Allow it in the browser, or type the code');
    }
  }

  private look(wait: number): void {
    this.timer = setTimeout(async () => {
      if (!this.filming()) return;
      try {
        const [hit] = await new (window as any).BarcodeDetector({ formats: ['qr_code', 'code_128'] }).detect(this.view().nativeElement);
        if (hit?.rawValue) { this.find(hit.rawValue); return; }
      } catch { /* a frame that cannot be read yet */ }
      this.look(250);
    }, wait);
  }

  stop(): void {
    if (this.timer) clearTimeout(this.timer);
    this.stream?.getTracks().forEach((t) => t.stop());
    this.stream = null;
    this.filming.set(false);
  }

  ngOnDestroy(): void {
    this.stop();
  }
}
