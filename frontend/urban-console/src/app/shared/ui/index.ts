// PUROJAS shared components (docs/PUROJAS_DESIGN_SYSTEM.md section 5). Styles: src/styles/ui.scss. Every state of every
// component is shown on the component page, /design-system.
//
// Native controls are styled by class, not wrapped: buttons (pj-btn + pj-btn-main | -secondary | -tertiary | -danger |
// -danger-fill, plus pj-btn-icon), links (pj-link), fields (pj-input inside pj-field), checkboxes and radios (pj-choice),
// and tables (pj-table-wrap > table.pj-table, with pj-row / pj-row-link, pj-num, pj-cell-sub, pj-col-md, pj-col-lg).

import { ConfirmDialogComponent } from './confirm-dialog.component';
import { FieldComponent } from './field.component';
import { FigureComponent } from './figure.component';
import { FilterBarComponent } from './filter-bar.component';
import { PaginationComponent } from './pagination.component';
import { ProgressComponent } from './progress.component';
import { SidePanelComponent } from './side-panel.component';
import {
  ConfirmationComponent, EmptyStateComponent, ErrorStateComponent, ErrorSummaryComponent, ProgressLineComponent,
  SkeletonComponent, SkeletonRowsComponent, StepHeadComponent,
} from './states.components';
import { SummaryListComponent } from './summary-list.component';
import { TagComponent } from './tag.component';
import { TaskListComponent } from './task-list.component';
import { ToggleComponent } from './toggle.component';

export * from './confirm-dialog.component';
export * from './field.component';
export * from './figure.component';
// the small map is imported on its own (it brings the map library), so it is not in PJ_UI
export * from './mini-map.component';
export * from './filter-bar.component';
export * from './pagination.component';
export * from './progress.component';
export * from './register';
export * from './side-panel.component';
export * from './states.components';
export * from './summary-list.component';
export * from './tag.component';
export * from './task-list.component';
export * from './toast';
export * from './toggle.component';

/** Every shared component, for a component's `imports` (the toast host is placed once, in app.html). */
export const PJ_UI = [
  ConfirmDialogComponent, ConfirmationComponent, EmptyStateComponent, ErrorStateComponent, ErrorSummaryComponent,
  FieldComponent, FigureComponent, FilterBarComponent, PaginationComponent, ProgressComponent, ProgressLineComponent,
  SidePanelComponent, SkeletonComponent, SkeletonRowsComponent, StepHeadComponent, SummaryListComponent, TagComponent,
  TaskListComponent, ToggleComponent,
] as const;
