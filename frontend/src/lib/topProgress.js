export const SHOW_DELAY_MS = 100;
export const FINISH_DEBOUNCE_MS = 40;
export const INITIAL_PROGRESS = 0.18;
export const MAX_PENDING_PROGRESS = 0.9;
export const TRICKLE_INTERVAL_MS = 280;
export const COMPLETE_HOLD_MS = 180;
export const RESET_DELAY_MS = 220;
export const SAFETY_TIMEOUT_MS = 15000;

const activeTokens = new Set();
let snapshot = { status: 'idle', progress: 0 };
const listeners = new Set();

let showTimer = null;
let finishTimer = null;
let trickleTimer = null;
let completeTimer = null;
let resetTimer = null;
let safetyTimer = null;

function emit(nextStatus, nextProgress) {
  if (snapshot.status === nextStatus && snapshot.progress === nextProgress) {
    return;
  }
  snapshot = { status: nextStatus, progress: nextProgress };
  listeners.forEach((listener) => listener());
}

function clearTimer(timer) {
  if (timer !== null) {
    globalThis.clearTimeout(timer);
  }
  return null;
}

function clearIntervalTimer(timer) {
  if (timer !== null) {
    globalThis.clearInterval(timer);
  }
  return null;
}

function clearAllTimers() {
  showTimer = clearTimer(showTimer);
  finishTimer = clearTimer(finishTimer);
  trickleTimer = clearIntervalTimer(trickleTimer);
  completeTimer = clearTimer(completeTimer);
  resetTimer = clearTimer(resetTimer);
  safetyTimer = clearTimer(safetyTimer);
}

function startLoadingVisual() {
  trickleTimer = clearIntervalTimer(trickleTimer);
  safetyTimer = clearTimer(safetyTimer);

  emit('loading', INITIAL_PROGRESS);

  trickleTimer = globalThis.setInterval(() => {
    if (snapshot.status !== 'loading') {
      return;
    }
    if (snapshot.progress >= MAX_PENDING_PROGRESS) {
      return;
    }
    const remaining = MAX_PENDING_PROGRESS - snapshot.progress;
    const next = Math.min(MAX_PENDING_PROGRESS, snapshot.progress + Math.max(0.03, remaining * 0.28));
    emit('loading', next);
  }, TRICKLE_INTERVAL_MS);

  safetyTimer = globalThis.setTimeout(() => {
    complete();
  }, SAFETY_TIMEOUT_MS);
}

function complete() {
  clearAllTimers();
  activeTokens.clear();
  emit('completing', 1);

  completeTimer = globalThis.setTimeout(() => {
    completeTimer = null;
    emit('idle', 1);

    resetTimer = globalThis.setTimeout(() => {
      resetTimer = null;
      if (snapshot.status === 'idle') {
        emit('idle', 0);
      }
    }, RESET_DELAY_MS);
  }, COMPLETE_HOLD_MS);
}

export const topProgress = {
  subscribe(listener) {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  },

  getSnapshot() {
    return snapshot;
  },

  start() {
    const token = Symbol('topProgress');
    activeTokens.add(token);
    finishTimer = clearTimer(finishTimer);
    completeTimer = clearTimer(completeTimer);
    resetTimer = clearTimer(resetTimer);

    if (snapshot.status === 'loading') {
      return token;
    }

    if (snapshot.status === 'completing') {
      startLoadingVisual();
      return token;
    }

    if (showTimer === null) {
      showTimer = globalThis.setTimeout(() => {
        showTimer = null;
        if (activeTokens.size > 0 && snapshot.status !== 'loading') {
          startLoadingVisual();
        }
      }, SHOW_DELAY_MS);
    }

    return token;
  },

  done(token) {
    if (token !== undefined) {
      if (!activeTokens.delete(token)) {
        return;
      }
    } else {
      if (activeTokens.size === 0) {
        return;
      }
      const oldest = activeTokens.values().next().value;
      activeTokens.delete(oldest);
    }

    if (activeTokens.size > 0) {
      return;
    }

    showTimer = clearTimer(showTimer);

    if (snapshot.status !== 'loading') {
      return;
    }

    finishTimer = clearTimer(finishTimer);
    finishTimer = globalThis.setTimeout(() => {
      finishTimer = null;
      if (activeTokens.size === 0) {
        complete();
      }
    }, FINISH_DEBOUNCE_MS);
  },

  reset() {
    clearAllTimers();
    activeTokens.clear();
    emit('idle', 0);
  },
};

export function trackLazyImport(importer) {
  return () => {
    const token = topProgress.start();
    try {
      return Promise.resolve(importer()).finally(() => {
        topProgress.done(token);
      });
    } catch (err) {
      topProgress.done(token);
      throw err;
    }
  };
}

