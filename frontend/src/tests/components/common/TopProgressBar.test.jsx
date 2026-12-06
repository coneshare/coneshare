import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, act } from '@testing-library/react';
import {
  TopProgressBar,
  SuspenseProgressFallback,
} from '../../../components/common/TopProgressBar';
import {
  topProgress,
  trackLazyImport,
  SHOW_DELAY_MS,
  FINISH_DEBOUNCE_MS,
  INITIAL_PROGRESS,
  TRICKLE_INTERVAL_MS,
  COMPLETE_HOLD_MS,
  RESET_DELAY_MS,
  SAFETY_TIMEOUT_MS,
} from '../../../lib/topProgress';

describe('TopProgressBar & topProgress', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    topProgress.reset();
  });

  afterEach(() => {
    act(() => {
      topProgress.reset();
    });
    vi.useRealTimers();
  });

  it('starts idle and avoids flickering when requests finish before SHOW_DELAY_MS', () => {
    const { getByTestId } = render(<TopProgressBar />);
    const track = getByTestId('top-progress-bar');

    expect(track).toHaveAttribute('data-state', 'idle');
    expect(track).toHaveClass('opacity-0');

    act(() => {
      topProgress.start();
      vi.advanceTimersByTime(SHOW_DELAY_MS - 10);
      topProgress.done();
      vi.advanceTimersByTime(500);
    });

    expect(track).toHaveAttribute('data-state', 'idle');
    expect(track).toHaveClass('opacity-0');
  });

  it('shows after SHOW_DELAY_MS, trickles, and stays loading until all concurrent operations finish', () => {
    const { getByTestId } = render(<TopProgressBar />);
    const track = getByTestId('top-progress-bar');
    const bar = track.firstElementChild;

    let tokenA;
    let tokenB;
    act(() => {
      tokenA = topProgress.start();
      tokenB = topProgress.start();
      vi.advanceTimersByTime(SHOW_DELAY_MS);
    });

    expect(track).toHaveAttribute('data-state', 'loading');
    expect(track).toHaveClass('opacity-100');
    expect(bar.style.transform).toBe(`scaleX(${INITIAL_PROGRESS})`);

    act(() => {
      vi.advanceTimersByTime(TRICKLE_INTERVAL_MS);
    });
    const afterTrickle = topProgress.getSnapshot().progress;
    expect(afterTrickle).toBeGreaterThan(INITIAL_PROGRESS);

    // Finishing only 1 of 2 operations keeps the bar loading
    act(() => {
      topProgress.done(tokenA);
      vi.advanceTimersByTime(FINISH_DEBOUNCE_MS + 50);
    });
    expect(track).toHaveAttribute('data-state', 'loading');

    // Finishing the second operation completes and resets cleanly
    act(() => {
      topProgress.done(tokenB);
      vi.advanceTimersByTime(FINISH_DEBOUNCE_MS);
    });
    expect(track).toHaveAttribute('data-state', 'completing');
    expect(bar.style.transform).toBe('scaleX(1)');

    act(() => {
      vi.advanceTimersByTime(COMPLETE_HOLD_MS);
    });
    expect(track).toHaveAttribute('data-state', 'idle');
    expect(track).toHaveClass('opacity-0');

    act(() => {
      vi.advanceTimersByTime(RESET_DELAY_MS);
    });
    expect(bar.style.transform).toBe('scaleX(0)');
  });

  it('bridges done() -> start() within FINISH_DEBOUNCE_MS without flashing or resetting progress', () => {
    const { getByTestId } = render(<TopProgressBar />);
    const track = getByTestId('top-progress-bar');

    act(() => {
      topProgress.start();
      vi.advanceTimersByTime(SHOW_DELAY_MS + TRICKLE_INTERVAL_MS);
    });
    const progressBeforeHandoff = topProgress.getSnapshot().progress;
    expect(progressBeforeHandoff).toBeGreaterThan(INITIAL_PROGRESS);

    act(() => {
      topProgress.done();
      vi.advanceTimersByTime(FINISH_DEBOUNCE_MS - 10);
      topProgress.start();
      vi.advanceTimersByTime(FINISH_DEBOUNCE_MS);
    });

    expect(track).toHaveAttribute('data-state', 'loading');
    expect(topProgress.getSnapshot().progress).toBeGreaterThanOrEqual(progressBeforeHandoff);
  });

  it('auto-completes on SAFETY_TIMEOUT_MS if done() is never called', () => {
    const { getByTestId } = render(<TopProgressBar />);
    const track = getByTestId('top-progress-bar');

    act(() => {
      topProgress.start();
      vi.advanceTimersByTime(SHOW_DELAY_MS);
    });
    expect(track).toHaveAttribute('data-state', 'loading');

    act(() => {
      vi.advanceTimersByTime(SAFETY_TIMEOUT_MS);
    });
    expect(track).toHaveAttribute('data-state', 'completing');

    act(() => {
      vi.advanceTimersByTime(COMPLETE_HOLD_MS + RESET_DELAY_MS);
    });
    expect(track).toHaveAttribute('data-state', 'idle');
  });

  it('ignores stale done() from a request that outlived SAFETY_TIMEOUT_MS', () => {
    const { getByTestId } = render(<TopProgressBar />);
    const track = getByTestId('top-progress-bar');

    let tokenA;
    act(() => {
      tokenA = topProgress.start();
      vi.advanceTimersByTime(SHOW_DELAY_MS + SAFETY_TIMEOUT_MS + COMPLETE_HOLD_MS + RESET_DELAY_MS);
    });
    expect(track).toHaveAttribute('data-state', 'idle');

    // Start a fresh request B, then let timed-out request A finally settle
    let tokenB;
    act(() => {
      tokenB = topProgress.start();
      vi.advanceTimersByTime(SHOW_DELAY_MS);
    });
    expect(track).toHaveAttribute('data-state', 'loading');

    act(() => {
      topProgress.done(tokenA);
      vi.advanceTimersByTime(FINISH_DEBOUNCE_MS + 100);
    });
    expect(track).toHaveAttribute('data-state', 'loading');

    act(() => {
      topProgress.done(tokenB);
      vi.advanceTimersByTime(FINISH_DEBOUNCE_MS);
    });
    expect(track).toHaveAttribute('data-state', 'completing');
  });

  it('SuspenseProgressFallback calls start() on mount and done(token) on unmount', () => {
    const startSpy = vi.spyOn(topProgress, 'start');
    const doneSpy = vi.spyOn(topProgress, 'done');

    const { unmount } = render(<SuspenseProgressFallback />);
    expect(startSpy).toHaveBeenCalledTimes(1);
    const token = startSpy.mock.results[0].value;
    expect(doneSpy).not.toHaveBeenCalled();

    unmount();
    expect(doneSpy).toHaveBeenCalledTimes(1);
    expect(doneSpy).toHaveBeenCalledWith(token);

    startSpy.mockRestore();
    doneSpy.mockRestore();
  });

  it('trackLazyImport starts and releases its token on resolve, reject, and synchronous throw', async () => {
    const startSpy = vi.spyOn(topProgress, 'start');
    const doneSpy = vi.spyOn(topProgress, 'done');

    try {
      let resolveChunk;
      const loadOk = trackLazyImport(
        () => new Promise((resolve) => { resolveChunk = resolve; })
      );
      const pending = loadOk();
      expect(startSpy).toHaveBeenCalledTimes(1);
      const okToken = startSpy.mock.results[0].value;
      expect(doneSpy).not.toHaveBeenCalled();

      resolveChunk({ default: () => null });
      await pending;
      expect(doneSpy).toHaveBeenCalledTimes(1);
      expect(doneSpy).toHaveBeenCalledWith(okToken);

      startSpy.mockClear();
      doneSpy.mockClear();

      const loadFail = trackLazyImport(() => Promise.reject(new Error('Chunk failed')));
      await expect(loadFail()).rejects.toThrow('Chunk failed');
      expect(startSpy).toHaveBeenCalledTimes(1);
      expect(doneSpy).toHaveBeenCalledTimes(1);
      expect(doneSpy).toHaveBeenCalledWith(startSpy.mock.results[0].value);

      startSpy.mockClear();
      doneSpy.mockClear();

      const loadSyncThrow = trackLazyImport(() => {
        throw new Error('Sync failure');
      });
      expect(() => loadSyncThrow()).toThrow('Sync failure');
      expect(startSpy).toHaveBeenCalledTimes(1);
      expect(doneSpy).toHaveBeenCalledTimes(1);
      expect(doneSpy).toHaveBeenCalledWith(startSpy.mock.results[0].value);
    } finally {
      startSpy.mockRestore();
      doneSpy.mockRestore();
    }
  });
});
