/**
 * Finds the nearest vertically scrollable ancestor container for an element,
 * falling back to `window` if no nested scroll container is found.
 */
export function findScrollContainer(element) {
  if (typeof window === 'undefined' || !element) {
    return null;
  }

  let parent = element.parentElement;
  while (parent && parent !== document.body && parent !== document.documentElement) {
    const style = window.getComputedStyle(parent);
    const overflowY = style.overflowY;
    if (
      (overflowY === 'auto' || overflowY === 'scroll' || overflowY === 'overlay') &&
      parent.scrollHeight > parent.clientHeight
    ) {
      return parent;
    }
    parent = parent.parentElement;
  }

  return window;
}

/**
 * Programmatically scrolls an element into view and resolves once scrolling completes.
 * Uses native scroll method Promises where supported, falling back to `scrollend` +
 * scroll-idle detection on browsers where `scrollIntoView()` returns `undefined`.
 */
export function scrollIntoViewAsync(element, options = {}) {
  if (!element || typeof element.scrollIntoView !== 'function') {
    return Promise.resolve();
  }

  const prefersReducedMotion =
    typeof window !== 'undefined' &&
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  const behavior = prefersReducedMotion ? 'auto' : (options.behavior ?? 'smooth');
  const scrollOptions = {
    block: 'center',
    ...options,
    behavior,
  };

  const result = element.scrollIntoView(scrollOptions);

  // Feature detect: supporting browsers return a Promise from scrollIntoView()
  if (result instanceof Promise) {
    return result;
  }

  // Instant scroll completes synchronously
  if (behavior !== 'smooth') {
    return Promise.resolve();
  }

  const scroller = findScrollContainer(element);
  if (!scroller || typeof scroller.addEventListener !== 'function') {
    return Promise.resolve();
  }

  return new Promise((resolve) => {
    let timeoutId;

    const finish = () => {
      clearTimeout(timeoutId);
      scroller.removeEventListener('scrollend', finish);
      scroller.removeEventListener('scroll', onScroll);
      resolve();
    };

    const onScroll = () => {
      clearTimeout(timeoutId);
      timeoutId = setTimeout(finish, 100);
    };

    scroller.addEventListener('scrollend', finish, { once: true });
    scroller.addEventListener('scroll', onScroll, { passive: true });

    // Resolves cleanly if target is already in view and no scroll event fires
    timeoutId = setTimeout(finish, 100);
  });
}
