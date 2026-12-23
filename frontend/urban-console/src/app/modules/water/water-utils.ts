import { HttpErrorResponse } from '@angular/common/http';
import { OfflineReading } from '../../core/models/water.model';
import { computed, signal } from '@angular/core';
import { Pager } from '../property-tax/ptx-utils';

/** Unique key for idempotent requests (a payment is never recorded twice - WB-NF-32). */
export function newKey(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) {
    return crypto.randomUUID();
  }
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

/** Plain-words error message: what went wrong and what to do next (WB-NF-42). */
export function errorText(err: unknown): string {
  const e = err as HttpErrorResponse;
  if (e && e.status === 0) {
    return 'Cannot reach the water billing server. Check the connection and try again.';
  }
  const detail = e?.error?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d: any) => `${(d.loc || []).filter((p: any) => p !== 'body').join(' › ')}: ${d.msg}`)
      .join('; ');
  }
  if (e?.status === 403) return 'Your role does not allow this action.';
  return e?.message || 'Something went wrong. Please try again.';
}

export function todayIso(): string {
  return isoDay(new Date());
}

export function yesterdayIso(): string {
  const d = new Date();
  d.setDate(d.getDate() - 1);
  return isoDay(d);
}

function isoDay(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

/**
 * Dates are shown as DD-MM-YYYY (SRS 3.4). Timestamps come from the server in UTC and are shown in the
 * viewer's local time (IST for GWMC users); plain dates are shown as they are.
 */
export function dmy(value?: string | null): string {
  if (!value) return '-';
  const text = String(value);
  const pad = (n: number) => String(n).padStart(2, '0');
  if (text.includes('T')) {
    const when = new Date(/([zZ]|[+-]\d\d:\d\d)$/.test(text) ? text : `${text}Z`);
    if (!isNaN(when.getTime())) {
      return `${pad(when.getDate())}-${pad(when.getMonth() + 1)}-${when.getFullYear()} ${pad(when.getHours())}:${pad(when.getMinutes())}`;
    }
  }
  const [y, m, d] = text.split('-');
  if (!y || !m || !d) return text;
  return `${d.slice(0, 2)}-${m}-${y}`;
}

export interface CsvColumn {
  key: string;
  label: string;
}

/** Excel-ready CSV (UTF-8 with BOM so Telugu and ₹ open correctly) (WB-66). */
export function downloadCsv(fileName: string, rows: any[], columns: CsvColumn[]): void {
  const esc = (v: any) => {
    if (v === null || v === undefined) return '';
    const s = typeof v === 'object' ? JSON.stringify(v) : String(v);
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const lines = [columns.map((c) => esc(c.label)).join(',')];
  rows.forEach((r) => lines.push(columns.map((c) => esc(r[c.key])).join(',')));
  const blob = new Blob(['﻿' + lines.join('\r\n')], { type: 'text/csv;charset=utf-8' });
  saveBlob(blob, fileName.endsWith('.csv') ? fileName : `${fileName}.csv`);
}

export function saveBlob(blob: Blob, fileName: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = fileName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Prints only the element marked .wtr-print-area (browser "Save as PDF" gives the PDF export). */
export function printArea(): void {
  document.body.classList.add('wtr-printing');
  const done = () => {
    document.body.classList.remove('wtr-printing');
    window.removeEventListener('afterprint', done);
  };
  window.addEventListener('afterprint', done);
  setTimeout(() => window.print(), 50);
}

export { compressPhoto, currentPosition, dataUrlToBlob } from '../../shared/device/device';

/**
 * Offline store for field readings and photos (WB-13, WB-NF-33). Records stay on the device in IndexedDB
 * until the server confirms them; a record is deleted only after a successful sync.
 */
export class FieldQueue {
  private static DB = 'urban-water-field';
  private static STORE = 'readings';

  private static open(): Promise<IDBDatabase> {
    return new Promise((resolve, reject) => {
      const req = indexedDB.open(FieldQueue.DB, 1);
      req.onupgradeneeded = () => req.result.createObjectStore(FieldQueue.STORE, { keyPath: 'clientRef' });
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
  }

  private static async run<T>(mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest): Promise<T> {
    const db = await FieldQueue.open();
    return new Promise<T>((resolve, reject) => {
      const tx = db.transaction(FieldQueue.STORE, mode);
      const req = fn(tx.objectStore(FieldQueue.STORE));
      tx.oncomplete = () => {
        db.close();
        resolve(req.result as T);
      };
      tx.onerror = () => {
        db.close();
        reject(tx.error);
      };
    });
  }

  static all(): Promise<OfflineReading[]> {
    return FieldQueue.run<OfflineReading[]>('readonly', (s) => s.getAll());
  }

  static put(item: OfflineReading): Promise<unknown> {
    return FieldQueue.run('readwrite', (s) => s.put(item));
  }

  static remove(clientRef: string): Promise<unknown> {
    return FieldQueue.run('readwrite', (s) => s.delete(clientRef));
  }
}

/**
 * Pages a list the screen already holds (the Water API returns plain lists), with the same standard bar as Property Tax:
 * rows per page [5, 10, 20, 50], previous / next, "Showing X to Y of Z entries". Call `load()` whenever the full list changes.
 */
export class ClientPager<T = any> extends Pager {
  private all = signal<T[]>([]);
  /** The rows of the page on screen. */
  rows = computed(() => this.all().slice(this.skip(), this.skip() + this.size()));

  load(all: T[]): void {
    this.all.set(all);
    this.total.set(all.length);
    if (this.page() > this.pages()) this.page.set(this.pages());
  }

  /** A new search starts again from the first page. */
  restart(all: T[]): void {
    this.page.set(1);
    this.load(all);
  }
}
