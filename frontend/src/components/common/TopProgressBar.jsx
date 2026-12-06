import { useEffect, useSyncExternalStore } from 'react';
import { topProgress } from '../../lib/topProgress';

export function TopProgressBar() {
  const { status, progress } = useSyncExternalStore(
    topProgress.subscribe,
    topProgress.getSnapshot,
    topProgress.getSnapshot
  );

  const isVisible = status !== 'idle';

  return (
    <div
      aria-hidden="true"
      data-testid="top-progress-bar"
      data-state={status}
      className={`fixed inset-x-0 top-0 z-[100] h-[2.5px] pointer-events-none transition-opacity duration-200 ${
        isVisible ? 'opacity-100' : 'opacity-0'
      }`}
    >
      <div
        className={`nav-progress-bar relative h-full w-full origin-left overflow-hidden bg-primary shadow-[0_0_8px_hsl(var(--primary)/0.35)] ${
          status === 'loading' ? 'nav-progress-shimmer' : ''
        }`}
        style={{ transform: `scaleX(${progress})` }}
      />
    </div>
  );
}

export function SuspenseProgressFallback() {
  useEffect(() => {
    const token = topProgress.start();
    return () => {
      topProgress.done(token);
    };
  }, []);

  return null;
}
