import {
  ChangeDetectionStrategy,
  Component,
  computed,
  DestroyRef,
  inject,
  input,
  linkedSignal,
  output,
  signal,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { AutoCompleteModule } from 'primeng/autocomplete';
import { ButtonModule } from 'primeng/button';
import { TooltipModule } from 'primeng/tooltip';
import type { ContactSummary } from '@domain/contracts';
import { CatalogStore } from '../../core/catalog/catalog.store';

/** Most people listed at once. */
const MAX_OPTIONS = 30;
/**
 * Wait before sending a typed name on blur or Enter: clicking an option blurs the input first,
 * and the pick that follows must win over the half-typed text.
 */
const COMMIT_DELAY_MS = 200;

/** Person chosen for a speaker: picked (contact id), or typed (person of that name, else plain). */
export interface SpeakerPerson {
  readonly contact_id: string | null;
  /** Empty with no contact: the speaker is unlinked and unnamed. */
  readonly name: string;
}

/** One line of the list: a person, or the typed name used as is (not added to People). */
export interface PersonOption {
  readonly label: string;
  readonly contactId: string | null;
  readonly name: string;
}

/**
 * People matching a search, plus the typed name used as is when nobody has it (case ignored).
 *
 * @param people - People list.
 * @param query - Typed text.
 * @returns Options.
 */
export function personOptions(people: readonly ContactSummary[], query: string): PersonOption[] {
  const wanted = query.trim().toLowerCase();
  const matches = people
    .filter((person) => person.name.toLowerCase().includes(wanted))
    .slice(0, MAX_OPTIONS)
    .map((person) => ({ label: person.name, contactId: person.id, name: person.name }));
  const exists = people.some((person) => person.name.trim().toLowerCase() === wanted);
  return wanted === '' || exists
    ? matches
    : [
        ...matches,
        { label: `Use “${query.trim()}” (not in People)`, contactId: null, name: query.trim() },
      ];
}

/** Speaker name picked from People, or typed (kept as a plain name when nobody has it). */
@Component({
  selector: 'ac-speaker-person',
  imports: [FormsModule, AutoCompleteModule, ButtonModule, TooltipModule],
  template: `
    <p-autocomplete
      [ngModel]="query()"
      (ngModelChange)="onModel($event)"
      [suggestions]="options()"
      (completeMethod)="search($event.query)"
      optionLabel="label"
      [dropdown]="true"
      [forceSelection]="false"
      [completeOnFocus]="true"
      [placeholder]="placeholder()"
      [fluid]="true"
      appendTo="body"
      [ariaLabel]="'Person of ' + placeholder()"
      (onSelect)="pick($event.value)"
      (onBlur)="scheduleCommit()"
      (keydown.enter)="scheduleCommit()"
    >
      <ng-template #item let-option>
        <span class="option" [class.add]="option.contactId === null">
          <i
            [class]="option.contactId === null ? 'pi pi-pencil' : 'pi pi-user'"
            aria-hidden="true"
          ></i>
          {{ option.label }}
        </span>
      </ng-template>
    </p-autocomplete>
    @if (contactId(); as id) {
      <p-button
        class="person-link"
        icon="pi pi-user"
        size="small"
        [text]="true"
        [rounded]="true"
        [pTooltip]="'Open ' + name() + ' in People'"
        [ariaLabel]="'Open ' + name() + ' in People'"
        (onClick)="openPerson(id)"
      />
    } @else if (canCreate()) {
      <p-button
        icon="pi pi-user-plus"
        size="small"
        [text]="true"
        [rounded]="true"
        [pTooltip]="'Create “' + name() + '” in People'"
        [ariaLabel]="'Create ' + name() + ' in People'"
        (onClick)="createPerson.emit(name())"
      />
    }
  `,
  styles: `
    :host {
      display: flex;
      flex: 1;
      gap: 4px;
      align-items: center;
      min-width: 0;
    }
    p-autocomplete {
      flex: 1;
      min-width: 0;
    }
    .option {
      display: inline-flex;
      gap: 8px;
      align-items: center;
    }
    .person-link ::ng-deep .p-button {
      color: var(--speaker-color, var(--p-primary-color));
    }
    .option.add {
      color: var(--p-primary-color);
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class SpeakerPersonComponent {
  private readonly catalog = inject(CatalogStore);
  private readonly router = inject(Router);

  /** Name given to the speaker (linked person or typed), empty when unnamed. */
  readonly name = input.required<string>();
  /** Shown when unnamed: "Speaker 2", or a guess "Ada?". */
  readonly placeholder = input.required<string>();
  /** Linked person. */
  readonly contactId = input<string | null>(null);
  /** Person picked or name typed (sent once per change). */
  readonly chosen = output<SpeakerPerson>();
  /** Ask to add the typed name to People (the speaker is then linked to them). */
  readonly createPerson = output<string>();

  protected readonly query = linkedSignal(() => this.name());
  /** Options of the last search: a new array each time, so the list opens on every search. */
  protected readonly options = signal<PersonOption[]>([]);
  /** Typed name waiting to be sent (cancelled by a pick). */
  private commitTimer: ReturnType<typeof setTimeout> | null = null;
  /** A plain name nobody in People has (case ignored): it can be added there. */
  protected readonly canCreate = computed(() => {
    const name = this.name().trim().toLowerCase();
    return (
      name !== '' &&
      this.contactId() === null &&
      !this.catalog.contactList().some((person) => person.name.trim().toLowerCase() === name)
    );
  });

  /** Drop a pending send when the speaker row goes away. */
  constructor() {
    inject(DestroyRef).onDestroy(() => {
      this.cancelCommit();
    });
  }

  /**
   * Open the linked person.
   *
   * @param id - Contact id.
   */
  protected openPerson(id: string): void {
    void this.router.navigate(['/people', id]);
  }

  /**
   * Filter the list.
   *
   * @param text - Typed text.
   */
  protected search(text: string): void {
    this.options.set(personOptions(this.catalog.contactList(), text));
  }

  /**
   * Follow typing (a picked option arrives as an object).
   *
   * @param value - Text, or the option picked.
   */
  protected onModel(value: string | PersonOption | null): void {
    this.query.set(typeof value === 'string' ? value : (value?.name ?? ''));
  }

  /**
   * Link the option picked.
   *
   * @param option - Person, or the typed name.
   */
  protected pick(option: PersonOption): void {
    this.cancelCommit();
    this.query.set(option.name);
    this.send({ contact_id: option.contactId, name: option.name });
  }

  /** Send the typed name shortly, unless an option is picked meanwhile. */
  protected scheduleCommit(): void {
    this.cancelCommit();
    this.commitTimer = setTimeout(() => {
      this.commitTimer = null;
      this.commit();
    }, COMMIT_DELAY_MS);
  }

  /** Forget a pending send. */
  private cancelCommit(): void {
    if (this.commitTimer !== null) {
      clearTimeout(this.commitTimer);
      this.commitTimer = null;
    }
  }

  /** Send the typed name: a person of that name is linked, else it stays plain; empty unnames. */
  private commit(): void {
    const typed = this.query().trim();
    const match = this.catalog
      .contactList()
      .find((person) => person.name.trim().toLowerCase() === typed.toLowerCase());
    this.send({ contact_id: typed === '' ? null : (match?.id ?? null), name: typed });
  }

  /**
   * Emit a choice unless it changes nothing.
   *
   * @param person - Choice.
   */
  private send(person: SpeakerPerson): void {
    const unchanged =
      person.contact_id === null
        ? person.name.toLowerCase() === this.name().toLowerCase() && this.contactId() === null
        : person.contact_id === this.contactId();
    if (!unchanged) {
      this.chosen.emit(person);
    }
  }
}
