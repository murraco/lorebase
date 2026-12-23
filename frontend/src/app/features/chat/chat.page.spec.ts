import { TestBed } from '@angular/core/testing';
import { ActivatedRoute, convertToParamMap, Router } from '@angular/router';
import { BehaviorSubject, of } from 'rxjs';
import { describe, expect, it, vi } from 'vitest';

import { AuthService } from '../../core/auth/auth.service';
import type { ChatDoneEvent, ChatEvent } from '../../core/chat/chat.service';
import { ChatService } from '../../core/chat/chat.service';
import { CitationPanelService } from '../../core/citations/citation-panel.service';
import { ConversationsService } from '../../core/conversations/conversations.service';
import type { Citation } from '../../core/models';
import { ChatPage } from './chat.page';

function citation(overrides: Partial<Citation> = {}): Citation {
  return {
    id: 'c1',
    chunk: 'ch1',
    path: 'note.md',
    heading_path: '',
    source_name: 'note.md',
    start_line: 1,
    end_line: 2,
    content: 'the cited fragment',
    highlights: [],
    ...overrides,
  };
}

function doneEvent(overrides: Partial<ChatDoneEvent> = {}): ChatDoneEvent {
  return {
    done: true,
    message_id: 'm1',
    latency_ms: null,
    input_tokens: null,
    output_tokens: null,
    cost: null,
    retrieved_count: 0,
    citations: [],
    ...overrides,
  };
}

// ChatPage reads the conversation id from the route and navigates to the
// one it creates for a new question — every instantiation needs both, not
// just the tests that care about routing. A function, not a constant: each
// test gets its own `navigate` mock rather than sharing call history.
function routeProviders() {
  return [
    // No conversationId param: every test here starts a fresh conversation.
    { provide: ActivatedRoute, useValue: { paramMap: of(convertToParamMap({})) } },
    { provide: Router, useValue: { navigate: vi.fn().mockResolvedValue(true) } },
  ];
}

async function setup(events: ChatEvent[]) {
  async function* fakeAsk(): AsyncGenerator<ChatEvent> {
    for (const event of events) yield event;
  }

  await TestBed.configureTestingModule({
    imports: [ChatPage],
    providers: [
      {
        provide: AuthService,
        useValue: { primaryWorkspace: () => ({ id: 'ws-1', name: 'Workspace' }) },
      },
      {
        provide: ConversationsService,
        useValue: { create: vi.fn().mockResolvedValue({ id: 'conv-1' }) },
      },
      { provide: ChatService, useValue: { ask: vi.fn().mockImplementation(() => fakeAsk()) } },
      ...routeProviders(),
    ],
  }).compileComponents();

  const fixture = TestBed.createComponent(ChatPage);
  fixture.detectChanges();
  await fixture.whenStable();
  return { fixture, page: fixture.componentInstance };
}

