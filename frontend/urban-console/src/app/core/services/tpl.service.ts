import { Injectable, inject, signal } from '@angular/core';
import { HttpClient, HttpHeaders, HttpParams } from '@angular/common/http';
import { Observable, defer } from 'rxjs';
import { finalize, map } from 'rxjs/operators';
import { environment } from '../../../environments/environment';
import { TplOptions } from '../models/tpl.model';
import { KeycloakAuthService } from './keycloak.service';

/**
 * Module 13 (TPL) API client. Every call carries the bearer token, X-Tenant-ID and X-Sub-Tenant-ID. As in Property Tax and Water, calls
 * skip the platform's full-screen loader; the module's shell shows its own slim progress bar, from `pending`.
 */
@Injectable({ providedIn: 'root' })
export class TplService {
  private http = inject(HttpClient);
  private auth = inject(KeycloakAuthService);
  protected readonly base: string = `${environment.apiUrl}/tpl`;
  /** Requests still running. */
  readonly pending = signal(0);

  private track<T>(request: Observable<T>): Observable<T> {
    return defer(() => {
      this.pending.update((n) => n + 1);
      return request.pipe(finalize(() => this.pending.update((n) => Math.max(0, n - 1))));
    });
  }

  protected headers(json = true): HttpHeaders {
    // these records belong to the city (ULB), so the city is the data tenant whenever one is chosen
    const city = this.auth.getSubTenantId() || sessionStorage.getItem('urban_sub_tenant') || '';
    const h = new HttpHeaders({ Authorization: `Bearer ${this.auth.getToken()}`, 'X-Tenant-ID': city || this.auth.getTenantId(), 'X-Sub-Tenant-ID': city, 'X-Silent-Request': 'true' });
    return json ? h.set('Content-Type', 'application/json') : h;
  }

  protected params(values: Record<string, any> = {}): HttpParams {
    return Object.entries(values).reduce((p, [k, v]) => (v === undefined || v === null || v === '' ? p : p.set(k, String(v))), new HttpParams());
  }

  get<T = any>(path: string, query: Record<string, any> = {}): Observable<T> {
    return this.track(this.http.get<T>(`${this.base}${path}`, { headers: this.headers(), params: this.params(query) }));
  }

  post<T = any>(path: string, body: any = {}): Observable<T> {
    return this.track(this.http.post<T>(`${this.base}${path}`, body, { headers: this.headers(), params: this.params() }));
  }

  put<T = any>(path: string, body: any): Observable<T> {
    return this.track(this.http.put<T>(`${this.base}${path}`, body, { headers: this.headers() }));
  }

  delete<T = any>(path: string): Observable<T> {
    return this.track(this.http.delete<T>(`${this.base}${path}`, { headers: this.headers() }));
  }

  upload(blob: Blob, name: string): Observable<{ ref: string }> {
    const form = new FormData();
    form.append('file', blob, name);
    return this.track(this.http.post<{ ref: string }>(`${this.base}/uploads`, form, { headers: this.headers(false) }));
  }

  file(ref: string): Observable<Blob> {
    return this.track(this.http.get(`${this.base}/files/${encodeURIComponent(ref)}`, { headers: this.headers(false), params: this.params(), responseType: 'blob' }));
  }

  options(): Observable<TplOptions> {
    return this.get<TplOptions>('/options');
  }

  /** One list in short, for a form's choices. */
  choices<T = any>(path: string, query: Record<string, any>, text: (x: T) => { value: string; text: string }): Observable<{ value: string; text: string }[]> {
    return this.get<{ items: T[] }>(path, { limit: 100, ...query }).pipe(map((p) => p.items.map(text)));
  }
}
