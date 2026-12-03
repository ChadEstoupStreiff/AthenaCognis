import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import type { NotificationCondition, NotificationRoute } from '@domain/contracts';
import { ButtonModule } from 'primeng/button';
import { DialogModule } from 'primeng/dialog';
import { ChipModule } from 'primeng/chip';
import { InputTextModule } from 'primeng/inputtext';
import { MultiSelectModule } from 'primeng/multiselect';
import { SelectModule } from 'primeng/select';
import { SelectButtonModule } from 'primeng/selectbutton';
import { TextareaModule } from 'primeng/textarea';
import { ToggleSwitchModule } from 'primeng/toggleswitch';
import { NotifyService } from '../../../core/notify/notify.service';
import { SettingsStore } from '../../../core/settings/settings.store';
import { NotificationCatalogStore } from '../notification-catalog.store';
import { selectionLabel } from '../notification-events';
import {
  newId,
  NOTIFICATION_ENDPOINTS_KEY,
  NOTIFICATION_ROUTES_KEY,
  OPERATORS,
  parseEndpoints,
  parseRoutes,
  PRIORITIES,
  routeError,
  upsertById,
} from '../notifications';
import { NotificationEventPickerComponent } from './notification-event-picker.component';

const MATCH_MODES: { readonly value: NotificationRoute['match']; readonly label: string }[] = [
  { value: 'all', label: 'All conditions' },
  { value: 'any', label: 'Any condition' },
];

const EMPTY_CONDITION: NotificationCondition = { field: '', operator: 'contains', value: '' };

