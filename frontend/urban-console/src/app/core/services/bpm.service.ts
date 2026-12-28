import { Injectable, inject, signal } from '@angular/core';
import { HttpClient, HttpHeaders, HttpParams } from '@angular/common/http';
import { Observable, defer } from 'rxjs';
import { finalize } from 'rxjs/operators';
import { KeycloakAuthService } from './keycloak.service';
import { environment } from '../../../environments/environment';
import { RegisterApi } from '../../shared/register/ask';

/** What the steps of one application need: the usual calls, and having a building plan measured. */
export interface BpmStepApi extends RegisterApi { drawing<T = any>(file: File, unit?: string): Observable<T> }

/**
 * Building Permissions (BPM) API client, built like the Fire NOC one: every call carries the bearer token, X-Tenant-ID and X-Sub-Tenant-ID,
 * and skips the platform's full-screen loader; the Building Permissions shell shows its own slim progress bar from `pending`.
 */
@Injectable({ providedIn: 'root' })
export class BpmService {
  private http = inject(HttpClient);
  private authService = inject(KeycloakAuthService);
  readonly baseUrl = `${environment.apiUrl}/bpm`;
  readonly pending = signal(0);

  private track<T>(request: Observable<T>): Observable<T> {
    return defer(() => {
      this.pending.update((n) => n + 1);
      return request.pipe(finalize(() => this.pending.update((n) => Math.max(0, n - 1))));
    });
  }

  private headers(json = true): HttpHeaders {
    const city = this.authService.getSubTenantId() || sessionStorage.getItem('urban_sub_tenant') || '';
    return new HttpHeaders({
      Authorization: `Bearer ${this.authService.getToken()}`,
      'X-Tenant-ID': city || this.authService.getTenantId(),
      'X-Sub-Tenant-ID': city,
      'X-Silent-Request': 'true',
      ...(json ? { 'Content-Type': 'application/json' } : {}),
    });
  }

  get<T = any>(path: string, query: { [key: string]: any } = {}): Observable<T> {
    let p = new HttpParams();
    Object.keys(query).forEach((k) => {
      const v = query[k];
      if (v !== undefined && v !== null && v !== '') p = p.set(k, String(v));
    });
    return this.track(this.http.get<T>(`${this.baseUrl}${path}`, { headers: this.headers(), params: p }));
  }

  post<T = any>(path: string, body: any = {}): Observable<T> {
    return this.track(this.http.post<T>(`${this.baseUrl}${path}`, body, { headers: this.headers() }));
  }

  put<T = any>(path: string, body: any): Observable<T> {
    return this.track(this.http.put<T>(`${this.baseUrl}${path}`, body, { headers: this.headers() }));
  }

  /** Puts a photo or a PDF on one application, or on what a path names (`/rain/…`); what comes back names it. */
  upload(blob: Blob, name: string, to = ''): Observable<{ ref: string }> {
    const form = new FormData();
    form.append('file', blob, name);
    return this.track(this.http.post<{ ref: string }>(`${this.baseUrl}${to.startsWith('/') ? to : '/applications/' + encodeURIComponent(to)}/files`, form, { headers: this.headers(false) }));
  }

  /** Has a building plan measured. `unit` is only needed where the file does not say what it is drawn in. */
  drawing<T = any>(file: File, unit = ''): Observable<T> {
    const form = new FormData();
    form.append('file', file, file.name);
    if (unit) form.append('unit', unit);
    return this.track(this.http.post<T>(`${this.baseUrl}/drawings`, form, { headers: this.headers(false) }));
  }

  /** `sample`, or the file of one drawing. */
  drawingFile(path: string): Observable<Blob> {
    return this.track(this.http.get(`${this.baseUrl}/drawings/${path}`, { headers: this.headers(false), responseType: 'blob' }));
  }

  file(ref: string): Observable<Blob> {
    return this.track(this.http.get(`${this.baseUrl}/files/${encodeURIComponent(ref)}`, { headers: this.headers(false), responseType: 'blob' }));
  }

  /** The same client for the forms of one application, so what is attached lands on that application. */
  at(appNo: string): BpmStepApi {
    return {
      get: (path, query) => this.get(path, query), post: (path, body) => this.post(path, body), put: (path, body) => this.put(path, body),
      upload: (blob, name, to) => this.upload(blob, name, to || appNo), drawing: (file, unit) => this.drawing(file, unit),
    };
  }
}
