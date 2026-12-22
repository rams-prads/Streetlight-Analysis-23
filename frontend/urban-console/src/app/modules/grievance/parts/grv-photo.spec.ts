import { Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';
import { describe, expect, it, vi } from 'vitest';
import { GrvService } from '../../../core/services/grv.service';
import { GrvPhotoComponent } from './grv-photo.component';

@Component({ standalone: true, imports: [GrvPhotoComponent], template: `<app-grv-photo [ref]="ref()" alt="The work done" />` })
class Host {
  readonly ref = signal('a.png');
}

describe('GrvPhotoComponent', () => {
  it('fetches each photo once and shows it', async () => {
    const make = vi.fn(() => 'blob:copy');
    const drop = vi.fn();
    URL.createObjectURL = make;
    URL.revokeObjectURL = drop;
    const photo = vi.fn(() => of(new Blob(['x'])));
    TestBed.configureTestingModule({ providers: [{ provide: GrvService, useValue: { photo } }] });
    const f = TestBed.createComponent(Host);
    f.detectChanges();
    await f.whenStable();
    f.detectChanges();
    expect(photo).toHaveBeenCalledTimes(1);
    expect(f.nativeElement.querySelector('img')?.getAttribute('alt')).toBe('The work done');

    f.componentInstance.ref.set('b.png');
    f.detectChanges();
    await f.whenStable();
    expect(photo).toHaveBeenCalledTimes(2);
    expect(photo).toHaveBeenLastCalledWith('b.png');
    expect(drop).toHaveBeenCalledTimes(1); // the first copy is let go

    f.destroy();
    expect(drop).toHaveBeenCalledTimes(2);
  });
});
