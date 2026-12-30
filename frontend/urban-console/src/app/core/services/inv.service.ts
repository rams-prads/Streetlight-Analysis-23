import { Injectable } from '@angular/core';
import { environment } from '../../../environments/environment';
import { TplService } from './tpl.service';

/** Module 17 (INV) API client: the same calls as Town Planning's, to the stores. */
@Injectable({ providedIn: 'root' })
export class InvService extends TplService {
  protected override readonly base: string = `${environment.apiUrl}/inv`;
}
