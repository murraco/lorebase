import { TestBed } from '@angular/core/testing';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { AnswerActionsComponent } from './answer-actions.component';

// jsdom has no clipboard: one is put on the real navigator for each test.
afterEach(() => {
  Reflect.deleteProperty(navigator, 'clipboard');
});

describe('AnswerActionsComponent', () => {
  it('copies the answer without its citation markers', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });

    const fixture = TestBed.createComponent(AnswerActionsComponent);
    fixture.componentRef.setInput('content', 'Vectors live in Postgres.[1] No drift.[1][2]');
    fixture.detectChanges();

    (fixture.nativeElement as HTMLElement)
      .querySelector<HTMLButtonElement>('[aria-label="Copy as Markdown"]')!
      .click();
    await fixture.whenStable();

    expect(writeText).toHaveBeenCalledWith('Vectors live in Postgres. No drift.');
    fixture.destroy();
  });
});
