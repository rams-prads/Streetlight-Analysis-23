import { Injectable, inject, signal } from '@angular/core';
import { HttpClient, HttpHeaders, HttpParams } from '@angular/common/http';
import { Observable, defer, throwError } from 'rxjs';
import { finalize } from 'rxjs/operators';
import { KeycloakAuthService } from './keycloak.service';
import { environment } from '../../../environments/environment';

/**
 * Fire NOC (FNC) API client, built like the Grievance one: every call carries the bearer token, X-Tenant-ID and X-Sub-Tenant-ID,
 * and skips the platform's full-screen loader; the Fire NOC shell shows its own slim progress bar from `pending`.
 */
@Injectable({ providedIn: 'root' })
export class FncService {
  private http = inject(HttpClient);
  private authService = inject(KeycloakAuthService);
  readonly baseUrl = `${environment.apiUrl}/fnc`;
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

  /** Nothing is attached to a Fire NOC here yet. */
  upload(): Observable<{ ref: string }> {
    return throwError(() => new Error('Files cannot be attached here.'));
  }
}
