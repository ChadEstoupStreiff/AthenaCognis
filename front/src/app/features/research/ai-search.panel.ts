import {
  afterRenderEffect,
  ChangeDetectionStrategy,
  Component,
  computed,
  DestroyRef,
  type ElementRef,
  inject,
  output,
  signal,
  viewChild,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { ConfirmationService } from 'primeng/api';
import { ButtonModule } from 'primeng/button';
import { InputTextModule } from 'primeng/inputtext';
import { SelectModule } from 'primeng/select';
import { TextareaModule } from 'primeng/textarea';
import { ToggleSwitchModule } from 'primeng/toggleswitch';
import { TooltipModule } from 'primeng/tooltip';
import {
  DISCOVER_PERIODS,
  DISCOVER_SCOPES,
  LIVE_TOOL_ICONS,
  LIVE_TOOL_LABELS,
  type LiveStep,
  type Paper,
  type SearchHit,
  shortAuthors,
  tokenLabel,
} from '@domain/sota';
import { formatLocalDate } from '@domain/time';
import { BrainIconComponent } from '../../shared/ui/brain-icon.component';
import { EmptyStateComponent } from '../../shared/ui/empty-state.component';
import { persistedWidth } from '../../shared/ui/persisted-width';
import { ResizeHandleComponent } from '../../shared/ui/resize-handle.component';
import { AiSearchStore } from './ai-search.store';

/** Highest relevance the AI gives a proposal. */
const MAX_RELEVANCE = 5;
/** Relevance scale of a proposal (1 to MAX_RELEVANCE). */
const RELEVANCE_LEVELS = Array.from({ length: MAX_RELEVANCE }, (_, index) => index + 1);
/** Distance from the bottom (px) under which the AI column keeps following new lines. */
const FOLLOW_SLACK_PX = 48;
const AI_WIDTH_KEY = 'ac.research.aiColumnWidth';
const DEFAULT_AI_WIDTH = 460;
const AI_MIN_WIDTH = 280;
const PROPOSALS_MIN_WIDTH = 360;
/** Label of where a proposal was found. */
const FOUND_WITH_LABELS: Readonly<Record<string, string>> = {
  openalex: 'OpenAlex',
  arxiv: 'arXiv',
  web: 'Web',
};

/** AI search tab: the AI's live reasoning on the left, the papers it proposes popping up on the right. */
@Component({
  selector: 'ac-research-ai-search',
  imports: [
    FormsModule,
    RouterLink,
    ButtonModule,
    InputTextModule,
    SelectModule,
    TextareaModule,
    ToggleSwitchModule,
    TooltipModule,
    BrainIconComponent,
    EmptyStateComponent,
    ResizeHandleComponent,
  ],
  host: { '(window:pagehide)': 'store.stopOnUnload()' },
  templateUrl: './ai-search.panel.html',
  styleUrl: './ai-search.panel.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class AiSearchPanelComponent {
  protected readonly store = inject(AiSearchStore);
  private readonly confirm = inject(ConfirmationService);

  /** Open a paper already in the library. */
  readonly open = output<Paper>();

  protected readonly scopes = [...DISCOVER_SCOPES];
  protected readonly periods = [...DISCOVER_PERIODS];
  protected readonly today = formatLocalDate(new Date());
  protected readonly levels = RELEVANCE_LEVELS;
  /** Width of the AI column (dragged with the bar between the columns, remembered). */
  protected readonly aiWidth = persistedWidth(AI_WIDTH_KEY, DEFAULT_AI_WIDTH);
  protected readonly aiMinWidth = AI_MIN_WIDTH;
  protected readonly proposalsMinWidth = PROPOSALS_MIN_WIDTH;
  /** Keys of proposals whose abstract is expanded. */
  protected readonly expanded = signal<ReadonlySet<string>>(new Set());
  /** Steps of the run. */
  protected readonly steps = computed(() => this.store.state()?.steps ?? []);
  /** The AI is writing or waiting on the model (no tool call running). */
  protected readonly thinking = computed(() => {
    const last = this.steps().at(-1);
    return this.store.running() && !(last?.kind === 'tool' && last.status === 'running');
  });
  /** Tokens used so far (empty before the first model call ends). */
  protected readonly tokens = computed(() => {
    const tokens = this.store.state()?.tokens;
    return tokens === undefined || tokens.input + tokens.output === 0 ? '' : tokenLabel(tokens);
  });
  /** Number of proposals so far. */
  protected readonly progress = computed(() => {
    const count = this.store.state()?.proposals.length ?? 0;
    return `${String(count)} found`;
  });

  private readonly column = viewChild<ElementRef<HTMLElement>>('column');
  /** Whether the AI column follows new lines (false once the user scrolls up). */
  private follow = true;

  /**
   * Keep the AI column scrolled to its newest line while the user has not scrolled up; stop the
   * search when the panel goes away (other tab, other page): it only runs while it is shown.
   */
  constructor() {
    inject(DestroyRef).onDestroy(() => {
      void this.store.detach();
    });
    afterRenderEffect(() => {
      this.steps();
      this.thinking();
      const element = this.column()?.nativeElement;
      if (element !== undefined && this.follow) {
        element.scrollTop = element.scrollHeight;
      }
    });
  }

  /**
   * Remember whether the user left the bottom of the AI column.
   *
   * @param event - Scroll event.
   */
  protected onScroll(event: Event): void {
    const element = event.target as HTMLElement;
    this.follow = element.scrollHeight - element.scrollTop - element.clientHeight < FOLLOW_SLACK_PX;
  }

  /** Restore the default width of the AI column. */
  protected resetAiWidth(): void {
    this.aiWidth.set(DEFAULT_AI_WIDTH);
  }

  /**
   * Label of a tool step.
   *
   * @param step - Step.
   * @returns Label.
   */
  protected toolLabel(step: LiveStep): string {
    return LIVE_TOOL_LABELS[step.tool] ?? step.tool;
  }

  /**
   * Icon of a tool step.
   *
   * @param step - Step.
   * @returns PrimeIcons classes.
   */
  protected toolIcon(step: LiveStep): string {
    return LIVE_TOOL_ICONS[step.tool] ?? 'pi pi-cog';
  }

  /**
   * Label of where a proposal was found.
   *
   * @param foundWith - openalex, arxiv or web.
   * @returns Label, empty when unknown.
   */
  protected foundWithLabel(foundWith: string): string {
    return FOUND_WITH_LABELS[foundWith] ?? '';
  }

  /**
   * `authors · year · venue` line of a hit.
   *
   * @param hit - Hit.
   * @returns Line.
   */
  protected details(hit: SearchHit): string {
    return [shortAuthors(hit.info.authors), hit.info.year, hit.info.journal]
      .filter((part) => part.trim() !== '')
      .join(' · ');
  }

  /**
   * Show or hide the full abstract of a proposal.
   *
   * @param key - Hit key.
   */
  protected toggleAbstract(key: string): void {
    this.expanded.update((current) => {
      const next = new Set(current);
      if (!next.delete(key)) {
        next.add(key);
      }
      return next;
    });
  }

  /** Confirm then forget the shown search (reasoning and proposals). */
  protected confirmClear(): void {
    const count = this.store.state()?.proposals.length ?? 0;
    this.confirm.confirm({
      header: 'Clear the AI search',
      message: `Forget this search, its reasoning and its ${String(count)} proposal(s)? It cannot be continued afterwards. Imported papers stay in the library.`,
      icon: 'pi pi-exclamation-triangle',
      acceptButtonProps: { label: 'Clear', severity: 'danger' },
      rejectButtonProps: { label: 'Cancel', severity: 'secondary', text: true },
      accept: () => {
        void this.store.clear();
      },
    });
  }

  /** Start a search, or continue an ended one, following the newest lines of the AI column. */
  protected start(): void {
    this.follow = true;
    void (this.store.canContinue() ? this.store.continue() : this.store.start());
  }

  /**
   * Import a PDF the user downloaded for a proposal.
   *
   * @param hit - Proposal hit.
   * @param event - Change event of the file input.
   */
  protected attach(hit: SearchHit, event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (file !== undefined) {
      this.store.importHit(hit, file);
    }
  }
}
