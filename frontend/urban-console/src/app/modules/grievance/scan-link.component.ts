import { Component, OnInit, inject } from '@angular/core';
import { ActivatedRoute, Router } from '@angular/router';
import { KeycloakAuthService } from '../../core/services/keycloak.service';
import { rememberScan } from './scan-utils';

/**
 * Where a label's QR code lands (SRS GRV-FR-007). It only keeps the code and goes on to Grievances: a signed-in person reaches the
 * report form at once, anyone else signs in first and then does. Nothing about the thing is shown here.
 */
@Component({ selector: 'app-grv-scan-link', standalone: true, template: `<p class="pj-sr-only" role="status">Opening the report form…</p>` })
export class GrvScanLinkComponent implements OnInit {
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  private auth = inject(KeycloakAuthService);

  ngOnInit(): void {
    rememberScan(this.route.snapshot.paramMap.get('code') || '');
    this.auth.rememberModule('GRV');
    this.router.navigate(['/modules/grv'], { replaceUrl: true });
  }
}
