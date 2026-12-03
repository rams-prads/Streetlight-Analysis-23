import { Injectable, inject, signal } from '@angular/core';
import { HttpClient, HttpHeaders, HttpParams } from '@angular/common/http';
import { Observable, defer } from 'rxjs';
import { finalize } from 'rxjs/operators';
import { KeycloakAuthService } from './keycloak.service';
import { environment } from '../../../environments/environment';
import { GrvAccess } from '../models/grv.model';

/**
 * Module 3 (GRV) API client, built like the Water one: every call carries the bearer token, X-Tenant-ID (the city) and
 * X-Sub-Tenant-ID, and skips the platform's full-screen loader (X-Silent-Request); the Grievance shell shows its own slim
 * progress bar from `pending`.
 */
@Injectable({ providedIn: 'root' })
export class GrvService {
  private http = inject(HttpClient);
  private authService = inject(KeycloakAuthService);
  private baseUrl = `${environment.apiUrl}/grv`;
  /** Requests still running; the shell shows a progress bar while any is. */
  readonly pending = signal(0);

  private track<T>(request: Observable<T>): Observable<T> {
    return defer(() => {
      this.pending.update((n) => n + 1);
      return request.pipe(finalize(() => this.pending.update((n) => Math.max(0, n - 1))));
    });
  }

  private headers(json = true): HttpHeaders {
    // complaints belong to the city (ULB), so the city is the data tenant whenever one is chosen
    const city = this.authService.getSubTenantId() || sessionStorage.getItem('urban_sub_tenant') || '';
    let h = new HttpHeaders({
      Authorization: `Bearer ${this.authService.getToken()}`,
      'X-Tenant-ID': city || this.authService.getTenantId(),
      'X-Sub-Tenant-ID': city,
      'X-Silent-Request': 'true',
    });
    if (json) h = h.set('Content-Type', 'application/json');
    return h;
  }

  private params(values: { [key: string]: any } = {}): HttpParams {
    let p = new HttpParams();
    Object.keys(values).forEach((k) => {
      const v = values[k];
      if (v !== undefined && v !== null && v !== '') p = p.set(k, String(v));
    });
    return p;
  }

  get<T = any>(path: string, query: { [key: string]: any } = {}): Observable<T> {
    return this.track(this.http.get<T>(`${this.baseUrl}${path}`, { headers: this.headers(), params: this.params(query) }));
  }

  post<T = any>(path: string, body: any = {}): Observable<T> {
    return this.track(this.http.post<T>(`${this.baseUrl}${path}`, body, { headers: this.headers() }));
  }

  patch<T = any>(path: string, body: any): Observable<T> {
    return this.track(this.http.patch<T>(`${this.baseUrl}${path}`, body, { headers: this.headers() }));
  }

  put<T = any>(path: string, body: any): Observable<T> {
    return this.track(this.http.put<T>(`${this.baseUrl}${path}`, body, { headers: this.headers() }));
  }

  me(): Observable<GrvAccess> {
    return this.get<GrvAccess>('/me');
  }

  /** A photo of the problem or of the work done, to separate storage. Returns the stored reference. */
  upload(file: Blob, fileName: string): Observable<{ ref: string }> {
    const form = new FormData();
    form.append('file', file, fileName);
    return this.track(this.http.post<{ ref: string }>(`${this.baseUrl}/uploads`, form, { headers: this.headers(false) }));
  }

  /** A stored photo, fetched with the sign-in (an <img src> cannot send it). */
  photo(ref: string): Observable<Blob> {
    return this.http.get(`${this.baseUrl}/uploads/${encodeURIComponent(ref)}`, { headers: this.headers(false), responseType: 'blob' });
  }
}