describe('ChatPage', () => {
  it('streams deltas into the assistant message and renders citation chips', async () => {
    // Empty heading_path: the chip label falls back to `path` only when
    // there's no heading, and this test wants that fallback.
    const cited = citation();
    const { fixture, page } = await setup([
      { delta: 'Hello ' },
      { delta: 'world' },
      doneEvent({ retrieved_count: 1, citations: [cited] }),
    ]);

    page['question'] = 'What is this about?';
    await page['send']();
    fixture.detectChanges();

    const el = fixture.nativeElement as HTMLElement;
    expect(el.textContent).toContain('Hello world');
    expect(el.textContent).toContain('note.md');
    // The passage opens in the shell's panel, not inside the answer.
    expect(el.textContent).not.toContain('the cited fragment');

    const chip = el.querySelector('.source-chip') as HTMLButtonElement;
    chip.click();
    fixture.detectChanges();

    const panel = TestBed.inject(CitationPanelService);
    expect(panel.open()).toMatchObject({ messageId: 'm1', number: 1, citation: cited });
    expect(chip.classList.contains('open')).toBe(true);
    expect(chip.getAttribute('aria-expanded')).toBe('true');

    chip.click();
    fixture.detectChanges();
    expect(panel.open()).toBeNull();
    fixture.destroy();
  });

  it('turns the markers in a streamed answer into buttons for its sources', async () => {
    const sources = [
      citation({ id: 'c1', heading_path: 'ADR 0001 > Decision' }),
      citation({ id: 'c2', heading_path: 'ADR 0001 > Consequences' }),
    ];
    const { fixture, page } = await setup([
      { delta: 'Vectors live in Postgres.[1] ' },
      { delta: 'Nothing drifts.[1][2]' },
      doneEvent({ retrieved_count: 5, citations: sources }),
    ]);

    page['question'] = 'Why pgvector?';
    await page['send']();
    fixture.detectChanges();
    await fixture.whenStable();

    const el = fixture.nativeElement as HTMLElement;
    const markers = el.querySelectorAll<HTMLButtonElement>('.memo-prose button.cite-marker');
    expect(Array.from(markers, (marker) => marker.textContent)).toEqual(['1', '1', '2']);
    expect(Array.from(el.querySelectorAll('.chip-name'), (chip) => chip.textContent)).toEqual([
      'ADR 0001 › Decision',
      'ADR 0001 › Consequences',
    ]);
    // The section sits in its own part, so a long document title can give
    // way without hiding what tells the chips apart.
    expect(Array.from(el.querySelectorAll('.chip-section'), (part) => part.textContent)).toEqual([
      'Decision',
      'Consequences',
    ]);
    // Even a sliver of the shrink would cut the section with an ellipsis.
    const section = el.querySelector('.chip-sep + .chip-section') as HTMLElement;
    expect(getComputedStyle(section).flexShrink).toBe('0');

    markers[2].click();
    fixture.detectChanges();

    const panel = TestBed.inject(CitationPanelService);
    expect(panel.open()?.citation).toBe(sources[1]);
    // The chip of the open citation shows it, whichever marker opened it.
    expect(el.querySelectorAll('.source-chip')[1].classList.contains('open')).toBe(true);
    panel.close(false);
    fixture.destroy();
  });

  it('folds the answer row into a closed "Details" under the answer', async () => {
    const { fixture, page } = await setup([
      { delta: 'An answer.[1]' },
      doneEvent({ retrieved_count: 5, latency_ms: 3870, cost: 0.0044, citations: [citation()] }),
    ]);

    page['question'] = 'question';
    await page['send']();
    fixture.detectChanges();

    const el = fixture.nativeElement as HTMLElement;
    const details = el.querySelector<HTMLDetailsElement>('.memo details.answer-details')!;
    expect(details.open).toBe(false);
    expect(details.querySelector('summary')?.textContent?.trim()).toBe('Details');
    // After the answer's buttons, not above the prose.
    expect(details.previousElementSibling?.tagName).toBe('LOREBASE-ANSWER-ACTIONS');
    const row = Array.from(details.querySelectorAll('.memo-meta .k'), (k) => [
      k.textContent?.trim(),
      k.nextElementSibling?.textContent?.trim(),
    ]);
    expect(row).toEqual([
      ['retrieved', '5'],
      ['cited', '1'],
      ['took', '3.87s'],
      ['cost', '$0.0044'],
    ]);
    expect(el.querySelectorAll('.memo-meta')).toHaveLength(1);
    fixture.destroy();
  });

  it('waits for the end of the stream before calling an answer unverified', async () => {
    let finish!: () => void;
    const gate = new Promise<void>((resolve) => (finish = resolve));

    async function* slowAsk(): AsyncGenerator<ChatEvent> {
      yield { delta: 'Vectors live in Postgres.[1]' };
      await gate;
      yield doneEvent({ citations: [] });
    }

    await TestBed.configureTestingModule({
      imports: [ChatPage],
      providers: [
        {
          provide: AuthService,
          useValue: { primaryWorkspace: () => ({ id: 'ws-1', name: 'Workspace' }) },
        },
        {
          provide: ConversationsService,
          useValue: {
            create: vi.fn().mockResolvedValue({ id: 'conv-1' }),
            refresh: vi.fn().mockResolvedValue(undefined),
          },
        },
        { provide: ChatService, useValue: { ask: () => slowAsk() } },
        ...routeProviders(),
      ],
    }).compileComponents();

    const fixture = TestBed.createComponent(ChatPage);
    fixture.detectChanges();
    await fixture.whenStable();
    const page = fixture.componentInstance;
    page['question'] = 'question';
    const sending = page['send']();
    const el = fixture.nativeElement as HTMLElement;

    let streamed = false;
    for (let i = 0; i < 20 && !streamed; i++) {
      await Promise.resolve();
      fixture.detectChanges();
      streamed = el.querySelector('.memo-prose .cite-marker.pending') !== null;
    }
    expect(streamed).toBe(true);
    expect(el.querySelector('.ungrounded')).toBeNull();
    expect(el.querySelector('.answer-details')).toBeNull();

    finish();
    await sending;
    fixture.detectChanges();

    expect(el.querySelector('.ungrounded')).not.toBeNull();
    expect(el.querySelector('.answer-details')).not.toBeNull();
    fixture.destroy();
  });

  it('renders the assistant answer as actual markdown, not literal asterisks', async () => {
    const { fixture, page } = await setup([{ delta: '**bold claim**' }, doneEvent()]);

    page['question'] = 'question';
    await page['send']();
    fixture.detectChanges();

    const el = fixture.nativeElement as HTMLElement;
    expect(el.querySelector('.rendered-markdown strong')?.textContent).toBe('bold claim');
    fixture.destroy();
  });

  it('sends on Enter but inserts a newline on Shift+Enter', async () => {
    const { fixture, page } = await setup([doneEvent()]);
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const sendSpy = vi.spyOn(page as any, 'send');

    const shiftEnter = { shiftKey: true, preventDefault: vi.fn() } as unknown as Event;
    page['onEnter'](shiftEnter);
    expect(shiftEnter.preventDefault).not.toHaveBeenCalled();
    expect(sendSpy).not.toHaveBeenCalled();

    const plainEnter = { shiftKey: false, preventDefault: vi.fn() } as unknown as Event;
    page['onEnter'](plainEnter);
    expect(plainEnter.preventDefault).toHaveBeenCalled();
    expect(sendSpy).toHaveBeenCalled();

    fixture.destroy();
  });

  it('shows a typing indicator until the first delta arrives, then hides it', async () => {
    let releaseFirstDelta!: () => void;
    const gate = new Promise<void>((resolve) => (releaseFirstDelta = resolve));

    async function* controlledAsk(): AsyncGenerator<ChatEvent> {
      await gate;
      yield { delta: 'Hello' };
      yield doneEvent();
    }

    await TestBed.configureTestingModule({
      imports: [ChatPage],
      providers: [
        {
          provide: AuthService,
          useValue: { primaryWorkspace: () => ({ id: 'ws-1', name: 'Workspace' }) },
        },
        {
          provide: ConversationsService,
          useValue: { create: vi.fn().mockResolvedValue({ id: 'conv-1' }) },
        },
        { provide: ChatService, useValue: { ask: () => controlledAsk() } },
        ...routeProviders(),
      ],
    }).compileComponents();

    const fixture = TestBed.createComponent(ChatPage);
    fixture.detectChanges();
    await fixture.whenStable();

    const page = fixture.componentInstance;
    page['question'] = 'question';
    const sendPromise = page['send']();
    const el = fixture.nativeElement as HTMLElement;

    // Let the microtask queue drain enough for the placeholder messages
    // (user + pending assistant) to be pushed onto the signal, without
    // resolving `gate` yet — the generator is still parked on `await gate`.
    // Polled rather than a fixed number of ticks: `send()` awaits
    // `ensureConversation()`, whose own chain of awaits (create the
    // conversation, then navigate to it) is an implementation detail
    // that has already changed shape once and could again.
    let indicatorShown = false;
    for (let i = 0; i < 10 && !indicatorShown; i++) {
      await Promise.resolve();
      fixture.detectChanges();
      indicatorShown = el.querySelector('.typing-indicator') !== null;
    }
    expect(indicatorShown).toBeTruthy();

    releaseFirstDelta();
    await sendPromise;
    fixture.detectChanges();

    expect(el.querySelector('.typing-indicator')).toBeFalsy();
    expect(el.textContent).toContain('Hello');
    fixture.destroy();
  });

  it('shows a fallback message when the chat request fails', async () => {
    async function* failingAsk(): AsyncGenerator<ChatEvent> {
      yield { delta: 'partial answer, then ' };
      throw new Error('network error');
    }

    await TestBed.configureTestingModule({
      imports: [ChatPage],
      providers: [
        {
          provide: AuthService,
          useValue: { primaryWorkspace: () => ({ id: 'ws-1', name: 'Workspace' }) },
        },
        {
          provide: ConversationsService,
          useValue: { create: vi.fn().mockResolvedValue({ id: 'conv-1' }) },
        },
        { provide: ChatService, useValue: { ask: () => failingAsk() } },
        ...routeProviders(),
      ],
    }).compileComponents();

    const fixture = TestBed.createComponent(ChatPage);
    fixture.detectChanges();
    await fixture.whenStable();

    const page = fixture.componentInstance;
    page['question'] = 'question';
    await page['send']();
    fixture.detectChanges();

    expect((fixture.nativeElement as HTMLElement).textContent).toContain(
      'Something went wrong answering that.',
    );
    fixture.destroy();
  });

  it('restores the pending turn on navigating back before its answer arrives', async () => {
    let releaseFirstDelta!: () => void;
    const gate = new Promise<void>((resolve) => (releaseFirstDelta = resolve));

    async function* controlledAsk(): AsyncGenerator<ChatEvent> {
      await gate;
      yield { delta: 'Hello' };
      yield doneEvent();
    }

    // conv-1 is the one send() creates and streams into; conv-2 stands in
    // for whatever else the user clicks on mid-stream. Re-fetching conv-1
    // (the "navigate back") returns only the question -- the answer
    // hasn't been persisted yet, same as the real backend mid-stream.
    const paramMap = new BehaviorSubject(convertToParamMap({}));
    const listMessages = vi.fn().mockImplementation((conversationId: string) => {
      if (conversationId === 'conv-1') {
        return Promise.resolve([
          {
            id: 'q1',
            conversation: 'conv-1',
            role: 'user',
            content: 'question',
            citations: [],
            feedback: null,
            created_at: '2026-01-01T00:00:00Z',
          },
        ]);
      }
      return Promise.resolve([]);
    });

    await TestBed.configureTestingModule({
      imports: [ChatPage],
      providers: [
        {
          provide: AuthService,
          useValue: { primaryWorkspace: () => ({ id: 'ws-1', name: 'Workspace' }) },
        },
        {
          provide: ConversationsService,
          useValue: {
            create: vi.fn().mockResolvedValue({ id: 'conv-1' }),
            listMessages,
            refresh: vi.fn().mockResolvedValue(undefined),
          },
        },
        { provide: ChatService, useValue: { ask: () => controlledAsk() } },
        { provide: ActivatedRoute, useValue: { paramMap } },
        { provide: Router, useValue: { navigate: vi.fn().mockResolvedValue(true) } },
      ],
    }).compileComponents();

    const fixture = TestBed.createComponent(ChatPage);
    fixture.detectChanges();
    await fixture.whenStable();

    const page = fixture.componentInstance;
    page['question'] = 'question';
    const sendPromise = page['send']();
    const el = fixture.nativeElement as HTMLElement;

    // Wait for the placeholder turn to land, same polling reasoning as
    // the typing-indicator test above.
    let indicatorShown = false;
    for (let i = 0; i < 10 && !indicatorShown; i++) {
      await Promise.resolve();
      fixture.detectChanges();
      indicatorShown = el.querySelector('.typing-indicator') !== null;
    }
    expect(indicatorShown).toBeTruthy();

    // Navigate away before the stream has produced anything.
    paramMap.next(convertToParamMap({ conversationId: 'conv-2' }));
    await fixture.whenStable();
    fixture.detectChanges();
    expect(el.querySelector('.typing-indicator')).toBeFalsy();

    // Navigate back to the conversation the still-running send() belongs
    // to. Its answer isn't in listMessages's response, but the pending
    // turn should reappear anyway.
    paramMap.next(convertToParamMap({ conversationId: 'conv-1' }));
    await fixture.whenStable();
    fixture.detectChanges();
    expect(el.querySelector('.typing-indicator')).toBeTruthy();

    // Once the stream actually finishes, the answer renders normally.
    releaseFirstDelta();
    await sendPromise;
    fixture.detectChanges();
    expect(el.querySelector('.typing-indicator')).toBeFalsy();
    expect(el.textContent).toContain('Hello');
    fixture.destroy();
  });
});