/** Routes: which events go to which endpoints, filtered by conditions, with what text. */
@Component({
  selector: 'ac-notification-routes',
  imports: [
    FormsModule,
    ButtonModule,
    ChipModule,
    DialogModule,
    InputTextModule,
    NotificationEventPickerComponent,
    MultiSelectModule,
    SelectModule,
    SelectButtonModule,
    TextareaModule,
    ToggleSwitchModule,
  ],
  template: `
    @for (route of routes(); track route.id) {
      <div class="row">
        <div class="label">
          <strong>{{ route.name }}</strong
          ><small class="ac-muted">{{ summary(route) }}</small>
        </div>
        <div class="inline">
          <p-toggleswitch
            [ngModel]="route.enabled"
            (ngModelChange)="toggle(route, $event)"
            [ariaLabel]="'Enable ' + route.name"
          />
          <p-button
            label="Edit"
            size="small"
            severity="secondary"
            [outlined]="true"
            (onClick)="edit(route)"
          />
          <p-button
            [label]="removingId() === route.id ? 'Confirm delete' : 'Delete'"
            size="small"
            severity="danger"
            [outlined]="true"
            (onClick)="remove(route.id)"
          />
        </div>
      </div>
    }
    <div class="row">
      <p-button
        label="Add route"
        icon="pi pi-plus"
        size="small"
        severity="secondary"
        [outlined]="true"
        [disabled]="!settings.snapshot.hasValue() || endpoints().length === 0"
        (onClick)="add()"
      />
      @if (endpoints().length === 0) {
        <small class="ac-muted">Add an endpoint first.</small>
      }
    </div>
    <p-dialog
      [header]="isNew() ? 'New route' : 'Edit route'"
      [modal]="true"
      [visible]="draft() !== null"
      (visibleChange)="$event || close()"
      [style]="{ width: 'min(720px, 96vw)' }"
    >
      @if (draft(); as form) {
        <form class="dialog-form" (ngSubmit)="submit()">
          <div class="field">
            <label for="route-name">Name</label>
            <input
              pInputText
              id="route-name"
              name="name"
              placeholder="e.g. Mail from my boss to my phone"
              [ngModel]="form.name"
              (ngModelChange)="change({ name: $event })"
            />
          </div>
          <div class="field">
            <span class="title">Events <small class="ac-muted">When these happen</small></span>
            <div class="inline">
              <p-button
                [label]="form.events.length === 0 ? 'Choose events' : 'Change events'"
                icon="pi pi-th-large"
                size="small"
                severity="secondary"
                [outlined]="true"
                (onClick)="pickerOpen.set(true)"
              />
              @for (item of form.events; track item) {
                <p-chip [label]="eventLabel(item)" />
              } @empty {
                <small class="ac-muted">No event yet: the route sends nothing.</small>
              }
            </div>
          </div>
          <ac-notification-event-picker
            [(visible)]="pickerOpen"
            [selection]="form.events"
            (selectionChange)="change({ events: [...$event] })"
          />
          <div class="field">
            <span class="title"
              >Conditions <small class="ac-muted">Only events whose fields match</small></span
            >
            @for (condition of form.conditions; track $index) {
              <div class="inline grow">
                <p-select
                  [name]="'field' + $index"
                  [options]="fields()"
                  [editable]="true"
                  placeholder="Field"
                  [ngModel]="condition.field"
                  (ngModelChange)="setCondition($index, { field: $event ?? '' })"
                  appendTo="body"
                  ariaLabel="Condition field"
                />
                <p-select
                  [name]="'operator' + $index"
                  [options]="operators"
                  optionLabel="label"
                  optionValue="value"
                  [ngModel]="condition.operator"
                  (ngModelChange)="setCondition($index, { operator: $event })"
                  appendTo="body"
                  ariaLabel="Condition operator"
                />
                <input
                  pInputText
                  class="grow"
                  [name]="'value' + $index"
                  placeholder="Value"
                  [ngModel]="condition.value"
                  (ngModelChange)="setCondition($index, { value: $event })"
                  aria-label="Condition value"
                />
                <p-button
                  icon="pi pi-times"
                  size="small"
                  severity="secondary"
                  [text]="true"
                  (onClick)="removeCondition($index)"
                  ariaLabel="Remove condition"
                />
              </div>
            }
            <div class="inline">
              <p-button
                label="Add condition"
                icon="pi pi-filter"
                size="small"
                severity="secondary"
                [outlined]="true"
                (onClick)="addCondition()"
              />
              @if (form.conditions.length > 1) {
                <p-selectbutton
                  name="match"
                  [options]="matchModes"
                  optionLabel="label"
                  optionValue="value"
                  [allowEmpty]="false"
                  [ngModel]="form.match"
                  (ngModelChange)="change({ match: $event })"
                  size="small"
                  ariaLabel="Condition match mode"
                />
              }
            </div>
          </div>
          <div class="field">
            <label for="route-endpoints"
              >Endpoints <small class="ac-muted">Where to send</small></label
            >
            <p-multiselect
              inputId="route-endpoints"
              name="endpoints"
              [options]="endpoints()"
              optionLabel="name"
              optionValue="id"
              placeholder="Send to these endpoints"
              [ngModel]="form.endpoints"
              (ngModelChange)="change({ endpoints: $event })"
              display="chip"
              appendTo="body"
            />
          </div>
          <div class="field">
            <span class="title">Priority</span>
            <p-selectbutton
              name="priority"
              [options]="priorities"
              optionLabel="label"
              optionValue="value"
              [allowEmpty]="false"
              [ngModel]="form.priority"
              (ngModelChange)="change({ priority: $event })"
              size="small"
              ariaLabel="Route priority"
            />
          </div>
          <div class="field">
            <label for="route-title"
              >Title <small class="ac-muted">Empty = event default</small></label
            >
            <input
              pInputText
              id="route-title"
              name="title"
              [placeholder]="defaults()?.title ?? 'Event default'"
              [ngModel]="form.title"
              (ngModelChange)="change({ title: $event })"
            />
          </div>
          <div class="field">
            <label for="route-message"
              >Message <small class="ac-muted">Empty = event default</small></label
            >
            <textarea
              pTextarea
              id="route-message"
              name="message"
              [rows]="3"
              [autoResize]="true"
              [placeholder]="defaults()?.message ?? 'Event default'"
              [ngModel]="form.message"
              (ngModelChange)="change({ message: $event })"
            ></textarea>
            <small class="ac-muted">Placeholders: {{ placeholders() }}</small>
          </div>
          @if (problem(); as message) {
            <small class="ac-muted">{{ message }}</small>
          }
        </form>
      }
      <ng-template #footer>
        <p-button label="Cancel" size="small" severity="secondary" (onClick)="close()" />
        <p-button label="Save" size="small" [disabled]="problem() !== null" (onClick)="submit()" />
      </ng-template>
    </p-dialog>
  `,
  styleUrl: './section.scss',
  host: { style: 'display: block' },
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class NotificationRoutesComponent {
  protected readonly settings = inject(SettingsStore);
  private readonly catalog = inject(NotificationCatalogStore);
  private readonly notify = inject(NotifyService);
  protected readonly operators = OPERATORS;
  protected readonly priorities = PRIORITIES;
  protected readonly matchModes = MATCH_MODES;

  protected readonly routes = computed(() =>
    parseRoutes(this.settings.values()[NOTIFICATION_ROUTES_KEY]),
  );
  protected readonly endpoints = computed(() =>
    parseEndpoints(this.settings.values()[NOTIFICATION_ENDPOINTS_KEY]),
  );
  /** Every event, then one entry per group (`mail.*`), then each event. */
  protected readonly pickerOpen = signal(false);
  protected readonly draft = signal<NotificationRoute | null>(null);
  protected readonly problem = computed(() => {
    const draft = this.draft();
    return draft === null ? null : routeError(draft);
  });
  protected readonly fields = computed(() => this.catalog.fieldsOf(this.draft()?.events ?? []));
  protected readonly placeholders = computed(() =>
    this.fields()
      .map((field) => `{${field}}`)
      .join(' '),
  );
  /** Default texts when the route listens to exactly one event. */
  protected readonly defaults = computed(() => {
    const events = this.draft()?.events ?? [];
    const event =
      events.length === 1 ? this.catalog.events().find((e) => e.key === events[0]) : undefined;
    return event === undefined
      ? null
      : { title: event.default_title, message: event.default_message };
  });
  /** True while the form holds a route not saved yet. */
  protected readonly isNew = computed(() => {
    const draft = this.draft();
    return draft !== null && !this.routes().some((route) => route.id === draft.id);
  });
  protected readonly removingId = signal<string | null>(null);

  /**
   * Label of a picked event or wildcard.
   *
   * @param item - Key, `group.*` or `*`.
   * @returns Label.
   */
  protected eventLabel(item: string): string {
    return selectionLabel(item, this.catalog.events());
  }

  /**
   * One-line description of a route.
   *
   * @param route - Route.
   * @returns Events → endpoints.
   */
  protected summary(route: NotificationRoute): string {
    const names = new Map(this.endpoints().map((endpoint) => [endpoint.id, endpoint.name]));
    const targets = route.endpoints.map((id) => names.get(id) ?? '?').join(', ');
    const filters =
      route.conditions.length === 0 ? '' : ` · ${route.conditions.length} condition(s)`;
    const events = route.events.map((item) => this.eventLabel(item)).join(', ');
    return `${events}${filters} → ${targets || 'no endpoint'}`;
  }

  /** Open an empty form. */
  protected add(): void {
    const endpoints = this.endpoints();
    this.draft.set({
      id: newId('route', Date.now()),
      name: '',
      enabled: true,
      events: [],
      conditions: [],
      match: 'all',
      endpoints: endpoints.length === 1 ? endpoints.map((endpoint) => endpoint.id) : [],
      priority: 'normal',
      title: '',
      message: '',
    });
  }

  /**
   * Open the form on a route.
   *
   * @param route - Route.
   */
  protected edit(route: NotificationRoute): void {
    this.draft.set(route);
  }

  /**
   * Update typed fields.
   *
   * @param fields - Changed fields.
   */
  protected change(fields: Partial<NotificationRoute>): void {
    this.draft.update((draft) => (draft === null ? null : { ...draft, ...fields }));
  }

  /** Append an empty condition. */
  protected addCondition(): void {
    const draft = this.draft();
    if (draft !== null) {
      this.change({ conditions: [...draft.conditions, EMPTY_CONDITION] });
    }
  }

  /**
   * Update one condition.
   *
   * @param index - Condition position.
   * @param fields - Changed fields.
   */
  protected setCondition(index: number, fields: Partial<NotificationCondition>): void {
    const draft = this.draft();
    if (draft !== null) {
      const conditions = draft.conditions.map((condition, position) =>
        position === index ? { ...condition, ...fields } : condition,
      );
      this.change({ conditions });
    }
  }

  /**
   * Remove one condition.
   *
   * @param index - Condition position.
   */
  protected removeCondition(index: number): void {
    const draft = this.draft();
    if (draft !== null) {
      this.change({ conditions: draft.conditions.filter((_, position) => position !== index) });
    }
  }

  /** Close the form. */
  protected close(): void {
    this.draft.set(null);
  }

  /** Save the form. */
  protected async submit(): Promise<void> {
    const draft = this.draft();
    if (draft === null || this.problem() !== null) {
      return;
    }
    if (await this.store(upsertById(this.routes(), { ...draft, name: draft.name.trim() }))) {
      this.close();
    }
  }

  /**
   * Switch a route on or off.
   *
   * @param route - Route.
   * @param enabled - New state.
   */
  protected async toggle(route: NotificationRoute, enabled: boolean): Promise<void> {
    await this.store(upsertById(this.routes(), { ...route, enabled }));
  }

  /**
   * Delete a route on the second click.
   *
   * @param id - Route id.
   */
  protected async remove(id: string): Promise<void> {
    if (this.removingId() !== id) {
      this.removingId.set(id);
      return;
    }
    this.removingId.set(null);
    await this.store(this.routes().filter((route) => route.id !== id));
  }

  /**
   * Write the route list.
   *
   * @param routes - Routes.
   * @returns True when saved.
   */
  private async store(routes: readonly NotificationRoute[]): Promise<boolean> {
    try {
      await this.settings.set(NOTIFICATION_ROUTES_KEY, routes);
    } catch {
      this.notify.error('Could not save the notification routes.');
      return false;
    }
    return true;
  }
}
