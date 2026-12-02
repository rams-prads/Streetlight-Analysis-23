import { Component, input, output } from '@angular/core';
import { IconComponent } from '../components/icon/icon.component';
import { PjTone, TagComponent } from './tag.component';

/** One thing that needs the person: a plain name and either a count or a status tag. */
export interface PjTask {
  id: string;
  label: string;
  count?: number;
  tag?: string;
  tone?: PjTone;
}

/**
 * Task list, "Needs your attention" (spec section 5): one row per task with a plain name, a count or a status tag, and a
 * chevron. Each row opens the list filtered to those items.
 *
 *   <pj-task-list [tasks]="tasks()" (open)="openFiltered($event)" />
 */
@Component({
  selector: 'pj-task-list',
  standalone: true,
  imports: [IconComponent, TagComponent],
  template: `
    <ul class="pj-tasks">
      @for (task of tasks(); track task.id) {
        <li>
          <button type="button" class="pj-task" (click)="open.emit(task)">
            <span class="pj-task-name">{{ task.label }}</span>
            @if (task.count !== undefined && task.count !== null) { <span class="pj-task-count">{{ task.count }}</span> }
            @if (task.tag) { <pj-tag [tone]="task.tone ?? 'neutral'">{{ task.tag }}</pj-tag> }
            <app-icon class="pj-task-chevron" name="ri-arrow-right-s-line" [size]="20"></app-icon>
          </button>
        </li>
      }
    </ul>
  `,
})
export class TaskListComponent {
  readonly tasks = input.required<PjTask[]>();
  readonly open = output<PjTask>();
}
